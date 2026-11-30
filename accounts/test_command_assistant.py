import json
import os
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from attendance.models import Attendance
from enrolment.models import EnrolmentApplication
from events.models import Event, EventOptIn

from .assistant_agent import is_agent_task_turn
from .assistant_service import get_live_function_declarations
from .models import User, VolunteerProfile


class CommandAssistantApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.warden = User.objects.create_user(
            username="assistant-warden",
            password="assistant-test-password",
            role=User.Role.WARDEN,
        )
        self.volunteer = User.objects.create_user(
            username="assistant-volunteer",
            password="assistant-test-password",
            first_name="Asha",
            role=User.Role.VOLUNTEER,
        )
        self.other_volunteer = User.objects.create_user(
            username="other-volunteer",
            password="assistant-test-password",
            first_name="Other Person",
            role=User.Role.VOLUNTEER,
        )

    def post_chat(
        self, message, history=None, current_path=None, language="en-IN",
        conversation_id="assistant-test-conversation-0001",
    ):
        return self.client.post(
            reverse("accounts:command_assistant_chat"),
            data=json.dumps({
                "message": message,
                "history": history or [],
                "current_path": current_path,
                "language": language,
                "conversation_id": conversation_id,
            }),
            content_type="application/json",
        )

    def post_live_tool(
        self, name, args=None, conversation_id="assistant-test-conversation-0001",
        current_turn_text="",
    ):
        return self.client.post(
            reverse("accounts:command_assistant_live_tool"),
            data=json.dumps({
                "name": name,
                "args": args or {},
                "conversation_id": conversation_id,
                "current_turn_text": current_turn_text,
            }),
            content_type="application/json",
        )

    @staticmethod
    def function_call(name, args=None):
        return {
            "parts": [{
                "functionCall": {"name": name, "args": args or {}},
            }],
        }

    @staticmethod
    def model_text(text):
        return {"parts": [{"text": text}]}

    @patch("accounts.assistant_agent._generate_gemini_content")
    def test_warden_event_creation_requires_confirmation_and_uses_event_service(
        self, generate_content
    ):
        self.client.force_login(self.warden)
        event_date = (timezone.localdate() + timezone.timedelta(days=5)).isoformat()
        generate_content.side_effect = [
            self.function_call("update_event_draft", {
                "title": "Assistant Field Exercise",
                "event_date": event_date,
                "event_time": "09:30",
                "location": "District Ground",
                "description": "First aid and response practice.",
                "slots_total": 24,
            }),
            self.model_text("Here is the event preview. Should I create it?"),
            self.function_call("confirm_pending_action"),
            self.model_text("The event was created."),
        ]

        draft_response = self.post_chat(
            "Create an event called Assistant Field Exercise",
            current_path=reverse("events:event_list"),
        )

        self.assertEqual(draft_response.status_code, 200)
        self.assertEqual(draft_response.json()["source"], "agent")
        agent_prompt = json.loads(
            generate_content.call_args_list[0].args[0]["contents"][0]["parts"][0]["text"]
        )
        self.assertEqual(
            agent_prompt["current_page"],
            {"route": "events:event_list", "label": "Warden event management"},
        )
        self.assertFalse(Event.objects.filter(title="Assistant Field Exercise").exists())
        self.assertIn("preview", draft_response.json()["response"].lower())

        confirmation_response = self.post_chat("yes, create it")

        self.assertEqual(confirmation_response.status_code, 200)
        self.assertEqual(Event.objects.count(), 1)
        event = Event.objects.get()
        self.assertEqual(event.created_by, self.warden)
        self.assertEqual(event.event_time.strftime("%H:%M"), "09:30")
        self.assertEqual(event.slots_total, 24)

    @patch("accounts.assistant_agent._generate_gemini_content")
    def test_event_details_are_retained_across_follow_up_turns(
        self, generate_content
    ):
        self.client.force_login(self.warden)
        event_date = (timezone.localdate() + timezone.timedelta(days=3)).isoformat()
        generate_content.side_effect = [
            self.function_call("update_event_draft", {"title": "Two Turn Exercise"}),
            self.model_text("What date, time, place, and capacity should I use?"),
            self.function_call("update_event_draft", {
                "event_date": event_date,
                "event_time": "10:00",
                "location": "Training Hall",
                "slots_total": 12,
            }),
            self.model_text("Here is the complete preview. Please confirm."),
        ]

        first = self.post_chat("Create an event named Two Turn Exercise")
        second = self.post_chat("It is on the date I gave you")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(Event.objects.exists())
        self.assertIn("preview", second.json()["response"].lower())

    @patch("accounts.assistant_agent._generate_gemini_content")
    def test_volunteer_event_registration_is_confirmed_and_uses_opt_in_service(
        self, generate_content
    ):
        self.client.force_login(self.volunteer)
        event = Event.objects.create(
            title="Volunteer Response Drill",
            event_date=timezone.localdate() + timezone.timedelta(days=2),
            location="Training Ground",
            slots_total=1,
            status=Event.Status.SCHEDULED,
        )
        generate_content.side_effect = [
            self.function_call(
                "prepare_event_registration", {"event_id": event.pk}
            ),
            self.model_text("I can register you for the drill. Confirm?"),
            self.function_call("confirm_pending_action"),
            self.model_text("You are registered for the drill."),
        ]

        prepared = self.post_chat("Register me for Volunteer Response Drill")

        self.assertEqual(prepared.status_code, 200)
        self.assertFalse(EventOptIn.objects.filter(event=event).exists())
        self.assertIn("confirm", prepared.json()["response"].lower())

        confirmed = self.post_chat("yes, sign me up")

        self.assertEqual(confirmed.status_code, 200)
        registration = EventOptIn.objects.get(event=event, volunteer=self.volunteer)
        self.assertEqual(registration.status, EventOptIn.Status.OPTED_IN)

    @patch("accounts.assistant_views.run_agent_turn")
    def test_i_confirm_phrase_immediately_completes_pending_volunteer_opt_in(
        self, run_agent_turn
    ):
        self.client.force_login(self.volunteer)
        conversation_id = "assistant-volunteer-confirm-0001"
        event = Event.objects.create(
            title="Urgent Meeting",
            event_date=timezone.localdate() + timezone.timedelta(days=1),
            location="District Hall",
            slots_total=4,
            status=Event.Status.SCHEDULED,
        )
        prepared = self.post_live_tool(
            "prepare_event_registration",
            {"event_id": event.pk},
            conversation_id=conversation_id,
        )
        self.assertEqual(prepared.json()["result"]["status"], "awaiting_confirmation")

        response = self.post_chat(
            "I confirm my registration for the Urgent Meeting.",
            conversation_id=conversation_id,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("You are registered for", response.json()["response"])
        self.assertEqual(
            EventOptIn.objects.get(event=event, volunteer=self.volunteer).status,
            EventOptIn.Status.OPTED_IN,
        )
        self.assertEqual(response.json()["action_result"]["event_id"], event.pk)
        self.assertEqual(
            response.json()["action_result"]["registration_status"],
            "Opted In",
        )
        self.assertContains(
            self.client.get(reverse("events:dashboard_events")),
            f'data-event-card="{event.pk}"',
        )
        run_agent_turn.assert_not_called()

    def test_voice_action_tools_require_confirmation_from_current_user_turn(self):
        self.client.force_login(self.warden)
        conversation_id = "assistant-live-conversation-0001"
        self.post_live_tool("update_event_draft", {
            "title": "Voice Confirm Exercise",
            "event_date": (timezone.localdate() + timezone.timedelta(days=4)).isoformat(),
            "event_time": "11:00",
            "location": "District Ground",
            "slots_total": 10,
        }, conversation_id=conversation_id)

        refused = self.post_live_tool(
            "confirm_pending_action",
            conversation_id=conversation_id,
            current_turn_text="not yet, change the location",
        )

        self.assertEqual(refused.status_code, 200)
        self.assertEqual(
            refused.json()["result"]["status"],
            "explicit_confirmation_required",
        )
        self.assertFalse(Event.objects.filter(title="Voice Confirm Exercise").exists())

        confirmed = self.post_live_tool(
            "confirm_pending_action",
            conversation_id=conversation_id,
            current_turn_text="yes, create it",
        )

        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["result"]["status"], "created")
        self.assertTrue(Event.objects.filter(title="Voice Confirm Exercise").exists())

    def test_volunteer_cannot_use_staff_event_creation_tool(self):
        self.client.force_login(self.volunteer)

        response = self.post_live_tool(
            "update_event_draft",
            {"title": "Unauthorized Event"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Event.objects.filter(title="Unauthorized Event").exists())

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_staff_can_query_applications_without_sensitive_fields(self):
        self.client.force_login(self.warden)
        EnrolmentApplication.objects.create(
            name="Applicant Example",
            phone="9912345678",
            email="applicant-private@example.test",
            address="Private residential address",
            password_hash="never-return-this-hash",
            status=EnrolmentApplication.Status.PENDING,
        )

        response = self.post_chat("Show pending applications")

        self.assertEqual(response.status_code, 200)
        answer = response.json()["response"]
        self.assertIn("Applicant Example", answer)
        self.assertNotIn("9912345678", answer)
        self.assertNotIn("applicant-private@example.test", answer)
        self.assertNotIn("Private residential address", answer)
        self.assertNotIn("never-return-this-hash", answer)

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_volunteer_cannot_query_global_volunteer_roster(self):
        self.client.force_login(self.volunteer)

        response = self.post_chat("Show volunteer details")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "permissions")
        self.assertNotIn("Other Person", response.json()["response"])
        self.assertTrue(response.json()["actions"])
        self.assertTrue(all("/warden/" not in action["url"] for action in response.json()["actions"]))

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_volunteer_sees_upcoming_events_and_only_own_attendance(self):
        self.client.force_login(self.volunteer)
        upcoming = Event.objects.create(
            title="Upcoming Public Exercise",
            event_date="2099-06-01",
            location="Training Ground",
            status=Event.Status.SCHEDULED,
        )
        completed = Event.objects.create(
            title="Past Exercise",
            event_date="2020-06-01",
            location="District Hall",
            status=Event.Status.COMPLETED,
        )
        Attendance.objects.create(
            event=completed,
            volunteer=self.volunteer,
            status=Attendance.Status.PRESENT,
        )
        Attendance.objects.create(
            event=completed,
            volunteer=self.other_volunteer,
            status=Attendance.Status.ABSENT,
        )

        events_response = self.post_chat("Which events are coming up?")
        attendance_response = self.post_chat("What is my attendance?")

        self.assertIn(upcoming.title, events_response.json()["response"])
        self.assertNotIn(completed.title, events_response.json()["response"])
        self.assertIn("1 present", attendance_response.json()["response"])
        self.assertIn("0 absent", attendance_response.json()["response"])
        self.assertNotIn("Other Person", attendance_response.json()["response"])

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_staff_can_query_next_event_participants(self):
        self.client.force_login(self.warden)
        event = Event.objects.create(
            title="Next Response Drill",
            event_date="2099-06-01",
            location="Training Ground",
            status=Event.Status.SCHEDULED,
        )
        EventOptIn.objects.create(event=event, volunteer=self.volunteer)
        EventOptIn.objects.create(event=event, volunteer=self.other_volunteer)

        response = self.post_chat("Who signed up for the next event?")

        self.assertIn("Asha", response.json()["response"])
        self.assertIn("Other Person", response.json()["response"])

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_volunteer_participation_is_limited_to_their_own_records(self):
        self.client.force_login(self.volunteer)
        event = Event.objects.create(
            title="Volunteer-only result",
            event_date="2099-06-01",
            location="Training Ground",
            status=Event.Status.SCHEDULED,
        )
        EventOptIn.objects.create(event=event, volunteer=self.volunteer)
        EventOptIn.objects.create(event=event, volunteer=self.other_volunteer)

        response = self.post_chat("Show my participation")

        self.assertIn(event.title, response.json()["response"])
        self.assertNotIn("Other Person", response.json()["response"])

    def test_chat_endpoint_requires_authentication(self):
        response = self.post_chat("How many volunteers are registered?")

        self.assertEqual(response.status_code, 401)

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_enrolment_guidance_uses_actual_form_and_named_route(self):
        self.client.force_login(self.volunteer)

        response = self.post_chat(
            "Help me with volunteer enrolment",
            current_path=reverse("enrolment:about"),
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["guide_step"], 1)
        self.assertIn("Step 1/6 — Username", payload["response"])
        self.assertIn("does not ask you to upload documents", payload["response"])
        self.assertEqual(payload["actions"][0]["url"], reverse("enrolment:enrol"))
        self.assertIn("Open enrolment form", payload["actions"][0]["label"])

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_enrolment_guidance_advances_one_field_from_multi_turn_history(self):
        self.client.force_login(self.volunteer)
        first_response = self.post_chat("How do I enrol as a volunteer?")
        first = first_response.json()
        history = [
            {"role": "user", "text": "How do I enrol as a volunteer?"},
            {
                "role": "assistant",
                "text": first["response"],
                "guide_step": first["guide_step"],
            },
        ]

        next_response = self.post_chat("Next, please", history=history)

        self.assertEqual(next_response.status_code, 200)
        self.assertEqual(next_response.json()["guide_step"], 2)
        self.assertIn("Step 2/6 — Phone", next_response.json()["response"])
        self.assertIn("10-digit Indian mobile", next_response.json()["response"])

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_document_question_links_official_information_without_inventing_uploads(self):
        self.client.force_login(self.volunteer)

        response = self.post_chat(
            "What documents do I need for the volunteer enrolment form?",
            language="hi-IN",
        )

        payload = response.json()
        self.assertEqual(payload["guide_step"], 0)
        self.assertIn("दस्तावेज़ अपलोड", payload["response"])
        urls = {action["url"] for action in payload["actions"]}
        self.assertEqual(urls, {
            reverse("enrolment:enrol"),
            reverse("enrolment:about"),
        })

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_application_status_only_returns_the_signed_in_volunteers_record(self):
        self.client.force_login(self.volunteer)
        EnrolmentApplication.objects.create(
            name=self.volunteer.username,
            phone="9912345678",
            email="private-status@example.test",
            address="Private status address",
            status=EnrolmentApplication.Status.PENDING,
        )
        EnrolmentApplication.objects.create(
            name=self.other_volunteer.username,
            phone="9912345679",
            email="other-private@example.test",
            address="Other private address",
            status=EnrolmentApplication.Status.REJECTED,
        )

        response = self.post_chat("What is my application status?")

        payload = response.json()
        self.assertIn("pending", payload["response"].lower())
        self.assertNotIn("rejected", payload["response"].lower())
        self.assertNotIn("private-status@example.test", payload["response"])
        self.assertEqual(
            payload["actions"][0]["url"],
            reverse("accounts:my_volunteer_profile"),
        )

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_event_navigation_is_role_specific(self):
        self.client.force_login(self.warden)
        staff_response = self.post_chat("Which events are coming up?")

        self.client.force_login(self.volunteer)
        volunteer_response = self.post_chat("Which events are coming up?")

        self.assertEqual(
            staff_response.json()["actions"][0]["url"],
            reverse("events:event_list"),
        )
        self.assertEqual(
            volunteer_response.json()["actions"][0]["url"],
            reverse("events:dashboard_events"),
        )

    @patch("accounts.assistant_views.ask_gemini", return_value="I can help with that.")
    def test_gemini_receives_resolved_page_and_authorized_navigation_labels(self, ask_gemini):
        self.client.force_login(self.warden)

        response = self.post_chat(
            "Show pending applications",
            current_path=reverse("events:event_list"),
        )

        self.assertEqual(response.status_code, 200)
        call = ask_gemini.call_args
        self.assertEqual(
            call.kwargs["page_context"],
            {"route": "events:event_list", "label": "Warden event management"},
        )
        self.assertEqual(
            call.kwargs["available_actions"][0]["url"],
            reverse("enrolment:review_queue"),
        )
        self.assertEqual(
            response.json()["actions"][0]["url"],
            reverse("enrolment:review_queue"),
        )

    @patch("accounts.assistant_views.ask_gemini", return_value="I can help with that.")
    def test_current_page_context_does_not_disclose_a_staff_route_to_volunteer(self, ask_gemini):
        self.client.force_login(self.volunteer)

        response = self.post_chat(
            "What can I do here?",
            current_path=reverse("events:event_list"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(ask_gemini.call_args.kwargs["page_context"])

    @patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
    @patch("accounts.assistant_views.ask_gemini", return_value="Gemini response")
    def test_configured_gemini_is_called_server_side(self, ask_gemini):
        self.client.force_login(self.warden)

        response = self.post_chat("What can you help me with?")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "gemini")
        self.assertEqual(response.json()["response"], "Gemini response")
        ask_gemini.assert_called_once()

    @patch.dict(os.environ, {"GEMINI_API_KEY": ""})
    def test_live_voice_requires_a_server_side_gemini_key(self):
        self.client.force_login(self.volunteer)

        response = self.client.post(
            reverse("accounts:command_assistant_live_token"),
            data=json.dumps({"language": "en-IN"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("GEMINI_API_KEY", response.json()["error"])

    @patch.dict(os.environ, {"GEMINI_API_KEY": "server-only-test-key"})
    @patch("accounts.assistant_service.urllib.request.urlopen")
    def test_malformed_live_token_response_returns_a_service_error(self, urlopen):
        provider_response = MagicMock()
        provider_response.__enter__.return_value = provider_response
        provider_response.read.return_value = b"[]"
        urlopen.return_value = provider_response
        self.client.force_login(self.volunteer)

        response = self.client.post(
            reverse("accounts:command_assistant_live_token"),
            data=json.dumps({"language": "en-IN"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("unreadable", response.json()["error"])

    @patch.dict(os.environ, {
        "GEMINI_API_KEY": "server-only-test-key",
        "GEMINI_LIVE_MODEL": "gemini-3.8-live",
    })
    @patch("accounts.assistant_service.urllib.request.urlopen")
    def test_live_token_is_single_use_and_constrained_to_the_live_model(self, urlopen):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"name":"auth_tokens/one-time-token"}'
        urlopen.return_value = response
        self.client.force_login(self.warden)

        live_response = self.client.post(
            reverse("accounts:command_assistant_live_token"),
            data=json.dumps({
                "language": "hi-IN",
                "current_path": reverse("events:event_list"),
            }),
            content_type="application/json",
        )

        request = urlopen.call_args.args[0]
        request_payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(live_response.status_code, 200)
        self.assertEqual(live_response.json()["token"], "auth_tokens/one-time-token")
        self.assertEqual(live_response.json()["model"], "gemini-3.8-live")
        self.assertNotIn("server-only-test-key", live_response.content.decode("utf-8"))
        self.assertEqual(request.headers["X-goog-api-key"], "server-only-test-key")
        self.assertEqual(request_payload["uses"], 1)
        self.assertEqual(
            request_payload["bidiGenerateContentSetup"]["model"],
            "models/gemini-3.8-live",
        )
        self.assertIn(
            "systemInstruction",
            request_payload["bidiGenerateContentSetup"],
        )
        self.assertIn(
            "tools",
            request_payload["bidiGenerateContentSetup"],
        )
        tool_names = {
            function["name"]
            for function in request_payload["bidiGenerateContentSetup"]["tools"][0][
                "functionDeclarations"
            ]
        }
        self.assertIn("update_event_draft", tool_names)
        self.assertIn("confirm_pending_action", tool_names)
        self.assertNotIn("prepare_event_registration", tool_names)
        instruction = live_response.json()["setup"]["systemInstruction"]["parts"][0]["text"]
        self.assertIn("English, Hindi, and Punjabi", instruction)
        self.assertIn("Automatically identify the language from incoming speech on every turn", instruction)
        self.assertIn("Never default to English when the user speaks Hindi or Punjabi", instruction)
        self.assertIn("Follow language switches immediately", instruction)
        self.assertIn("Devanagari, Gurmukhi, Roman Hindi, or Roman Punjabi", instruction)
        self.assertIn("Hinglish or Punjlish", instruction)
        self.assertIn("complete spoken answer and its transcription", instruction)
        self.assertNotIn("languageCode", live_response.json()["setup"]["generationConfig"])
        self.assertIn("inputAudioTranscription", live_response.json()["setup"])
        self.assertIn("outputAudioTranscription", live_response.json()["setup"])
        self.assertIn("politely ask them to continue in English, Hindi, or Punjabi", instruction)
        self.assertIn(
            "Warden event management", instruction,
        )
        self.assertEqual(live_response.json()["setup"]["generationConfig"]["responseModalities"], ["AUDIO"])

    def test_live_action_declarations_are_role_scoped(self):
        staff_names = {
            tool["name"] for tool in get_live_function_declarations(self.warden)
        }
        volunteer_names = {
            tool["name"] for tool in get_live_function_declarations(self.volunteer)
        }

        self.assertIn("update_event_draft", staff_names)
        self.assertNotIn("prepare_event_registration", staff_names)
        self.assertIn("prepare_event_registration", volunteer_names)
        self.assertNotIn("update_event_draft", volunteer_names)
        self.assertIn("confirm_pending_action", volunteer_names)

    def test_agent_task_intent_supports_hindi_and_punjabi_without_capturing_queries(self):
        self.assertTrue(is_agent_task_turn(
            self.warden, "कृपया नया कार्यक्रम बनाइए", "assistant-hindi-task-00001"
        ))
        self.assertTrue(is_agent_task_turn(
            self.warden, "ਇੱਕ ਨਵਾਂ ਸਮਾਗਮ ਬਣਾਓ", "assistant-punjabi-task-0001"
        ))
        self.assertTrue(is_agent_task_turn(
            self.volunteer, "मुझे इस कार्यक्रम में शामिल करें", "assistant-hindi-task-00002"
        ))
        self.assertTrue(is_agent_task_turn(
            self.volunteer, "ਮੈਨੂੰ ਇਸ ਸਮਾਗਮ ਵਿੱਚ ਸ਼ਾਮਲ ਕਰੋ", "assistant-punjabi-task-001"
        ))
        self.assertFalse(is_agent_task_turn(
            self.volunteer, "Which events are coming up?", "assistant-readonly-task-0001"
        ))

    def test_live_tool_functions_recheck_role_and_return_safe_results(self):
        self.client.force_login(self.warden)
        staff_response = self.post_live_tool("get_volunteer_count")

        self.assertEqual(staff_response.status_code, 200)
        self.assertEqual(staff_response.json()["result"]["data"]["total"], 2)

        self.client.force_login(self.volunteer)
        denied_response = self.post_live_tool("get_volunteer_count")

        self.assertEqual(denied_response.status_code, 403)
        self.assertNotIn("total", denied_response.json())

    def test_live_tool_functions_are_authenticated(self):
        response = self.post_live_tool("list_upcoming_events")

        self.assertEqual(response.status_code, 401)

    def test_authenticated_pages_include_the_assistant_but_public_pages_do_not(self):
        response = self.client.get(reverse("events:dashboard"), follow=True)
        self.assertNotContains(response, 'id="cdvms-assistant"')
        self.assertContains(response, 'id="cdvms-public-assistant"')

        self.client.force_login(self.volunteer)
        response = self.client.get(reverse("events:dashboard"))

        self.assertContains(response, 'id="cdvms-assistant"')
        self.assertNotContains(response, 'id="cdvms-public-assistant"')
        self.assertContains(response, "command-assistant.js")


class CommandAssistantDataTests(TestCase):
    def test_registered_volunteer_context_contains_no_contact_fields(self):
        volunteer = User.objects.create_user(
            username="privacy-volunteer",
            password="assistant-test-password",
            first_name="Privacy",
            email="private@example.test",
            phone="9988776655",
            role=User.Role.VOLUNTEER,
        )
        VolunteerProfile.objects.create(
            user=volunteer,
            volunteer_id_code="CDV-B1-T900",
            address="Private address",
            batch=1,
            token_number=900,
        )

        self.client.force_login(
            User.objects.create_user(
                username="privacy-warden",
                password="assistant-test-password",
                role=User.Role.WARDEN,
            )
        )
        response = self.client.post(
            reverse("accounts:command_assistant_chat"),
            data=json.dumps({"message": "Show volunteer details"}),
            content_type="application/json",
        )

        answer = response.json()["response"]
        self.assertIn("Privacy", answer)
        self.assertIn("CDV-B1-T900", answer)
        self.assertNotIn("private@example.test", answer)
        self.assertNotIn("9988776655", answer)
        self.assertNotIn("Private address", answer)
