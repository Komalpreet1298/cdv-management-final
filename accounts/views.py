"""
Auth views for CDVMS.

We deliberately use Django's BUILT-IN login/logout/password-reset views —
they are battle-tested (CSRF, session fixation, timing attacks are handled)
and we only customise the templates. The one view we write ourselves is the
role router that sends each role to its own portal home.
"""

from pathlib import Path

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, ExpressionWrapper, F, FloatField, Q, Value, When
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .decorators import role_required
from .forms import (
    VolunteerAvailabilityForm,
    VolunteerContactForm,
    VolunteerCreateForm,
    VolunteerFilterForm,
    VolunteerProfileForm,
    VolunteerSelfProfileForm,
    VolunteerSkillsForm,
    VolunteerTrainingForm,
)
from .models import (
    AuditLog,
    User,
    VolunteerAvailability,
    VolunteerProfile,
    VolunteerProfileChangeRequest,
    VolunteerSkill,
    VolunteerTraining,
)
from .services import log_audit_action
from .volunteer_services import (
    attendance_summary,
    create_volunteer,
    log_skill_changes,
    profile_name,
)

from attendance.models import Attendance


def role_router(request):
    """
    After login, send each role to its own starting page.

    This is the single place that maps role → portal home. When a new portal
    is built, add its route here — templates never hardcode these decisions.
    """
    if request.user.role in ("warden", "sdm_dc"):
        return redirect("events:event_list")
    if request.user.role == "volunteer":
        return redirect("events:dashboard")
    # Officials are read-only and do not yet have a dedicated portal.
    return redirect("enrolment:home")


# Standard Django class-based views with our themed templates.
login_view = auth_views.LoginView.as_view(template_name="registration/login.html")
logout_view = auth_views.LogoutView.as_view()

# Password-reset views power the "set password" links printed on approval.
# success_url must be namespaced explicitly: the built-in default assumes the
# view lives at the project root, ours lives in the `accounts` namespace.
password_reset_confirm = auth_views.PasswordResetConfirmView.as_view(
    template_name="registration/password_reset_confirm.html",
    success_url=reverse_lazy("accounts:password_reset_complete"),
)
password_reset_complete = auth_views.PasswordResetCompleteView.as_view(
    template_name="registration/password_reset_complete.html"
)


@role_required("warden", "sdm_dc")
def volunteer_list(request):
    """Search, filter, and paginate volunteer profiles for authorized staff."""
    form = VolunteerFilterForm(request.GET or None)
    profiles = (
        VolunteerProfile.objects.filter(user__role="volunteer")
        .select_related("user")
        .prefetch_related("skills")
        .annotate(
            assigned_count=Count("user__attendance_records", distinct=True),
            attended_count=Count(
                "user__attendance_records",
                filter=Q(user__attendance_records__status__in=[
                    Attendance.Status.PRESENT,
                    Attendance.Status.LATE,
                ]),
                distinct=True,
            ),
        )
        .annotate(
            attendance_percent=Case(
                When(assigned_count=0, then=Value(0.0)),
                default=ExpressionWrapper(
                    100.0 * F("attended_count") / F("assigned_count"),
                    output_field=FloatField(),
                ),
                output_field=FloatField(),
            )
        )
    )

    if form.is_valid():
        filters = form.cleaned_data
        search = filters["q"].strip()
        if search:
            profiles = profiles.filter(
                Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(user__username__icontains=search)
                | Q(user__email__icontains=search)
                | Q(user__phone__icontains=search)
            )
        if filters["status"]:
            profiles = profiles.filter(status=filters["status"])
        if filters["skill"]:
            profiles = profiles.filter(skills=filters["skill"])
        if filters["training"]:
            profiles = profiles.filter(training_records__name=filters["training"])
        if filters["availability_date"]:
            availability_filter = Q(
                availability_records__date=filters["availability_date"],
                availability_records__is_available=True,
            )
            if filters["availability_start"] and filters["availability_end"]:
                availability_filter &= Q(
                    availability_records__start_time__lte=filters["availability_start"],
                    availability_records__end_time__gte=filters["availability_end"],
                )
            profiles = profiles.filter(availability_filter)

    profiles = profiles.order_by("user__first_name", "user__last_name", "user__username").distinct()
    page_obj = Paginator(profiles, 25).get_page(request.GET.get("page"))
    filter_params = request.GET.copy()
    filter_params.pop("page", None)
    return render(
        request,
        "accounts/volunteer_list.html",
        {
            "filter_form": form,
            "page_obj": page_obj,
            "filter_query": filter_params.urlencode(),
        },
    )


@role_required("warden", "sdm_dc")
def volunteer_create(request):
    """Create an account and profile for a volunteer entered by authorized staff."""
    contact_form = VolunteerCreateForm(request.POST or None)
    profile_form = VolunteerProfileForm(request.POST or None)
    if request.method == "POST" and contact_form.is_valid() and profile_form.is_valid():
        contact_data = {
            field: contact_form.cleaned_data[field]
            for field in ("username", "first_name", "last_name", "email", "phone")
        }
        with transaction.atomic():
            profile = create_volunteer(
                request.user,
                contact_data,
                {
                    "address": profile_form.cleaned_data["address"],
                    "blood_group": profile_form.cleaned_data["blood_group"],
                    "status": profile_form.cleaned_data["status"],
                },
                contact_form.cleaned_data["password"],
            )
        messages.success(
            request,
            _("Volunteer %(name)s created.") % {"name": profile_name(profile)},
        )
        return redirect("accounts:volunteer_detail", profile_id=profile.pk)

    return render(
        request,
        "accounts/volunteer_form.html",
        {"contact_form": contact_form, "profile_form": profile_form, "is_new": True},
    )


def _volunteer_detail_context(profile):
    """Build deployment history and totals from the existing attendance rows."""
    rows = Attendance.objects.filter(volunteer=profile.user).select_related("event").order_by(
        "-event__event_date", "-marked_at"
    )
    return {
        "profile": profile,
        "attendance_summary": attendance_summary(profile.user),
        "deployments": rows,
        "training_records": profile.training_records.all(),
        "availability_records": profile.availability_records.all(),
    }


@role_required("warden", "sdm_dc")
def volunteer_detail(request, profile_id):
    """Display one volunteer's profile and real deployment/attendance history."""
    profile = get_object_or_404(
        VolunteerProfile.objects.select_related("user").prefetch_related("skills"),
        pk=profile_id,
        user__role="volunteer",
    )
    return render(request, "accounts/volunteer_detail.html", _volunteer_detail_context(profile))


@role_required("warden", "sdm_dc")
def volunteer_edit(request, profile_id):
    """Update account/profile fields, status, and skills with audit entries."""
    profile = get_object_or_404(
        VolunteerProfile.objects.select_related("user").prefetch_related("skills"),
        pk=profile_id,
        user__role="volunteer",
    )
    old_status = profile.status
    contact_form = VolunteerContactForm(request.POST or None, instance=profile.user)
    profile_form = VolunteerProfileForm(request.POST or None, instance=profile)

    if request.method == "POST" and contact_form.is_valid() and profile_form.is_valid():
        old_skill_ids = set(profile.skills.values_list("id", flat=True))
        changed = contact_form.has_changed() or profile_form.has_changed()
        with transaction.atomic():
            contact_form.save()
            profile = profile_form.save()
            if changed:
                status_detail = (
                    f" Status changed from {old_status} to {profile.status}."
                    if old_status != profile.status
                    else ""
                )
                log_audit_action(
                    request.user,
                    AuditLog.Action.UPDATED,
                    "Volunteer Management",
                    profile_name(profile),
                    "VolunteerProfile",
                    profile.pk,
                    f"Updated volunteer profile.{status_detail}",
                )
            log_skill_changes(request.user, profile, old_skill_ids)
        messages.success(
            request,
            _("Volunteer %(name)s updated.") % {"name": profile_name(profile)},
        )
        return redirect("accounts:volunteer_detail", profile_id=profile.pk)

    return render(
        request,
        "accounts/volunteer_form.html",
        {
            "contact_form": contact_form,
            "profile_form": profile_form,
            "profile": profile,
            "is_new": False,
        },
    )


@role_required("volunteer", "warden", "sdm_dc")
def volunteer_skills(request, profile_id):
    """Let volunteers manage personal skills and staff manage locked assignments."""
    profile = _manageable_profile(request, profile_id)
    staff_managed = request.user.role in {User.Role.WARDEN, User.Role.SDM_DC}
    form = VolunteerSkillsForm(
        request.POST or None,
        profile=profile,
        staff_managed=staff_managed,
    )
    if request.method == "POST" and form.is_valid():
        previous_skill_ids = set(profile.skills.values_list("pk", flat=True))
        with transaction.atomic():
            skills = list(form.cleaned_data["skills"])
            new_skill_name = form.cleaned_data["new_skill"]
            if new_skill_name:
                skill = VolunteerSkill.objects.create(name=new_skill_name)
                skills.append(skill)
                log_audit_action(
                    request.user,
                    AuditLog.Action.CREATED,
                    "Volunteer Management",
                    skill.name,
                    "VolunteerSkillCatalog",
                    skill.pk,
                    "Added a new skill and assigned it to a volunteer.",
                )
            if staff_managed:
                old_locked_ids = set(
                    profile.warden_assigned_skills.values_list("pk", flat=True)
                )
                volunteer_skill_ids = previous_skill_ids - old_locked_ids
                new_locked_ids = {skill.pk for skill in skills}
                profile.warden_assigned_skills.set(skills)
                profile.skills.set(
                    VolunteerSkill.objects.filter(
                        pk__in=volunteer_skill_ids | new_locked_ids
                    )
                )
            else:
                profile.skills.set(
                    [*skills, *profile.warden_assigned_skills.all()]
                )
            log_skill_changes(request.user, profile, previous_skill_ids)
        messages.success(
            request,
            _("Skills updated for %(name)s.") % {"name": profile_name(profile)},
        )
        if staff_managed:
            return redirect("accounts:volunteer_detail", profile_id=profile.pk)
        return redirect("events:dashboard")

    return render(
        request,
        "accounts/volunteer_skills.html",
        {
            "profile": profile,
            "form": form,
            "is_staff_managed": staff_managed,
            "locked_skills": profile.warden_assigned_skills.all(),
        },
    )


@role_required("volunteer")
def my_volunteer_profile(request):
    """Let a volunteer request a monthly profile update for staff approval."""
    profile = getattr(request.user, "volunteer_profile", None)
    if profile is None:
        return render(request, "accounts/my_volunteer_profile.html", {"profile": None})

    contact_form = VolunteerContactForm(request.POST or None, instance=request.user)
    profile_form = VolunteerSelfProfileForm(request.POST or None, instance=profile)
    request_month = timezone.localdate().replace(day=1)
    pending_request = profile.profile_change_requests.filter(
        status=VolunteerProfileChangeRequest.Status.PENDING
    ).first()
    monthly_request = profile.profile_change_requests.filter(
        request_month=request_month
    ).first()

    if request.method == "POST":
        if pending_request or monthly_request:
            messages.error(
                request,
                _("You may submit one profile change request per calendar month. "
                  "A pending request must be reviewed first."),
            )
            return redirect("accounts:my_volunteer_profile")

        if contact_form.is_valid() and profile_form.is_valid():
            if not contact_form.has_changed() and not profile_form.has_changed():
                messages.info(request, _("No profile changes were entered."))
                return redirect("accounts:my_volunteer_profile")

            try:
                with transaction.atomic():
                    locked_profile = VolunteerProfile.objects.select_for_update().get(
                        pk=profile.pk
                    )
                    if (
                        locked_profile.profile_change_requests.filter(
                            status=VolunteerProfileChangeRequest.Status.PENDING
                        ).exists()
                        or locked_profile.profile_change_requests.filter(
                            request_month=request_month
                        ).exists()
                    ):
                        raise IntegrityError("A monthly profile request already exists.")

                    change_request = VolunteerProfileChangeRequest.objects.create(
                        volunteer=locked_profile,
                        request_month=request_month,
                        first_name=contact_form.cleaned_data["first_name"],
                        last_name=contact_form.cleaned_data["last_name"],
                        email=contact_form.cleaned_data["email"],
                        phone=contact_form.cleaned_data["phone"],
                        address=profile_form.cleaned_data["address"],
                        blood_group=profile_form.cleaned_data["blood_group"],
                    )
                    log_audit_action(
                        request.user,
                        AuditLog.Action.CREATED,
                        "Volunteer Management",
                        profile_name(profile),
                        "VolunteerProfileChangeRequest",
                        change_request.pk,
                        "Submitted a monthly volunteer profile change request for warden review.",
                    )
            except IntegrityError:
                messages.error(
                    request,
                    _("A profile change request has already been submitted for this month."),
                )
                return redirect("accounts:my_volunteer_profile")

            messages.success(
                request,
                _("Your profile change request was sent to your Warden for approval."),
            )
            return redirect("accounts:my_volunteer_profile")

    return render(
        request,
        "accounts/my_volunteer_profile.html",
        {
            **_volunteer_detail_context(profile),
            "contact_form": contact_form,
            "profile_form": profile_form,
            "pending_change_request": pending_request,
            "monthly_change_request": monthly_request,
        },
    )


@role_required("warden", "sdm_dc")
@require_POST
def review_profile_change_request(request, request_id, decision):
    """Approve or reject one pending volunteer profile change request."""
    if decision not in {"approve", "reject"}:
        messages.error(request, _("That review action is not valid."))
        return redirect("events:event_list")

    with transaction.atomic():
        change_request = get_object_or_404(
            VolunteerProfileChangeRequest.objects.select_for_update().select_related(
                "volunteer__user"
            ),
            pk=request_id,
        )
        if change_request.status != VolunteerProfileChangeRequest.Status.PENDING:
            messages.warning(request, _("This profile change request has already been reviewed."))
            return redirect("events:event_list")

        profile = change_request.volunteer
        if decision == "approve":
            user = profile.user
            user.first_name = change_request.first_name
            user.last_name = change_request.last_name
            user.email = change_request.email
            user.phone = change_request.phone
            user.save(update_fields=["first_name", "last_name", "email", "phone"])

            profile.address = change_request.address
            profile.blood_group = change_request.blood_group
            profile.save(update_fields=["address", "blood_group"])
            change_request.status = VolunteerProfileChangeRequest.Status.APPROVED
            audit_action = AuditLog.Action.APPROVED
            audit_detail = "Approved volunteer profile change request."
        else:
            change_request.status = VolunteerProfileChangeRequest.Status.REJECTED
            change_request.review_note = (request.POST.get("review_note") or "").strip()[:255]
            audit_action = AuditLog.Action.REJECTED
            audit_detail = "Rejected volunteer profile change request."

        change_request.reviewed_by = request.user
        change_request.reviewed_at = timezone.now()
        change_request.save(
            update_fields=["status", "review_note", "reviewed_by", "reviewed_at"]
        )
        log_audit_action(
            request.user,
            audit_action,
            "Volunteer Management",
            profile_name(profile),
            "VolunteerProfileChangeRequest",
            change_request.pk,
            audit_detail,
        )

    if decision == "approve":
        messages.success(
            request,
            _("Profile changes approved for %(name)s.") % {"name": profile_name(profile)},
        )
    else:
        messages.success(
            request,
            _("Profile change request rejected for %(name)s.") % {"name": profile_name(profile)},
        )
    return redirect("events:event_list")


def _manageable_profile(request, profile_id):
    """Allow staff across the current project scope and volunteers only their own profile."""
    profile = get_object_or_404(
        VolunteerProfile.objects.select_related("user"),
        pk=profile_id,
        user__role="volunteer",
    )
    if request.user.role == "volunteer" and profile.user_id != request.user.id:
        raise Http404
    if request.user.role not in {"volunteer", "warden", "sdm_dc"}:
        raise PermissionDenied
    return profile


@role_required("warden", "sdm_dc", "volunteer")
def availability_manage(request, profile_id):
    """Add availability periods for self or a profile within staff scope."""
    profile = _manageable_profile(request, profile_id)
    form = VolunteerAvailabilityForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        record = form.save(commit=False)
        record.volunteer = profile
        with transaction.atomic():
            record.save()
            log_audit_action(
                request.user,
                AuditLog.Action.CREATED,
                "Volunteer Management",
                profile_name(profile),
                "VolunteerAvailability",
                record.pk,
                f"Added {'available' if record.is_available else 'unavailable'} time on {record.date}.",
            )
        messages.success(request, _("Availability period added."))
        return redirect("accounts:availability_manage", profile_id=profile.pk)
    return render(
        request,
        "accounts/availability_manage.html",
        {"profile": profile, "form": form, "records": profile.availability_records.all()},
    )


@role_required("warden", "sdm_dc", "volunteer")
def availability_edit(request, availability_id):
    """Edit an availability record after enforcing its profile ownership."""
    record = get_object_or_404(
        VolunteerAvailability.objects.select_related("volunteer__user"), pk=availability_id
    )
    profile = _manageable_profile(request, record.volunteer_id)
    form = VolunteerAvailabilityForm(request.POST or None, instance=record)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            record = form.save()
            log_audit_action(
                request.user,
                AuditLog.Action.UPDATED,
                "Volunteer Management",
                profile_name(profile),
                "VolunteerAvailability",
                record.pk,
                f"Updated availability for {record.date}.",
            )
        messages.success(request, _("Availability period updated."))
        return redirect("accounts:availability_manage", profile_id=profile.pk)
    return render(
        request,
        "accounts/availability_manage.html",
        {
            "profile": profile,
            "form": form,
            "records": profile.availability_records.all(),
            "editing_record": record,
        },
    )


@role_required("warden", "sdm_dc", "volunteer")
@require_POST
def availability_delete(request, availability_id):
    """Remove an availability record owned by the volunteer or managed by staff."""
    record = get_object_or_404(
        VolunteerAvailability.objects.select_related("volunteer__user"), pk=availability_id
    )
    profile = _manageable_profile(request, record.volunteer_id)
    record_id = record.pk
    record_date = record.date
    with transaction.atomic():
        record.delete()
        log_audit_action(
            request.user,
            AuditLog.Action.DELETED,
            "Volunteer Management",
            profile_name(profile),
            "VolunteerAvailability",
            record_id,
            f"Removed availability for {record_date}.",
        )
    messages.success(request, _("Availability period removed."))
    return redirect("accounts:availability_manage", profile_id=profile.pk)


@role_required("warden")
def training_create(request, profile_id):
    """Add a training record to a volunteer; certificate files remain private."""
    profile = get_object_or_404(VolunteerProfile.objects.select_related("user"), pk=profile_id)
    form = VolunteerTrainingForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        training = form.save(commit=False)
        training.volunteer = profile
        with transaction.atomic():
            training.save()
            log_audit_action(
                request.user,
                AuditLog.Action.CREATED,
                "Volunteer Management",
                training.name,
                "VolunteerTraining",
                training.pk,
                f"Added training record for {profile_name(profile)}.",
            )
        messages.success(request, _("Training record added."))
        return redirect("accounts:volunteer_detail", profile_id=profile.pk)
    return render(
        request,
        "accounts/training_form.html",
        {"profile": profile, "form": form, "is_new": True},
    )


@role_required("warden")
def training_edit(request, training_id):
    """Update a volunteer training record and audit the change."""
    training = get_object_or_404(
        VolunteerTraining.objects.select_related("volunteer__user"), pk=training_id
    )
    form = VolunteerTrainingForm(request.POST or None, request.FILES or None, instance=training)
    if request.method == "POST" and form.is_valid():
        old_document = training.certificate.name if training.certificate else ""
        with transaction.atomic():
            training = form.save()
            if old_document and training.certificate.name != old_document:
                training.certificate.storage.delete(old_document)
            log_audit_action(
                request.user,
                AuditLog.Action.UPDATED,
                "Volunteer Management",
                training.name,
                "VolunteerTraining",
                training.pk,
                f"Updated training record for {profile_name(training.volunteer)}.",
            )
        messages.success(request, _("Training record updated."))
        return redirect("accounts:volunteer_detail", profile_id=training.volunteer_id)
    return render(
        request,
        "accounts/training_form.html",
        {"profile": training.volunteer, "form": form, "is_new": False},
    )


@role_required("warden")
@require_POST
def training_delete(request, training_id):
    """Delete a training record and its private certificate, with an audit entry."""
    training = get_object_or_404(
        VolunteerTraining.objects.select_related("volunteer__user"), pk=training_id
    )
    profile = training.volunteer
    with transaction.atomic():
        log_audit_action(
            request.user,
            AuditLog.Action.DELETED,
            "Volunteer Management",
            training.name,
            "VolunteerTraining",
            training.pk,
            f"Removed training record for {profile_name(profile)}.",
        )
        if training.certificate:
            training.certificate.delete(save=False)
        training.delete()
    messages.success(request, _("Training record removed."))
    return redirect("accounts:volunteer_detail", profile_id=profile.pk)


@role_required("warden", "sdm_dc", "volunteer")
def training_document(request, training_id):
    """Serve a certificate only to its owner or authorized volunteer staff."""
    training = get_object_or_404(
        VolunteerTraining.objects.select_related("volunteer__user"), pk=training_id
    )
    if request.user.role == "volunteer" and training.volunteer.user_id != request.user.id:
        raise Http404
    if not training.certificate:
        raise Http404
    filename = Path(training.certificate.name).name
    response = FileResponse(
        training.certificate.open("rb"),
        as_attachment=True,
        filename=filename,
        content_type="application/pdf",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
