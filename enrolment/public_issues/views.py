"""Public report submission and restricted staff review views."""

import hashlib
import mimetypes
import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.cache import caches
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.decorators import role_required
from enrolment.models import CivicIssueReport
from .forms import CivicIssueAnalysisForm, CivicIssueConfirmationForm
from .service import CivicIssueAnalysisUnavailable, analyze_civic_image, department_for_category

DRAFT_SESSION_KEY = "civic_issue_draft"
MAX_ANALYSES_PER_HOUR = 5


def _private_storage():
    return CivicIssueReport._meta.get_field("image").storage


def _remove_session_draft(request):
    """Delete the prior staged photograph when the citizen restarts the form."""
    draft = request.session.pop(DRAFT_SESSION_KEY, None)
    if draft and draft.get("image_name"):
        storage = _private_storage()
        if storage.exists(draft["image_name"]):
            storage.delete(draft["image_name"])


def _cleanup_expired_staging_files():
    """Remove abandoned uploads so private temporary photos do not accumulate."""
    storage = _private_storage()
    cutoff = timezone.now() - timedelta(hours=24)
    pending = ["civic_issue_staging"]
    while pending:
        directory = pending.pop()
        try:
            directories, files = storage.listdir(directory)
        except (FileNotFoundError, OSError):
            continue
        pending.extend(f"{directory}/{name}" for name in directories)
        for name in files:
            path = f"{directory}/{name}"
            try:
                if storage.get_modified_time(path) < cutoff:
                    storage.delete(path)
            except (FileNotFoundError, OSError):
                continue


def _within_analysis_limit(request):
    """Protect a public paid AI endpoint from accidental or deliberate abuse."""
    if not settings.DEBUG and not settings.PUBLIC_ASSISTANT_REDIS_CONFIGURED:
        return False, "Public image analysis requires the shared Redis rate-limit cache in production."
    ip = request.META.get("REMOTE_ADDR", "unknown")
    key = "civic-issue-analysis:" + hashlib.sha256(ip.encode("utf-8")).hexdigest()
    cache = caches["public_assistant"]
    try:
        cache.add(key, 0, timeout=3600)
        count = cache.incr(key)
    except Exception:
        return False, "Image analysis is temporarily unavailable. Please try again later."
    return count <= MAX_ANALYSES_PER_HOUR, "Please wait before submitting another image for analysis."


def _fallback_assessment():
    """Give the citizen a manual path when the provider is missing or unavailable."""
    return {
        "decision": CivicIssueReport.AIDecision.UNCERTAIN,
        "is_civic_issue": None,
        "issue_category": None,
        "issue_title": None,
        "issue_description": None,
        "suggested_department": None,
        "relevance_confidence": None,
        "verification_confidence": None,
        "classification_confidence": None,
        "visual_observations": [],
        "recommended_priority": None,
        "reasoning_summary": "",
        "requires_human_review": True,
        "uncertainty_reason": "Automated image analysis was unavailable. Please classify the issue manually.",
    }


@require_http_methods(["GET", "POST"])
def report_issue(request):
    """Collect an image, show AI/manual assessment, then save only after confirmation."""
    _cleanup_expired_staging_files()
    if request.method == "GET":
        _remove_session_draft(request)
        return render(request, "enrolment/public_issues/report.html", {
            "analysis_form": CivicIssueAnalysisForm(),
            "confirmation_form": None,
        })

    if request.POST.get("action") == "analyze":
        allowed, limit_message = _within_analysis_limit(request)
        if not allowed:
            return render(request, "enrolment/public_issues/report.html", {
                "analysis_form": CivicIssueAnalysisForm(request.POST, request.FILES),
                "analysis_error": limit_message,
                "confirmation_form": None,
            }, status=503 if "unavailable" in limit_message or "requires" in limit_message else 429)

        form = CivicIssueAnalysisForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, "enrolment/public_issues/report.html", {
                "analysis_form": form,
                "confirmation_form": None,
            })

        _remove_session_draft(request)
        upload = form.cleaned_data["image"]
        extension = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[upload.image.format]
        storage = _private_storage()
        staged_name = storage.save(f"civic_issue_staging/{uuid.uuid4().hex}.{extension}", upload)
        try:
            assessment = analyze_civic_image(
                upload, form.cleaned_data["location"], form.cleaned_data["description"]
            )
            ai_available = True
            analysis_error = ""
        except CivicIssueAnalysisUnavailable as error:
            assessment = _fallback_assessment()
            ai_available = False
            analysis_error = str(error)

        draft = {
            "image_name": staged_name,
            "location": form.cleaned_data["location"],
            "citizen_description": form.cleaned_data["description"],
            "assessment": assessment,
            "ai_available": ai_available,
        }
        request.session[DRAFT_SESSION_KEY] = draft
        confirmation = CivicIssueConfirmationForm(initial={
            "category": assessment["issue_category"] or "",
            "title": assessment["issue_title"] or "",
            "description": assessment["issue_description"] or (
                form.cleaned_data["description"] if ai_available else ""
            ),
            "location": form.cleaned_data["location"],
        })
        return render(request, "enrolment/public_issues/report.html", {
            "analysis_form": CivicIssueAnalysisForm(),
            "confirmation_form": confirmation,
            "assessment": assessment,
            "ai_available": ai_available,
            "analysis_error": analysis_error,
        })

    if request.POST.get("action") == "confirm":
        draft = request.session.get(DRAFT_SESSION_KEY)
        if not draft or not _private_storage().exists(draft.get("image_name", "")):
            messages.error(request, "Your draft expired. Please upload the photograph again.")
            return redirect("enrolment:report_issue")
        form = CivicIssueConfirmationForm(request.POST)
        if not form.is_valid():
            return render(request, "enrolment/public_issues/report.html", {
                "analysis_form": CivicIssueAnalysisForm(),
                "confirmation_form": form,
                "assessment": draft["assessment"],
                "ai_available": draft["ai_available"],
            })

        result = draft["assessment"]
        requires_manual_override = (
            draft["ai_available"]
            and result["decision"] != CivicIssueReport.AIDecision.CIVIC_ISSUE
        )
        if requires_manual_override and not form.cleaned_data["manual_override"]:
            form.add_error(
                "manual_override",
                "Confirm that this is a public/shared civic issue before submitting it for human review.",
            )
            return render(request, "enrolment/public_issues/report.html", {
                "analysis_form": CivicIssueAnalysisForm(),
                "confirmation_form": form,
                "assessment": result,
                "ai_available": draft["ai_available"],
                "manual_override_required": True,
            })

        report = CivicIssueReport(
            image="", location=form.cleaned_data["location"],
            category=form.cleaned_data["category"], title=form.cleaned_data["title"],
            description=form.cleaned_data["description"],
            ai_category=result.get("issue_category"),
            ai_decision=result.get("decision", CivicIssueReport.AIDecision.UNCERTAIN),
            ai_is_civic_issue=result.get("is_civic_issue"),
            ai_relevance_confidence=result.get("relevance_confidence"),
            ai_verification_confidence=result.get("verification_confidence"),
            ai_reasoning_summary=result.get("reasoning_summary", ""),
            ai_title=result.get("issue_title"),
            ai_description=result.get("issue_description"),
            ai_confidence=result.get("classification_confidence"),
            ai_visual_observations=result["visual_observations"],
            ai_priority=result.get("recommended_priority"),
            # Any report that is actually saved always remains a human-review task.
            ai_requires_human_review=True,
            ai_uncertainty_reason=result.get("uncertainty_reason"),
            suggested_department=(
                department_for_category(form.cleaned_data["category"])
                if result.get("decision") == CivicIssueReport.AIDecision.CIVIC_ISSUE
                else None
            ),
            # Staff, not the triage model, decides whether/when a department is assigned.
            assigned_department="",
        )
        storage = _private_storage()
        with storage.open(draft["image_name"], "rb") as staged_file:
            report.image.save(os.path.basename(draft["image_name"]), ContentFile(staged_file.read()), save=False)
        report.save()
        storage.delete(draft["image_name"])
        request.session.pop(DRAFT_SESSION_KEY, None)
        return render(request, "enrolment/public_issues/received.html", {"report": report})

    return redirect("enrolment:report_issue")


@role_required("warden", "sdm_dc")
def staff_report_list(request):
    """List reports for the existing Warden Head and SDM/DC reviewer roles."""
    reports = CivicIssueReport.objects.all()
    status = request.GET.get("status", "")
    if status in CivicIssueReport.Status.values:
        reports = reports.filter(status=status)
    return render(request, "enrolment/public_issues/staff_list.html", {
        "reports": reports,
        "status_filter": status,
        "statuses": CivicIssueReport.Status.choices,
    })


@role_required("warden", "sdm_dc")
@require_http_methods(["GET", "POST"])
def staff_report_detail(request, report_id):
    """Review a report and update its operational status/department."""
    report = get_object_or_404(CivicIssueReport, pk=report_id)
    if request.method == "POST":
        status = request.POST.get("status", "")
        department = request.POST.get("assigned_department", "").strip()
        notes = request.POST.get("staff_notes", "").strip()
        if status not in CivicIssueReport.Status.values or len(department) > 120 or len(notes) > 3000:
            messages.error(request, "Please provide a valid status, department, and review note.")
        else:
            report.status = status
            report.assigned_department = department
            report.staff_notes = notes
            report.reviewed_by = request.user
            report.save(update_fields=["status", "assigned_department", "staff_notes", "reviewed_by", "updated_at"])
            messages.success(request, "Report review saved.")
            return redirect("enrolment:staff_report_detail", report_id=report.pk)
    return render(request, "enrolment/public_issues/staff_detail.html", {
        "report": report,
        "statuses": CivicIssueReport.Status.choices,
    })


@role_required("warden", "sdm_dc")
def staff_report_image(request, report_id):
    """Serve a submitted photo only to a logged-in reviewer."""
    report = get_object_or_404(CivicIssueReport, pk=report_id)
    try:
        stream = report.image.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404("Report photograph is unavailable.")
    content_type = mimetypes.guess_type(report.image.name)[0] or "application/octet-stream"
    response = FileResponse(stream, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
