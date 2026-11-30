"""Attendance views for warden management."""

from io import BytesIO

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from openpyxl import Workbook

from accounts.decorators import role_required
from accounts.models import AuditLog
from accounts.services import log_audit_action
from events.models import Event
from events.services import ensure_attendance_record

from .models import Attendance

User = get_user_model()


@role_required("sdm_dc")
def sdm_dashboard(request):
    """District-level summary for the SDM/DC super-admin portal."""
    volunteers = User.objects.filter(role=User.Role.VOLUNTEER)
    events = Event.objects.select_related("created_by").order_by("-event_date")

    attendance_summary = Attendance.objects.aggregate(
        total=Count("id"),
        present=Count("id", filter=Q(status=Attendance.Status.PRESENT)),
        absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
        late=Count("id", filter=Q(status=Attendance.Status.LATE)),
    )

    event_rows = []
    for event in events[:8]:
        counts = Attendance.objects.filter(event=event).aggregate(
            total=Count("id"),
            present=Count("id", filter=Q(status=Attendance.Status.PRESENT)),
            absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
            late=Count("id", filter=Q(status=Attendance.Status.LATE)),
        )
        event_rows.append(
            {
                "event": event,
                "total": counts["total"],
                "present": counts["present"],
                "absent": counts["absent"],
                "late": counts["late"],
            }
        )

    return render(
        request,
        "attendance/sdm_dashboard.html",
        {
            "total_volunteers": volunteers.count(),
            "total_events": events.count(),
            "scheduled_events": events.filter(status=Event.Status.SCHEDULED).count(),
            "completed_events": events.filter(status=Event.Status.COMPLETED).count(),
            "cancelled_events": events.filter(status=Event.Status.CANCELLED).count(),
            "attendance_summary": attendance_summary,
            "event_rows": event_rows,
            "title": "District overview",
        },
    )


@role_required("warden", "sdm_dc")
def audit_log(request):
    """Show the complete audit history to authorised staff."""
    audit_entries = AuditLog.objects.select_related("actor").all()
    selected_role = request.GET.get("role", "")
    selected_module = request.GET.get("module", "")
    selected_object_type = request.GET.get("object_type", "")

    if selected_role:
        audit_entries = audit_entries.filter(actor__role=selected_role)
    if selected_module:
        audit_entries = audit_entries.filter(module_name=selected_module)
    if selected_object_type:
        audit_entries = audit_entries.filter(object_type=selected_object_type)

    filter_params = request.GET.copy()
    filter_params.pop("page", None)
    page_obj = Paginator(audit_entries, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "attendance/audit_log.html",
        {
            "page_obj": page_obj,
            "role_choices": User.Role.choices,
            "module_choices": AuditLog.objects.order_by()
            .values_list("module_name", flat=True)
            .distinct(),
            "object_type_choices": AuditLog.objects.exclude(object_type="")
            .order_by()
            .values_list("object_type", flat=True)
            .distinct(),
            "selected_role": selected_role,
            "selected_module": selected_module,
            "selected_object_type": selected_object_type,
            "filter_query": filter_params.urlencode(),
        },
    )


@role_required("warden", "sdm_dc")
def event_attendance(request, event_id):
    """Display the attendance register for one event and let the warden update it."""
    event = get_object_or_404(Event, id=event_id)
    attendance_rows = (
        Attendance.objects.filter(event=event)
        .select_related("volunteer", "marked_by")
        .order_by("volunteer__username")
    )
    available_volunteers = (
        User.objects.filter(role=User.Role.VOLUNTEER)
        .exclude(attendance_records__event=event)
        .order_by("first_name", "username")
        .distinct()
    )
    return render(
        request,
        "attendance/event_attendance.html",
        {
            "event": event,
            "attendance_rows": attendance_rows,
            "statuses": Attendance.Status.choices,
            "available_volunteers": available_volunteers,
        },
    )


@role_required("warden", "sdm_dc")
@require_POST
def event_attendance_add_volunteer(request, event_id):
    """Add an extra volunteer directly from the attendance sheet."""
    event = get_object_or_404(Event, id=event_id)
    volunteer_id = request.POST.get("volunteer_id")
    notes = (request.POST.get("notes") or "").strip()

    volunteer = get_object_or_404(
        User,
        id=volunteer_id,
        role=User.Role.VOLUNTEER,
    )
    ensure_attendance_record(
        event=event,
        volunteer=volunteer,
        selection_source=Attendance.SelectionSource.MANUAL_ADDED,
        marked_by=request.user,
        notes=notes,
    )
    log_audit_action(
        request.user,
        AuditLog.Action.ASSIGNED,
        "Attendance",
        volunteer.get_full_name() or volunteer.username,
        "Attendance",
        event.id,
        f"Assigned {volunteer.get_full_name() or volunteer.username} to {event.title}.",
    )
    messages.success(
        request,
        _("%(volunteer)s added to attendance.")
        % {"volunteer": volunteer.get_full_name() or volunteer.username},
    )
    return redirect("attendance:event_attendance", event_id=event.id)


@role_required("warden", "sdm_dc")
@require_POST
def event_attendance_mark(request, event_id, attendance_id, new_status):
    """Update one volunteer's attendance state for the event."""
    event = get_object_or_404(Event, id=event_id)
    attendance = get_object_or_404(Attendance, id=attendance_id, event=event)

    if new_status not in {choice[0] for choice in Attendance.Status.choices}:
        messages.error(request, _("Invalid attendance status."))
        return redirect("attendance:event_attendance", event_id=event.id)

    attendance.status = new_status
    attendance.marked_by = request.user
    attendance.save(update_fields=["status", "marked_by"])
    log_audit_action(
        request.user,
        AuditLog.Action.MARKED,
        "Attendance",
        attendance.volunteer.get_full_name() or attendance.volunteer.username,
        "Attendance",
        attendance.id,
        f"Marked attendance for {attendance.volunteer.get_full_name() or attendance.volunteer.username} at {event.title} as {attendance.get_status_display()}.",
    )
    messages.success(
        request,
        _("Attendance marked as %(status)s.") % {"status": attendance.get_status_display()},
    )
    return redirect("attendance:event_attendance", event_id=event.id)


@role_required("warden", "sdm_dc")
def event_attendance_export(request, event_id):
    """Download a spreadsheet of the attendance register for one event."""
    event = get_object_or_404(Event, id=event_id)
    attendance_rows = (
        Attendance.objects.filter(event=event)
        .select_related("volunteer")
        .order_by("volunteer__username")
    )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Attendance"
    headers = [
        "Volunteer Username",
        "Volunteer Name",
        "Selection Source",
        "Status",
        "Marked By",
        "Notes",
        "Marked At",
    ]
    sheet.append(headers)

    for row in attendance_rows:
        sheet.append(
            [
                row.volunteer.username,
                row.volunteer.get_full_name() or "-",
                row.get_selection_source_display(),
                row.get_status_display(),
                row.marked_by.get_full_name() or row.marked_by.username if row.marked_by else "-",
                row.notes or "-",
                row.marked_at.strftime("%Y-%m-%d %H:%M:%S") if row.marked_at else "-",
            ]
        )

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)

    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="attendance_{event.id}_{event.title.replace(" ", "_")}.xlsx"'
    )
    return response
