"""Tests for the public Civil Defence knowledge assistant."""

import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.core.cache import caches
from django.utils import translation
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from .public_assistant.ingestion import (
    SourceIngestionError,
    _extract_pdf,
    _extract_html,
    _validate_source,
    rebuild_knowledge_index,
)
from .public_assistant.retrieval import retrieve_relevant_chunks
from .public_assistant.service import answer_public_question
from .public_assistant.sources import GovernmentSource


TEST_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "public-assistant-tests-default",
    },
    "public_assistant": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "public-assistant-tests-throttle",
    },
}


@override_settings(
    DEBUG=True,
    PUBLIC_ASSISTANT_REDIS_CONFIGURED=False,
    CACHES=TEST_CACHES,
)
class PublicAssistantViewTests(TestCase):
    def setUp(self):
        caches["public_assistant"].clear()
        self.chat_url = reverse("enrolment:public_assistant_chat")

    def post_question(self, message="What is Civil Defence?", **extra):
        payload = {"message": message, **extra}
        return self.client.post(
            self.chat_url,
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_public_homepage_shows_guest_widget_without_private_assistant(self):
        response = self.client.get(reverse("enrolment:home"))

        self.assertContains(response, 'id="cdvms-public-assistant"')
        self.assertNotContains(response, 'id="cdvms-assistant"')
        self.assertContains(response, reverse("enrolment:public_assistant_chat"))
        self.assertContains(response, 'class="public-assistant-language"')
        self.assertContains(
            response,
            'class="assistant-voice-toggle public-assistant-voice-toggle"',
        )

    def test_public_widget_uses_the_selected_site_language(self):
        for language, translated_label in (
            ("hi", "नागरिक सुरक्षा मार्गदर्शिका"),
            ("pa", "ਸਿਵਲ ਡਿਫੈਂਸ ਮਾਰਗਦਰਸ਼ਕ"),
        ):
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                response = self.client.get(reverse("enrolment:home"))
                self.assertContains(response, translated_label)

    def test_signed_in_page_shows_only_the_command_assistant(self):
        volunteer = User.objects.create_user(
            username="public-chat-volunteer",
            password="test-password",
            role=User.Role.VOLUNTEER,
        )
        self.client.force_login(volunteer)

        response = self.client.get(reverse("enrolment:home"))

        self.assertNotContains(response, 'id="cdvms-public-assistant"')
        self.assertContains(response, 'id="cdvms-assistant"')

    @patch("enrolment.public_assistant.views.answer_public_question")
    def test_anonymous_visitor_gets_answer_and_official_sources(self, answer):
        answer.return_value = {
            "answer": "Civil Defence supports community preparedness.",
            "sources": [{
                "title": "Chandigarh State Disaster Management Authority",
                "url": "https://chandigarh.gov.in/sdma",
            }],
        }

        response = self.post_question()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["sources"][0]["url"],
            "https://chandigarh.gov.in/sdma",
        )
        answer.assert_called_once()

    def test_invalid_json_is_rejected(self):
        response = self.client.post(
            self.chat_url,
            data="{",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    @patch("enrolment.public_assistant.views.answer_public_question")
    def test_guest_can_select_the_chat_reply_language(self, answer):
        answer.return_value = {"answer": "उत्तर", "sources": []}

        response = self.post_question(language="hi-IN")

        self.assertEqual(response.status_code, 200)
        answer.assert_called_once_with("What is Civil Defence?", [], "Hindi")

    def test_unsupported_chat_language_is_rejected(self):
        response = self.post_question(language="fr-FR")

        self.assertEqual(response.status_code, 400)

    def test_public_endpoint_requires_csrf(self):
        csrf_client = Client(enforce_csrf_checks=True)

        response = csrf_client.post(
            self.chat_url,
            data=json.dumps({"message": "What is Civil Defence?"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)

    @override_settings(DEBUG=False, PUBLIC_ASSISTANT_REDIS_CONFIGURED=False)
    def test_production_public_chat_requires_shared_redis_cache(self):
        response = self.post_question()

        self.assertEqual(response.status_code, 503)

    @patch("enrolment.public_assistant.views.answer_public_question")
    def test_guest_requests_are_rate_limited(self, answer):
        answer.return_value = {"answer": "Source-grounded answer.", "sources": []}

        responses = [self.post_question() for _ in range(9)]

        self.assertTrue(all(response.status_code == 200 for response in responses[:8]))
        self.assertEqual(responses[8].status_code, 429)


class PublicAssistantRetrievalTests(TestCase):
    def test_enrolment_question_links_to_the_existing_application_form(self):
        with (
            patch("enrolment.public_assistant.service.retrieve_relevant_chunks") as retrieve,
            patch("enrolment.public_assistant.service._generate_gemini_content") as generate,
        ):
            result = answer_public_question("How can I enrol?", [], "English")

        self.assertIn("Warden Head reviews the application", result["answer"])
        self.assertEqual(
            result["sources"][0]["url"],
            reverse("enrolment:enrol"),
        )
        retrieve.assert_not_called()
        generate.assert_not_called()

    def test_enrolment_answer_follows_the_selected_language(self):
        with translation.override("hi"):
            result = answer_public_question("How can I enrol?", [], "Hindi")

        self.assertIn("नागरिक सुरक्षा स्वयंसेवक", result["answer"])
        self.assertEqual(
            result["sources"][0]["title"],
            "स्वयंसेवक नामांकन",
        )

    def test_no_retrieved_evidence_returns_abstention_without_calling_gemini(self):
        with (
            patch("enrolment.public_assistant.service.retrieve_relevant_chunks", return_value=[]),
            patch("enrolment.public_assistant.service._generate_gemini_content") as generate,
        ):
            result = answer_public_question("Who is my volunteer warden?", [], "English")

        self.assertEqual(result["sources"], [])
        self.assertIn("couldn't find reliable information", result["answer"])
        generate.assert_not_called()

    def test_no_evidence_abstention_uses_the_selected_language(self):
        with (
            patch("enrolment.public_assistant.service.retrieve_relevant_chunks", return_value=[]),
            patch("enrolment.public_assistant.service._generate_gemini_content") as generate,
        ):
            result = answer_public_question("Who is my volunteer warden?", [], "Punjabi")

        self.assertIn("ਭਰੋਸੇਯੋਗ ਜਾਣਕਾਰੀ", result["answer"])
        self.assertEqual(result["sources"], [])
        generate.assert_not_called()

    def test_model_urls_are_removed_and_sources_come_from_index_metadata(self):
        chunks = [{
            "title": "Chandigarh SDMA",
            "url": "https://chandigarh.gov.in/sdma",
            "text": "The district has an official disaster-management plan.",
            "page": None,
            "source_refs": [{
                "source_name": "Chandigarh SDMA",
                "title": "District disaster-management plan",
                "url": "https://chandigarh.gov.in/sdma",
                "page": 5,
                "source_date": "2025-02-14",
                "source_file": "plans/district-plan.pdf",
            }],
        }]
        with (
            patch("enrolment.public_assistant.service.retrieve_relevant_chunks", return_value=chunks),
            patch(
                "enrolment.public_assistant.service._generate_gemini_content",
                return_value={"parts": [{"text": "The district has a plan. https://fake.example"}]},
            ),
        ):
            result = answer_public_question("Tell me about the district plan.", [], "English")

        self.assertNotIn("fake.example", result["answer"])
        self.assertEqual(result["sources"][0]["url"], "https://chandigarh.gov.in/sdma")
        self.assertEqual(result["sources"][0]["page"], 5)
        self.assertEqual(result["sources"][0]["source_date"], "2025-02-14")

    def test_local_pdf_without_official_url_is_named_with_its_page(self):
        chunks = [{
            "title": "National disaster plan",
            "url": "",
            "source_type": "local",
            "source_file": "plans/national-plan.pdf",
            "page": 12,
            "source_refs": [{
                "source_name": "National disaster plan",
                "title": "National disaster plan",
                "url": "",
                "page": 12,
                "source_file": "plans/national-plan.pdf",
                "source_date": "",
            }],
            "text": "Civil Defence volunteers support national disaster preparedness.",
        }]
        with (
            patch("enrolment.public_assistant.service.retrieve_relevant_chunks", return_value=chunks),
            patch(
                "enrolment.public_assistant.service._generate_gemini_content",
                return_value={"parts": [{"text": "Volunteers support preparedness."}]},
            ),
        ):
            result = answer_public_question("How do volunteers help preparedness?", [], "English")

        self.assertEqual(result["sources"], [])
        self.assertIn("National disaster plan (PDF page 12)", result["answer"])
        self.assertIn("no official URL is recorded", result["answer"])

    def test_retrieval_returns_only_relevant_approved_chunks(self):
        index = {
            "version": 2,
            "chunks": [
                {
                    "title": "Official plan",
                    "url": "https://chandigarh.gov.in/sdma",
                    "text": "Civil Defence plan details.",
                },
                {
                    "title": "Unapproved",
                    "url": "https://example.com/fake",
                    "text": "Do not return this.",
                },
                {
                    "title": "Malformed entry",
                    "url": None,
                    "text": "Malformed source metadata.",
                },
                {
                    "title": "Local emergency guidance",
                    "url": "",
                    "source_type": "local",
                    "source_file": "guides/emergency.txt",
                    "text": "Local civil defence emergency guidance.",
                },
                {
                    "title": "Unsafe local path",
                    "url": "",
                    "source_type": "local",
                    "source_file": "../outside.txt",
                    "text": "Unsafe civil defence emergency guidance.",
                },
                {
                    "title": "Unrelated",
                    "url": "https://ndma.gov.in/en/",
                    "text": "Unrelated material.",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            index_path = Path(temporary_directory) / "index.json"
            index_path.write_text(json.dumps(index), encoding="utf-8")
            with override_settings(PUBLIC_ASSISTANT_INDEX_PATH=index_path):
                result = retrieve_relevant_chunks("Civil Defence plan")

        self.assertEqual(
            [chunk["title"] for chunk in result],
            ["Official plan", "Local emergency guidance"],
        )

    def test_local_retrieval_matches_hindi_passages(self):
        index = {
            "version": 2,
            "chunks": [
                {
                    "title": "नागरिक सुरक्षा प्रशिक्षण",
                    "url": "https://chandigarh.gov.in/sdma",
                    "text": "स्वयंसेवक नागरिक सुरक्षा प्रशिक्षण में भाग लेते हैं।",
                },
                {
                    "title": "ਸਰਕਾਰੀ ਯੋਜਨਾ",
                    "url": "https://ndma.gov.in/en/",
                    "text": "ਇਹ ਦਸਤਾਵੇਜ਼ ਹੋਰ ਸਰਕਾਰੀ ਜਾਣਕਾਰੀ ਬਾਰੇ ਹੈ।",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            index_path = Path(temporary_directory) / "index.json"
            index_path.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
            with override_settings(PUBLIC_ASSISTANT_INDEX_PATH=index_path):
                result = retrieve_relevant_chunks("नागरिक सुरक्षा प्रशिक्षण")

        self.assertEqual([chunk["title"] for chunk in result], ["नागरिक सुरक्षा प्रशिक्षण"])

    @patch("enrolment.public_assistant.ingestion._download_source")
    def test_index_rebuild_does_not_call_gemini_embeddings(self, download_source):
        source = GovernmentSource(
            "test-source",
            "Official Civil Defence page",
            "https://chandigarh.gov.in/sdma",
            "html",
            "en",
        )
        body = (
            b"<html><body><h1>Civil Defence guidance</h1><p>"
            b"Official guidance explains community preparedness and safe response "
            b"during emergencies for residents and trained volunteers."
            b"</p></body></html>"
        )
        download_source.return_value = (source.url, "text/html", body)

        with tempfile.TemporaryDirectory() as temporary_directory:
            index_path = Path(temporary_directory) / "index.json"
            knowledge_base_path = Path(temporary_directory) / "knowledge"
            knowledge_base_path.mkdir()
            (knowledge_base_path / "baseline.txt").write_text(
                "Civil Defence baseline knowledge for testing index rebuilds.",
                encoding="utf-8",
            )
            with (
                override_settings(PUBLIC_ASSISTANT_INDEX_PATH=index_path),
                override_settings(
                    PUBLIC_ASSISTANT_KNOWLEDGE_BASE_PATH=knowledge_base_path
                ),
                patch("enrolment.public_assistant.ingestion.SOURCES", (source,)),
            ):
                result = rebuild_knowledge_index()
            index = json.loads(index_path.read_text(encoding="utf-8"))

        self.assertEqual(result["source_count"], 2)
        self.assertEqual(index["version"], 2)
        self.assertNotIn("embedding_model", index)
        self.assertNotIn("embedding", index["chunks"][0])


class LocalKnowledgeIngestionTests(TestCase):
    def rebuild_from(self, root, index_path):
        with (
            override_settings(
                PUBLIC_ASSISTANT_KNOWLEDGE_BASE_PATH=root,
                PUBLIC_ASSISTANT_INDEX_PATH=index_path,
            ),
            patch("enrolment.public_assistant.ingestion.SOURCES", ()),
        ):
            return rebuild_knowledge_index()

    def test_txt_and_csv_sources_keep_metadata_and_merge_duplicate_provenance(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "knowledge"
            root.mkdir()
            (root / "metadata").mkdir()
            (root / "metadata" / "source_register.csv").write_text(
                "source_id,source_title,source_url,source_date,category,extraction_status\n"
                "SRC-1,Chandigarh Preparedness Guide,"
                "https://chdpr.gov.in/order/519,2025-05-20,Preparedness,Verified\n",
                encoding="utf-8",
            )
            text = (
                "# Emergency response protocol\n"
                "Category: Preparedness\n"
                "Source URL: https://chdpr.gov.in/order/519\n"
                "Verification status: Verified\n"
                "Use the emergency response protocol to coordinate civil defence "
                "volunteers during a flood warning.\n"
            )
            (root / "response.txt").write_text(text, encoding="utf-8")
            (root / "response-copy.txt").write_text(text, encoding="utf-8")
            (root / "updates.csv").write_text(
                "source_id,title,source_url,source_date,category,description\n"
                "UPD-1,Volunteer training notice,"
                "https://chandigarh.gov.in/sdma,2025-06-02,Training,"
                "Training begins for civil defence volunteers.\n",
                encoding="utf-8",
            )
            index_path = root.parent / "index.json"

            result = self.rebuild_from(root, index_path)
            index = json.loads(index_path.read_text(encoding="utf-8"))

        protocol_chunks = [
            chunk for chunk in index["chunks"]
            if "emergency response protocol" in chunk["text"].casefold()
        ]
        self.assertEqual(len(protocol_chunks), 1)
        self.assertEqual(len(protocol_chunks[0]["source_refs"]), 2)
        self.assertEqual(
            protocol_chunks[0]["source_refs"][0]["source_name"],
            "Chandigarh Preparedness Guide",
        )
        self.assertEqual(
            protocol_chunks[0]["source_refs"][0]["url"],
            "https://chdpr.gov.in/order/519",
        )
        self.assertEqual(
            protocol_chunks[0]["source_refs"][0]["source_date"],
            "2025-05-20",
        )
        self.assertTrue(any("Volunteer training notice" in chunk["title"] for chunk in index["chunks"]))
        self.assertGreaterEqual(result["source_count"], 4)

    def test_pdf_over_300_pages_is_indexed_with_page_numbers(self):
        class FakePage:
            def __init__(self, page_number):
                self.page_number = page_number

            def extract_text(self):
                return (
                    f"Page {self.page_number} civil defence guidance. "
                    * 12
                )

        class FakeReader:
            is_encrypted = False

            def __init__(self, _stream, strict=False):
                self.pages = [FakePage(number) for number in range(1, 385)]

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "knowledge"
            root.mkdir()
            (root / "metadata").mkdir()
            (root / "metadata" / "source_register.csv").write_text(
                "source_id,source_title,source_url,source_date,source_file\n"
                "NDMP,National Disaster Plan,"
                "https://ndrf.mha.gov.in/resources/national-plan.pdf,"
                "2019-01-01,national-plan.pdf\n",
                encoding="utf-8",
            )
            (root / "national-plan.pdf").write_bytes(b"%PDF-1.7 placeholder")
            index_path = root.parent / "index.json"
            with patch("enrolment.public_assistant.ingestion.PdfReader", FakeReader):
                result = self.rebuild_from(root, index_path)
            index = json.loads(index_path.read_text(encoding="utf-8"))

        pdf_chunks = [chunk for chunk in index["chunks"] if chunk.get("page")]
        self.assertEqual(result["failed_local_sources"], [])
        self.assertEqual(max(chunk["page"] for chunk in pdf_chunks), 384)
        self.assertEqual(len(pdf_chunks), 384)
        last_page = next(chunk for chunk in pdf_chunks if chunk["page"] == 384)
        self.assertEqual(
            last_page["url"],
            "https://ndrf.mha.gov.in/resources/national-plan.pdf#page=384",
        )

    def test_pdf_page_extraction_error_skips_only_that_page(self):
        class FakePage:
            def __init__(self, text):
                self.text = text

            def extract_text(self):
                if self.text is None:
                    raise ValueError("malformed page")
                return self.text

        class FakeReader:
            is_encrypted = False

            def __init__(self, _stream, strict=False):
                self.pages = [
                    FakePage("Page one guidance"),
                    FakePage(None),
                    FakePage("Page three guidance"),
                ]

        source = GovernmentSource(
            "local-pdf",
            "Local disaster plan",
            "",
            "pdf",
            "en",
            required=False,
        )
        with (
            patch("enrolment.public_assistant.ingestion.PdfReader", FakeReader),
            self.assertLogs("enrolment.public_assistant.ingestion", level="WARNING") as logs,
        ):
            pages = _extract_pdf(source, b"%PDF-1.7 placeholder")

        self.assertEqual([page["page"] for page in pages], [1, 3])
        self.assertIn("Could not extract PDF page 2", logs.output[0])

    def test_failed_local_pdf_is_reported_without_discarding_valid_local_text(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "knowledge"
            root.mkdir()
            (root / "broken.pdf").write_bytes(b"not a pdf")
            (root / "valid.txt").write_text(
                "Civil Defence guidance describes how volunteers prepare for emergencies.",
                encoding="utf-8",
            )
            index_path = root.parent / "index.json"

            result = self.rebuild_from(root, index_path)
            index = json.loads(index_path.read_text(encoding="utf-8"))

        self.assertEqual(result["failed_local_sources"][0][0], "broken.pdf")
        self.assertTrue(any(chunk["source_file"] == "valid.txt" for chunk in index["chunks"]))

    def test_html_ingestion_strips_executable_and_navigation_content(self):
        source = GovernmentSource(
            "test-source",
            "Test source",
            "https://chandigarh.gov.in/sdma",
            "html",
            "en",
        )
        page = (
            b"<html><head><title>Official page</title></head><body>"
            b"<nav>Navigation text</nav><h1>Civil Defence information</h1>"
            b"<script>secret = true</script><p>Verified government guidance is published "
            b"for residents to support preparedness and safe community response.</p>"
            b"</body></html>"
        )

        result = _extract_html(source, page)

        self.assertIn("Civil Defence information", result[0]["text"])
        self.assertNotIn("Navigation text", result[0]["text"])
        self.assertNotIn("secret", result[0]["text"])
        self.assertEqual(result[0]["title"], "Official page")

    def test_ingestion_rejects_non_approved_source_host(self):
        source = GovernmentSource(
            "fake-source",
            "Untrusted source",
            "https://example.com/guide",
            "html",
            "en",
        )

        with self.assertRaises(SourceIngestionError):
            _validate_source(source)
