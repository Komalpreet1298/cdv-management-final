"""
Views for the enrolment app.

Two groups live here:
1. Public site  — landing page, About page, and the citizen enrolment form.
2. Review queue — warden/sdm pages to approve or reject those applications.

Review views stay thin: they check permission with the shared role_required
decorator and delegate the actual work to accounts/services.py.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.contrib.staticfiles import finders
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from django.utils.translation import gettext as _

from accounts.models import VolunteerProfile
from accounts.decorators import role_required
from accounts.services import approve_application, reject_application
from events.models import Event, MediaItem

from .forms import EnrolmentApplicationForm
from .models import EnrolmentApplication, LeadershipContact


# --- Public site -------------------------------------------------------------

BRAND_LOGO_FILES = (
    ("National Emblem of India", "img/branding/national-emblem"),
    ("Fire Services", "img/branding/fire-services"),
    ("Civil Defence", "img/branding/civil-defence"),
    ("Home Guards", "img/branding/home-guards"),
)


def available_brand_logos():
    """Return only logo files that the user has added to the branding folder.

    Supporting SVG and PNG keeps the setup simple: add a file with one of the
    documented names and the public pages will show it without template edits.
    """
    logos = []
    for label, base_path in BRAND_LOGO_FILES:
        for extension in ("svg", "png"):
            path = f"{base_path}.{extension}"
            if finders.find(path):
                logos.append({"label": label, "path": path})
                break
    return logos


def home(request):
    """
    Landing page. The banner shows the most recent event photos uploaded by
    wardens (Phase 4). Until any photo exists, tasteful local placeholders
    are shown so the page never looks broken.
    """
    today = timezone.localdate()
    recent_media = MediaItem.objects.select_related("event").order_by("-uploaded_at")[:12]

    context = {
        "recent_media": recent_media,
        "active_volunteer_count": VolunteerProfile.objects.filter(
            status=VolunteerProfile.Status.ACTIVE,
        ).count(),
        "upcoming_event_count": Event.objects.filter(
            status=Event.Status.SCHEDULED,
            event_date__gte=today,
        ).count(),
        "activity_photo_count": MediaItem.objects.count(),
        "brand_logos": available_brand_logos(),
        # Fallback slides used only while no real photos exist.
        "banner_slides": [
            {"image": "img/banner/slide1.svg", "caption": "Rescue drill training"},
            {"image": "img/banner/slide2.svg", "caption": "Flood relief camp"},
            {"image": "img/banner/slide3.svg", "caption": "First-aid awareness drive"},
            {"image": "img/banner/slide4.svg", "caption": "Traffic volunteer duty"},
            {"image": "img/banner/slide5.svg", "caption": "Tree plantation event"},
        ],
    }
    return render(request, "enrolment/landing.html", context)


def about(request):
    """Explain Civil Defence and link to current official source material."""
    return render(
        request,
        "enrolment/about.html",
        {"brand_logos": available_brand_logos()},
    )


def leadership(request):
    """Show only the leadership records administrators have marked active."""
    contacts = LeadershipContact.objects.filter(is_active=True)
    return render(
        request,
        "enrolment/leadership.html",
        {"contacts": contacts},
    )


@require_http_methods(["GET", "POST"])  # reject other verbs explicitly
def enrol(request):
    """
    Show the enrolment form (GET) and save a valid submission (POST).

    On success we do NOT redirect silently: the citizen lands on a clear
    confirmation page telling them what happens next (review by Warden Head).
    """
    if request.method == "POST":
        form = EnrolmentApplicationForm(request.POST)
        if form.is_valid():
            application = form.save(commit=False)
            # status defaults to PENDING in the model; applied_at is set
            # automatically by auto_now_add. Nothing else to do here.
            application.save()
            messages.success(
                request,
                _("Your application has been received. A Warden Head will review it soon."),
            )
            return render(request, "enrolment/enrol_success.html", {"application": application})
    else:
        form = EnrolmentApplicationForm()

    return render(request, "enrolment/enrol_form.html", {"form": form})


# --- Warden/SDM review queue ---------------------------------------------------

@role_required("warden", "sdm_dc")
def review_queue(request):
    """
    List applications. Defaults to PENDING (the actionable queue); tabs let
    reviewers look at approved/rejected history.
    """
    status_filter = request.GET.get("status", EnrolmentApplication.Status.PENDING)
    valid = [EnrolmentApplication.Status.PENDING,
             EnrolmentApplication.Status.APPROVED,
             EnrolmentApplication.Status.REJECTED]
    if status_filter not in valid:
        status_filter = EnrolmentApplication.Status.PENDING

    applications = EnrolmentApplication.objects.filter(status=status_filter).select_related(
        "reviewed_by"
    )
    counts = {
        s: EnrolmentApplication.objects.filter(status=s).count() for s in valid
    }
    return render(
        request,
        "enrolment/review_queue.html",
        {
            "applications": applications,
            "status_filter": status_filter,
            "counts": counts,
        },
    )


@role_required("warden", "sdm_dc")
@require_POST  # state changes must never happen on a plain GET link
def review_approve(request, application_id):
    profile = approve_application(request, application_id)
    if profile is None:
        messages.warning(request, _("That application was already handled by another reviewer."))
    else:
        messages.success(
            request,
            _("Approved — volunteer account created with ID %(id)s. The volunteer can now log in with the password set during enrolment.")
            % {"id": profile.volunteer_id_code},
        )
    return redirect("enrolment:review_queue")


@role_required("warden", "sdm_dc")
@require_POST
def review_reject(request, application_id):
    if reject_application(request, application_id):
        messages.success(request, _("Application rejected."))
    else:
        messages.warning(request, _("That application was already handled by another reviewer."))
    return redirect("enrolment:review_queue")
