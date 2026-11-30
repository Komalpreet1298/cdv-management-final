"""Contract tests for the two-stage civic gate and the public/staff workflows."""

import io
import json
from unittest.mock import patch

from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from enrolment.models import CivicIssueReport
from .service import CivicIssueAnalysisUnavailable, analyze_civic_image

TEST_CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "issue-tests-default"},
    "public_assistant": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "issue-tests-public"},
}


def image_upload(fmt="PNG", extra=b""):
    """Create a valid image file; mocked Gemini results keep tests offline/deterministic."""
    buffer = io.BytesIO()
    Image.new("RGB", (12, 12), color=(70, 110, 150)).save(buffer, format=fmt)
    suffix = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}[fmt]
    mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}[fmt]
    return SimpleUploadedFile(f"issue.{suffix}", buffer.getvalue() + extra, content_type=mime)


def model_content(result):
    return {"parts": [{"text": json.dumps(result)}]}


def relevance_result(is_civic=True, confidence=0.96, decision=None, observations=None, **extra):
    if decision is None:
        decision = "civic_issue_detected" if is_civic else "not_civic_issue"
    result = {
        "is_civic_issue": is_civic,
        "relevance_confidence": confidence,
        "visual_observations": observations or ["A scene is visible."],
        "reasoning_summary": "The image context was considered.",
        "decision": decision,
        "uncertainty_reason": None,
    }
    result.update(extra)
    return model_content(result)


def verification_result(category="garbage", verification=0.94, classification=0.93,
                        issue_detected=True, observations=None, department=None):
    return model_content({
        "issue_detected": issue_detected,
        "verification_confidence": verification,
        "issue_category": category,
        "issue_title": "Visible civic issue" if issue_detected else None,
        "issue_description": "Visible evidence supports a possible public issue." if issue_detected else None,
        "classification_confidence": classification,
        "visual_observations": observations or ["Visible evidence supports assessment."],
        "recommended_priority": "normal" if issue_detected else None,
        "requires_human_review": True,
        "reasoning_summary": "The visible evidence was checked against public-space context.",
        "uncertainty_reason": None,
        "suggested_department": department,
    })


@override_settings(DEBUG=True, CACHES=TEST_CACHES, PUBLIC_ASSISTANT_REDIS_CONFIGURED=False)
class CivicIssuePipelineTests(TestCase):
    def setUp(self):
        caches["public_assistant"].clear()
        self.report_url = reverse("enrolment:report_issue")
        self.created_reports = []

    def tearDown(self):
        for report in self.created_reports:
            report.image.delete(save=False)
        super().tearDown()

    def run_mock_pipeline(self, first, second=None):
        responses = [first] + ([second] if second is not None else [])
        with patch("enrolment.public_issues.service._generate_gemini_content", side_effect=responses) as generate:
            result = analyze_civic_image(image_upload(), "Sector 10, Chandigarh", "Please inspect")
        return result, generate

    def test_requested_scene_matrix_has_gate_before_classification(self):
        """Deterministically test gate outcomes; real visual accuracy needs live sample photos."""
        not_civic_cases = (
            ("cluttered private living room", ["Indoor residential room", "Shelves and personal belongings"]),
            ("household garbage inside a kitchen", ["Private kitchen; household items visible"]),
            ("ordinary shelves and decorations", ["Indoor shelves with decorative objects"]),
            ("normal building", ["Ordinary building with no visible damage"]),
        )
        for scenario, observations in not_civic_cases:
            with self.subTest(scenario=scenario):
                extra = ({"issue_category": "garbage", "suggested_department": "Model hallucination"}
                         if scenario == "cluttered private living room" else {})
                result, generate = self.run_mock_pipeline(
                    relevance_result(False, 0.98, observations=observations, **extra)
                )
                self.assertEqual(result["decision"], CivicIssueReport.AIDecision.NOT_CIVIC)
                self.assertIsNone(result["issue_category"])
                self.assertIsNone(result["suggested_department"])
                generate.assert_called_once()  # Stage B is never called for irrelevant scenes.

        civic_cases = (
            ("garbage dumped on public road", "garbage", "Municipal Corporation — Sanitation"),
            ("pothole on public road", "pothole", "Municipal Corporation — Roads"),
            ("broken streetlight on public road", "streetlight", "Municipal Corporation — Street Lighting"),
            ("fallen tree blocking road", "tree_obstruction", "Municipal Corporation — Horticulture"),
        )
        for scenario, category, department in civic_cases:
            with self.subTest(scenario=scenario):
                result, generate = self.run_mock_pipeline(
                    relevance_result(True), verification_result(category=category)
                )
                self.assertEqual(result["decision"], CivicIssueReport.AIDecision.CIVIC_ISSUE)
                self.assertEqual(result["issue_category"], category)
                self.assertEqual(result["suggested_department"], department)
                self.assertTrue(result["requires_human_review"])
                self.assertEqual(generate.call_count, 2)
                generation = generate.call_args.args[0]["generationConfig"]
                self.assertIn("responseJsonSchema", generation)
                self.assertEqual(
                    generation["responseJsonSchema"]["properties"]["suggested_department"]["type"],
                    "null",
                )

    def test_blurry_and_unclear_electrical_images_do_not_get_classified_or_routed(self):
        blurry, calls = self.run_mock_pipeline(relevance_result(
            False, 0.54, "uncertain", ["The image is blurry and the location context is unclear."]
        ))
        self.assertEqual(blurry["decision"], CivicIssueReport.AIDecision.UNCERTAIN)
        self.assertIsNone(blurry["issue_category"])
        self.assertIsNone(blurry["suggested_department"])
        calls.assert_called_once()

        electrical, calls = self.run_mock_pipeline(
            relevance_result(True),
            verification_result("electrical_hazard", verification=0.61, classification=0.88),
        )
        self.assertEqual(electrical["decision"], CivicIssueReport.AIDecision.UNCERTAIN)
        self.assertIsNone(electrical["issue_category"])
        self.assertIsNone(electrical["suggested_department"])
        self.assertEqual(calls.call_count, 2)

    def test_model_stage_b_can_reject_issue_without_filling_category_or_department(self):
        result, calls = self.run_mock_pipeline(
            relevance_result(True),
            verification_result(category=None, issue_detected=False, verification=0.93),
        )
        self.assertEqual(result["decision"], CivicIssueReport.AIDecision.NOT_CIVIC)
        self.assertIsNone(result["issue_category"])
        self.assertIsNone(result["suggested_department"])
        self.assertEqual(calls.call_count, 2)

    def test_low_classification_confidence_never_suggests_a_department(self):
        result, _ = self.run_mock_pipeline(
            relevance_result(True), verification_result("pothole", classification=0.42)
        )
        self.assertEqual(result["decision"], CivicIssueReport.AIDecision.UNCERTAIN)
        self.assertIsNone(result["issue_category"])
        self.assertIsNone(result["suggested_department"])

    def test_image_unusable_and_configurable_thresholds(self):
        unusable, calls = self.run_mock_pipeline(
            relevance_result(False, 0.99, "image_unusable", ["No usable visual detail."])
        )
        self.assertEqual(unusable["decision"], CivicIssueReport.AIDecision.IMAGE_UNUSABLE)
        self.assertIsNone(unusable["suggested_department"])
        calls.assert_called_once()

        with override_settings(CIVIC_ISSUE_RELEVANCE_THRESHOLD=0.99):
            low_relevance, calls = self.run_mock_pipeline(relevance_result(True, 0.90))
        self.assertEqual(low_relevance["decision"], CivicIssueReport.AIDecision.UNCERTAIN)
        calls.assert_called_once()

    def test_malformed_json_missing_fields_invalid_category_and_provider_timeout_fail_closed(self):
        cases = (
            ([{"parts": [{"text": "not json"}]}], None),
            ([model_content({"is_civic_issue": True})], None),
            ([relevance_result(True), verification_result("made_up_category")], None),
            ([relevance_result(True), verification_result("garbage", department="Model-picked dept")], None),
            ([None], None),  # shared transport returns None for a timeout/provider failure
        )
        for responses, _unused in cases:
            with self.subTest(response=responses), patch(
                "enrolment.public_issues.service._generate_gemini_content", side_effect=responses
            ):
                with self.assertRaises(CivicIssueAnalysisUnavailable):
                    analyze_civic_image(image_upload(), "Sector 1", "")

    @patch("enrolment.public_issues.views.analyze_civic_image")
    def test_public_citizen_can_confirm_report_and_keep_ai_prediction_separate(self, analyze):
        analyze.return_value = {
            "decision": CivicIssueReport.AIDecision.CIVIC_ISSUE, "is_civic_issue": True,
            "issue_category": "pothole", "issue_category_label": "Pothole / road damage",
            "issue_title": "Road surface damage", "issue_description": "A road depression is visible.",
            "suggested_department": "Municipal Corporation — Roads", "relevance_confidence": 0.96,
            "verification_confidence": 0.94, "classification_confidence": 0.9,
            "visual_observations": ["An uneven public road surface is visible."],
            "recommended_priority": "normal", "requires_human_review": True,
            "reasoning_summary": "Public road context is visible.", "uncertainty_reason": "",
        }
        analyzed = self.client.post(self.report_url, {
            "action": "analyze", "location": "Sector 10, Chandigarh", "description": "Road damage",
            "ai_consent": "on", "image": image_upload(),
        })
        self.assertEqual(analyzed.status_code, 200)
        self.assertContains(analyzed, "Review the assessment")
        submitted = self.client.post(self.report_url, {
            "action": "confirm", "category": "garbage", "title": "Citizen correction",
            "description": "Citizen corrected the category.", "location": "Sector 10, Chandigarh",
        })
        self.assertContains(submitted, "Report received")
        report = CivicIssueReport.objects.get()
        self.created_reports.append(report)
        self.assertEqual(report.category, CivicIssueReport.Category.GARBAGE)
        self.assertEqual(report.ai_category, CivicIssueReport.Category.POTHOLE)
        self.assertEqual(report.ai_decision, CivicIssueReport.AIDecision.CIVIC_ISSUE)
        self.assertEqual(report.suggested_department, "Municipal Corporation — Sanitation")
        self.assertEqual(report.assigned_department, "")
        self.assertEqual(report.status, CivicIssueReport.Status.SUBMITTED)

    @patch("enrolment.public_issues.views.analyze_civic_image")
    def test_not_civic_assessment_has_no_prefill_and_requires_explicit_override(self, analyze):
        analyze.return_value = {
            "decision": CivicIssueReport.AIDecision.NOT_CIVIC, "is_civic_issue": False,
            "issue_category": None, "issue_category_label": None, "issue_title": None,
            "issue_description": None, "suggested_department": None, "relevance_confidence": 0.98,
            "verification_confidence": None, "classification_confidence": None,
            "visual_observations": ["Indoor room", "Shelves and household objects"],
            "recommended_priority": None, "requires_human_review": False,
            "reasoning_summary": "An ordinary private indoor scene.", "uncertainty_reason": "",
        }
        assessed = self.client.post(self.report_url, {
            "action": "analyze", "location": "Home", "ai_consent": "on", "image": image_upload(),
        })
        self.assertContains(assessed, "does not appear to show a public civic issue")
        self.assertNotContains(assessed, "Suggested department")
        self.assertEqual(assessed.context["confirmation_form"]["category"].value(), "")
        self.assertEqual(CivicIssueReport.objects.count(), 0)

        payload = {"action": "confirm", "category": "garbage", "title": "Manual public complaint",
                   "description": "I confirm the affected area is shared.", "location": "Public lane"}
        blocked = self.client.post(self.report_url, payload)
        self.assertEqual(blocked.status_code, 200)
        self.assertEqual(CivicIssueReport.objects.count(), 0)

        payload["manual_override"] = "on"
        submitted = self.client.post(self.report_url, payload)
        self.assertContains(submitted, "Report received")
        report = CivicIssueReport.objects.get()
        self.created_reports.append(report)
        self.assertEqual(report.ai_decision, CivicIssueReport.AIDecision.NOT_CIVIC)
        self.assertIsNone(report.ai_category)
        self.assertEqual(report.category, CivicIssueReport.Category.GARBAGE)
        self.assertIsNone(report.suggested_department)

    @patch("enrolment.public_issues.views.analyze_civic_image", side_effect=CivicIssueAnalysisUnavailable("offline"))
    def test_provider_failure_allows_a_manual_report_without_fabricated_ai_fields(self, _analyze):
        assessed = self.client.post(self.report_url, {
            "action": "analyze", "location": "Sector 4", "description": "Broken lamp",
            "ai_consent": "on", "image": image_upload(),
        })
        self.assertContains(assessed, "Nothing was classified")
        submitted = self.client.post(self.report_url, {
            "action": "confirm", "category": "streetlight", "title": "Manual report",
            "description": "Lamp is not illuminated.", "location": "Sector 4",
        })
        self.assertContains(submitted, "Report received")
        report = CivicIssueReport.objects.get()
        self.created_reports.append(report)
        self.assertIsNone(report.ai_category)
        self.assertIsNone(report.ai_confidence)
        self.assertIsNone(report.suggested_department)

    def test_invalid_image_type_oversize_and_missing_consent_are_rejected(self):
        invalid = self.client.post(self.report_url, {
            "action": "analyze", "location": "Sector 1", "ai_consent": "on", "image": image_upload("GIF"),
        })
        self.assertContains(invalid, "JPEG, PNG, or WEBP")
        oversized = self.client.post(self.report_url, {
            "action": "analyze", "location": "Sector 1", "ai_consent": "on",
            "image": image_upload(extra=b"x" * (5 * 1024 * 1024)),
        })
        self.assertContains(oversized, "5 MB or smaller")
        with patch("enrolment.public_issues.views.analyze_civic_image") as analyze:
            no_consent = self.client.post(self.report_url, {
                "action": "analyze", "location": "Sector 1", "image": image_upload(),
            })
        analyze.assert_not_called()
        self.assertEqual(no_consent.status_code, 200)

    def test_homepage_has_public_reporting_tab(self):
        response = self.client.get(reverse("enrolment:home"))
        self.assertContains(response, reverse("enrolment:report_issue"))
        self.assertContains(response, "Report a civic issue")


@override_settings(DEBUG=True, CACHES=TEST_CACHES, PUBLIC_ASSISTANT_REDIS_CONFIGURED=False)
class CivicIssueStaffAccessTests(TestCase):
    def setUp(self):
        self.report = CivicIssueReport.objects.create(
            image=image_upload(), location="Sector 8", category=CivicIssueReport.Category.OTHER,
            title="Manually classified issue", description="Please inspect.",
        )

    def tearDown(self):
        self.report.image.delete(save=False)

    def test_anonymous_and_volunteer_cannot_open_staff_pages_or_photo(self):
        detail = reverse("enrolment:staff_report_detail", args=[self.report.pk])
        photo = reverse("enrolment:staff_report_image", args=[self.report.pk])
        self.assertEqual(self.client.get(detail).status_code, 302)
        self.assertEqual(self.client.get(photo).status_code, 302)
        volunteer = User.objects.create_user(username="issue-vol", password="pw", role=User.Role.VOLUNTEER)
        self.client.force_login(volunteer)
        self.assertEqual(self.client.get(detail).status_code, 403)
        self.assertEqual(self.client.get(photo).status_code, 403)

    def test_warden_can_view_private_photo_and_update_report_status(self):
        warden = User.objects.create_user(username="issue-warden", password="pw", role=User.Role.WARDEN)
        self.client.force_login(warden)
        photo = self.client.get(reverse("enrolment:staff_report_image", args=[self.report.pk]))
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo["Cache-Control"], "private, no-store")
        detail = reverse("enrolment:staff_report_detail", args=[self.report.pk])
        self.assertContains(self.client.get(detail), "AI suggestion")
        response = self.client.post(detail, {
            "status": CivicIssueReport.Status.ASSIGNED,
            "assigned_department": "Municipal Corporation — Roads",
            "staff_notes": "Field review requested.",
        })
        self.assertEqual(response.status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, CivicIssueReport.Status.ASSIGNED)
        self.assertEqual(self.report.reviewed_by, warden)
