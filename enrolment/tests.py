"""
Tests for the enrolment app: public site (Phase 1) + review workflow (Phase 2).

Run with: python manage.py test enrolment
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import VolunteerProfile
from events.models import Event, MediaItem
from .forms import EnrolmentApplicationForm
from .models import EnrolmentApplication, LeadershipContact


class PublicPagesTest(TestCase):
    def test_home_page_loads(self):
        response = self.client.get(reverse("enrolment:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enrolment")
        self.assertContains(response, "Serve Chandigarh. Be prepared.")
        self.assertContains(response, "Explore Civil Defence")
        self.assertContains(response, "Active volunteers")


    def test_homepage_shows_counts_from_local_records(self):
        warden = User.objects.create_user(
            username="home-warden", password="pass1234", role=User.Role.WARDEN,
        )
        volunteer = User.objects.create_user(
            username="home-volunteer", password="pass1234", role=User.Role.VOLUNTEER,
        )
        VolunteerProfile.objects.create(
            user=volunteer, volunteer_id_code="CDV-B1-T001", batch=1, token_number=1,
        )
        inactive_volunteer = User.objects.create_user(
            username="inactive-volunteer", password="pass1234", role=User.Role.VOLUNTEER,
        )
        VolunteerProfile.objects.create(
            user=inactive_volunteer,
            volunteer_id_code="CDV-B1-T002",
            batch=1,
            token_number=2,
            status=VolunteerProfile.Status.INACTIVE,
        )
        today = timezone.localdate()
        future_event = Event.objects.create(
            title="Future Exercise", event_date=today + timedelta(days=3),
            location="Sector Ground", slots_total=10, created_by=warden,
        )
        Event.objects.create(
            title="Past Exercise", event_date=today - timedelta(days=3),
            location="Sector Ground", slots_total=10, created_by=warden,
        )
        Event.objects.create(
            title="Cancelled Exercise", event_date=today + timedelta(days=4),
            location="Sector Ground", slots_total=10, created_by=warden,
            status=Event.Status.CANCELLED,
        )
        MediaItem.objects.create(
            event=future_event, image="event_media/home-test.png", caption="Drill photo",
        )

        response = self.client.get(reverse("enrolment:home"))

        self.assertEqual(response.context["active_volunteer_count"], 1)
        self.assertEqual(response.context["upcoming_event_count"], 1)
        self.assertEqual(response.context["activity_photo_count"], 1)

    def test_homepage_carousel_uses_latest_twelve_photos_and_has_controls(self):
        warden = User.objects.create_user(
            username="carousel-warden", password="pass1234", role=User.Role.WARDEN,
        )
        event = Event.objects.create(
            title="Community Exercise", event_date=timezone.localdate(),
            location="Sector Ground", slots_total=10, created_by=warden,
        )
        first_upload = timezone.now() - timedelta(hours=1)
        for number in range(13):
            item = MediaItem.objects.create(
                event=event,
                image=f"event_media/carousel-{number}.png",
                caption=f"Photo {number}",
            )
            MediaItem.objects.filter(pk=item.pk).update(
                uploaded_at=first_upload + timedelta(minutes=number),
            )

        response = self.client.get(reverse("enrolment:home"))
        photos = list(response.context["recent_media"])

        self.assertEqual(len(photos), 12)
        self.assertEqual(photos[0].caption, "Photo 12")
        self.assertEqual(photos[-1].caption, "Photo 1")
        self.assertContains(response, 'data-bs-interval="5000"')
        self.assertContains(response, "Previous activity photo")
        self.assertContains(response, "Next activity photo")
        self.assertContains(response, 'aria-label="Show activity photo 1"')

    def test_homepage_labels_illustrations_until_activity_photos_are_uploaded(self):
        response = self.client.get(reverse("enrolment:home"))

        self.assertContains(response, "Sample artwork")
        self.assertContains(response, "alt=\"Illustration: Rescue drill training\"")

    def test_about_page_loads(self):
        response = self.client.get(reverse("enrolment:about"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Background")
        self.assertContains(response, "Law and policy")
        self.assertContains(response, "Training and support")
        self.assertContains(response, "https://civildefencevolunteers.gov.in/About_Civil_Defence.aspx")

    def test_public_pages_show_only_brand_logos_that_exist(self):
        def find_logo(path):
            if path == "img/branding/civil-defence.png":
                return "/project/static/img/branding/civil-defence.png"
            return None

        with patch("enrolment.views.finders.find", side_effect=find_logo):
            response = self.client.get(reverse("enrolment:about"))

        self.assertContains(response, 'alt="Civil Defence"')
        self.assertNotContains(response, 'alt="Fire Services"')


class LanguageSelectionTest(TestCase):
    def test_language_selector_submits_immediately_without_apply_button(self):
        response = self.client.get(reverse("enrolment:home"))

        self.assertContains(response, 'onchange="this.form.requestSubmit()"')
        self.assertNotContains(response, ">Apply<")

    def test_selected_language_persists_and_translates_the_homepage(self):
        home_url = reverse("enrolment:home")
        localized_headlines = {
            "hi": "चंडीगढ़ की सेवा करें। तैयार रहें।",
            "pa": "ਚੰਡੀਗੜ੍ਹ ਦੀ ਸੇਵਾ ਕਰੋ। ਤਿਆਰ ਰਹੋ।",
        }
        localized_phone_labels = {"hi": "फ़ोन", "pa": "ਫ਼ੋਨ"}

        for language, headline in localized_headlines.items():
            response = self.client.post(
                reverse("set_language"),
                {"language": language, "next": home_url},
            )
            self.assertRedirects(response, home_url)

            response = self.client.get(home_url)
            self.assertEqual(response.wsgi_request.LANGUAGE_CODE, language)
            self.assertContains(response, f'<html lang="{language}">')
            self.assertContains(response, headline)

            response = self.client.get(reverse("enrolment:enrol"))
            self.assertContains(response, localized_phone_labels[language])

    def test_javascript_catalog_uses_the_selected_language(self):
        localized_messages = {
            "hi": "Gemini बोल रहा है। आप कभी भी बीच में रोक सकते हैं।",
            "pa": "Gemini ਬੋਲ ਰਿਹਾ ਹੈ। ਤੁਸੀਂ ਕਿਸੇ ਵੀ ਸਮੇਂ ਵਿਚਕਾਰ ਰੋਕ ਸਕਦੇ ਹੋ।",
        }

        for language, message in localized_messages.items():
            self.client.cookies["django_language"] = language
            response = self.client.get(reverse("javascript_catalog"))
            self.assertContains(response, message.encode("unicode_escape").decode("ascii"))


class LeadershipDirectoryTest(TestCase):
    def test_directory_shows_active_contacts_in_display_order(self):
        second = LeadershipContact.objects.create(
            name="District Officer", designation="SDM", display_order=2,
        )
        first = LeadershipContact.objects.create(
            name="District Controller", designation="Deputy Commissioner", display_order=1,
        )
        LeadershipContact.objects.create(
            name="Former Warden", designation="Chief Warden", display_order=0, is_active=False,
        )

        response = self.client.get(reverse("enrolment:leadership"))

        self.assertEqual(response.status_code, 200)
        contacts = list(response.context["contacts"])
        self.assertEqual(contacts, [first, second])
        self.assertContains(response, "District Controller")
        self.assertContains(response, "District Officer")
        self.assertNotContains(response, "Former Warden")

    def test_directory_has_clear_empty_state(self):
        response = self.client.get(reverse("enrolment:leadership"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The directory is being updated")

    def test_admin_can_add_and_edit_leadership_contact(self):
        admin = User.objects.create_superuser(
            username="content-admin", email="admin@example.com", password="pass1234",
        )
        self.client.force_login(admin)
        add_url = reverse("admin:enrolment_leadershipcontact_add")
        self.client.post(add_url, {
            "name": "District Officer",
            "designation": "SDM Central",
            "office": "District Office",
            "office_phone": "0172000000",
            "office_email": "sdm@example.gov.in",
            "display_order": "3",
            "is_active": "on",
            "_save": "Save",
        })
        contact = LeadershipContact.objects.get(name="District Officer")
        self.assertEqual(contact.display_order, 3)
        self.assertTrue(contact.is_active)

        edit_url = reverse("admin:enrolment_leadershipcontact_change", args=[contact.pk])
        self.client.post(edit_url, {
            "name": contact.name,
            "designation": contact.designation,
            "office": contact.office,
            "office_phone": contact.office_phone,
            "office_email": contact.office_email,
            "display_order": "1",
            "_save": "Save",
        })
        contact.refresh_from_db()
        self.assertEqual(contact.display_order, 1)
        self.assertFalse(contact.is_active)


class EnrolmentFlowTest(TestCase):
    def valid_data(self):
        return {
            "name": "Agrima Test",
            "phone": "9876543210",
            "email": "agrima@example.com",
            "address": "Ward 4, Model Town",
            "password": "Citizen-pass-123",
            "password_confirmation": "Citizen-pass-123",
        }

    def test_valid_submission_creates_pending_application(self):
        response = self.client.post(reverse("enrolment:enrol"), self.valid_data())
        # The citizen sees a real confirmation page, not a silent redirect.
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Application Received")
        application = EnrolmentApplication.objects.get(email="agrima@example.com")
        self.assertEqual(application.status, EnrolmentApplication.Status.PENDING)

    def test_invalid_phone_is_rejected(self):
        data = self.valid_data() | {"phone": "12345"}  # too short / wrong start
        response = self.client.post(reverse("enrolment:enrol"), data)
        self.assertEqual(response.status_code, 200)          # form re-renders…
        self.assertContains(response, "valid 10-digit")      # …with the error
        self.assertFalse(EnrolmentApplication.objects.exists())

    def test_existing_username_is_rejected(self):
        User.objects.create_user(username="vol2", password="vol-pass-123")
        response = self.client.post(
            reverse("enrolment:enrol"),
            self.valid_data() | {"name": "vol2"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "username is already in use")

    def test_pending_username_is_rejected(self):
        EnrolmentApplication.objects.create(
            name="vol2",
            phone="9876543210",
            email="existing@example.com",
            address="Existing address",
            status=EnrolmentApplication.Status.PENDING,
        )
        response = self.client.post(
            reverse("enrolment:enrol"),
            self.valid_data() | {"name": "vol2"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "pending application")

    def test_phone_normalisation_strips_country_code(self):
        form = EnrolmentApplicationForm(data=self.valid_data() | {"phone": "+91 98765 43210"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["phone"], "9876543210")


# --- Review workflow (Phase 2) ----------------------------------------------

User = get_user_model()


def make_warden():
    return User.objects.create_user(
        username="warden1", password="warden-pass-123", role=User.Role.WARDEN,
        first_name="Warden One", email="warden@example.com",
    )


def make_application(**overrides):
    data = {
        "name": "Agrima Citizen", "phone": "9876543210",
        "email": "citizen@example.com", "address": "Ward 4, Model Town",
        "password_hash": make_password("Citizen-pass-123"),
    }
    data |= overrides
    return EnrolmentApplication.objects.create(**data)


class LoginAccessTest(TestCase):
    def test_login_page_loads(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)

    def test_review_queue_requires_login(self):
        # Anonymous users are pushed to the login page, not shown data.
        response = self.client.get(reverse("enrolment:review_queue"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)

    def test_volunteer_gets_403_on_review_queue(self):
        User.objects.create_user(username="v1", password="v-pass-123", role=User.Role.VOLUNTEER)
        self.client.login(username="v1", password="v-pass-123")
        response = self.client.get(reverse("enrolment:review_queue"))
        self.assertEqual(response.status_code, 403)

    def test_role_router_sends_warden_to_event_dashboard(self):
        make_warden()
        self.client.login(username="warden1", password="warden-pass-123")
        response = self.client.get(reverse("accounts:role_router"))
        self.assertRedirects(response, reverse("events:event_list"))


class ApprovalFlowTest(TestCase):
    def setUp(self):
        self.warden = make_warden()
        self.client.login(username="warden1", password="warden-pass-123")

    def _approve(self, application_id):
        return self.client.post(reverse("enrolment:review_approve", args=[application_id]))

    def test_approve_creates_user_and_profile(self):
        application = make_application()
        response = self._approve(application.id)

        self.assertRedirects(response, reverse("enrolment:review_queue"))
        application.refresh_from_db()
        self.assertEqual(application.status, EnrolmentApplication.Status.APPROVED)
        self.assertEqual(application.reviewed_by, self.warden)

        user = User.objects.get(email="citizen@example.com")
        self.assertEqual(user.username, "Agrima Citizen")
        self.assertEqual(user.role, User.Role.VOLUNTEER)
        self.assertTrue(user.check_password("Citizen-pass-123"))
        self.assertTrue(check_password("Citizen-pass-123", application.password_hash))
        self.client.logout()
        self.assertTrue(self.client.login(username="Agrima Citizen", password="Citizen-pass-123"))
        profile = user.volunteer_profile
        self.assertEqual(profile.batch, 1)
        self.assertEqual(profile.token_number, 1)
        self.assertEqual(profile.volunteer_id_code, "CDV-B1-T001")

    def test_token_numbers_increment(self):
        for i in range(1, 3):
            app = make_application(
                name=f"Agrima Citizen {i}",
                email=f"c{i}@example.com",
            )
            self._approve(app.id)
        last = User.objects.order_by("-id").first().volunteer_profile
        self.assertEqual(last.token_number, 2)

    def test_double_approve_creates_only_one_account(self):
        application = make_application()
        self._approve(application.id)                      # first reviewer clicks
        self._approve(application.id)                      # second reviewer clicks
        # Exactly one account exists and no pending row remains.
        self.assertEqual(User.objects.filter(email="citizen@example.com").count(), 1)
        application.refresh_from_db()
        self.assertEqual(application.status, EnrolmentApplication.Status.APPROVED)

    def test_reject_sets_status_without_account(self):
        application = make_application()
        response = self.client.post(reverse("enrolment:review_reject", args=[application.id]))
        self.assertRedirects(response, reverse("enrolment:review_queue"))
        application.refresh_from_db()
        self.assertEqual(application.status, EnrolmentApplication.Status.REJECTED)
        self.assertFalse(User.objects.filter(email="citizen@example.com").exists())
