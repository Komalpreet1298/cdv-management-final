"""
Views for the events app: warden event/media management + volunteer pages.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import VolunteerProfileChangeRequest
from accounts.services import log_audit_action

from attendance.models import Attendance
from .forms import EventForm, MediaItemForm
from .models import Event, EventOptIn, MediaItem
from .services import (
    OptInError,
    create_event,
    ensure_attendance_record,
    opt_in,
    set_optin_status,
)

User = get_user_model()


# --- Warden / SDM -------------------------------------------------------------

@role_required("warden", "sdm_dc")
def event_list(request):
    """All events, newest first — the warden's starting page for event work."""
    events = Event.objects.all()
    profile_change_requests = VolunteerProfileChangeRequest.objects.filter(
        status=VolunteerProfileChangeRequest.Status.PENDING
    ).select_related("volunteer__user")
    return render(
        request,
        "events/event_list.html",
        {"events": events, "profile_change_requests": profile_change_requests},
    )


@role_required("warden", "sdm_dc")
def event_create(request):
    form = EventForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        event = create_event(request.user, form)
        messages.success(request, _("Event '%(title)s' created.") % {"title": event.title})
        return redirect("events:event_list")
    return render(request, "events/event_form.html", {"form": form, "is_new": True})


@role_required("warden", "sdm_dc")
def event_edit(request, event_id):
    event = get_object_or_404(Event, id=event_id)
    form = EventForm(request.POST or None, instance=event)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_audit_action(
            request.user,
            "Updated",
            "Event",
            event.title,
            "Event",
            event.id,
            f"Updated event '{event.title}'.",
        )
        messages.success(request, _("Event '%(title)s' updated.") % {"title": event.title})
        return redirect("events:event_list")
    return render(request, "events/event_form.html", {"form": form, "is_new": False})


@role_required("warden", "sdm_dc")
def event_optins(request, event_id):
    """
    The opted-in volunteer list for one event, with actions to confirm /
    mark reserve / remove. This is where wardens fix mistakes in the list.
    """
    event = get_object_or_404(Event, id=event_id)
    optins = (
        EventOptIn.objects.filter(event=event)
        .select_related("volunteer__volunteer_profile")
        .order_by("opted_at")
    )
    available_volunteers = (
        User.objects.filter(role=User.Role.VOLUNTEER)
        .exclude(attendance_records__event=event)
        .order_by("first_name", "username")
        .distinct()
    )
    return render(
        request,
        "events/event_optins.html",
        {
            "event": event,
            "optins": optins,
            "statuses": EventOptIn.Status,
            "available_volunteers": available_volunteers,
        },
    )


@role_required("warden", "sdm_dc")
@require_POST
def optin_set_status(request, optin_id, new_status):
    try:
        optin = set_optin_status(request.user, optin_id, new_status)
    except OptInError as e:
        messages.error(request, str(e))
    else:
        messages.success(
            request,
            _("Entry updated (%(status)s).") % {"status": optin.get_status_display()},
        )
    return redirect("events:event_optins", event_id=optin.event_id)


@role_required("warden", "sdm_dc")
@require_POST
def event_manual_attendance_add(request, event_id):
    event = get_object_or_404(Event, id=event_id)
    volunteer_id = request.POST.get("volunteer_id")
    notes = (request.POST.get("notes") or "").strip()

    if not volunteer_id:
        messages.error(request, _("Please choose a volunteer to add."))
        return redirect("events:event_optins", event_id=event.id)

    volunteer = get_object_or_404(User, id=volunteer_id, role=User.Role.VOLUNTEER)

    try:
        ensure_attendance_record(
            event=event,
            volunteer=volunteer,
            selection_source=Attendance.SelectionSource.MANUAL_ADDED,
            marked_by=request.user,
            notes=notes,
        )
    except Exception as exc:  # pragma: no cover - defensive UI safety net
        messages.error(request, _("Could not add volunteer: %(error)s") % {"error": exc})
        return redirect("events:event_optins", event_id=event.id)

    log_audit_action(
        request.user,
        "Assigned",
        "Attendance",
        volunteer.get_full_name() or volunteer.username,
        "Attendance",
        event.id,
        f"Assigned {volunteer.get_full_name() or volunteer.username} to the attendance sheet for {event.title}.",
    )
    messages.success(
        request,
        _("%(volunteer)s added to the attendance sheet.")
        % {"volunteer": volunteer.get_full_name() or volunteer.username},
    )
    return redirect("events:event_optins", event_id=event.id)


# --- Volunteer ----------------------------------------------------------------

@role_required("volunteer")
def dashboard_events(request):
    """
    Upcoming events with an Opt in button. Each card knows the viewer's own
    opt-in state, so the template can disable/label buttons correctly.
    """
    today = timezone.localdate()

    events = Event.objects.filter(
        status=Event.Status.SCHEDULED, event_date__gte=today,
    )

    # Map: event_id -> this volunteer's opt-in status for that event.
    my_optins = {
        o.event_id: o.status
        for o in EventOptIn.objects.filter(volunteer=request.user, event__in=events)
    }

    # Pair each event with its status once, here, so the template stays dumb.
    event_items = [
        {"event": event, "my_status": my_optins.get(event.id)}
        for event in events
    ]

    return render(
        request,
        "events/volunteer_events.html",
        {"event_items": event_items, "today": today},
    )


@role_required("volunteer")
@require_POST
def optin_action(request, event_id):
    try:
        result = opt_in(request.user, event_id)
    except OptInError as e:
        messages.error(request, str(e))
    else:
        if result.status == EventOptIn.Status.RESERVE:
            messages.info(request, _("Slots are full — you are on the reserve list."))
        else:
            messages.success(request, _("You have opted in successfully!"))
    return redirect("events:dashboard_events")


# --- Volunteer dashboard + profile (Phase 4) -----------------------------------

@role_required("volunteer")
def dashboard(request):
    """
    The volunteer's home page with four sections:
      1. Upcoming events — opted-in ones and open ones side by side
      2. Past events     — opted into, date already passed
      3. Media gallery   — photos from events they opted into
      4. Attendance      — own history (empty until Phase 5 seeds data)
    """
    today = timezone.localdate()
    profile_change_notifications = list(
        VolunteerProfileChangeRequest.objects.filter(
            volunteer__user=request.user,
            status__in=[
                VolunteerProfileChangeRequest.Status.APPROVED,
                VolunteerProfileChangeRequest.Status.REJECTED,
            ],
            notified_at__isnull=True,
        ).order_by("reviewed_at")
    )
    if profile_change_notifications:
        VolunteerProfileChangeRequest.objects.filter(
            pk__in=[item.pk for item in profile_change_notifications],
            notified_at__isnull=True,
        ).update(notified_at=timezone.now())

    my_optins = EventOptIn.objects.filter(
        volunteer=request.user,
    ).select_related("event")

    upcoming = [
        o for o in my_optins
        if o.event.event_date >= today and o.status != EventOptIn.Status.CANCELLED
    ]
    past = [
        o for o in my_optins
        if o.event.event_date < today and o.status != EventOptIn.Status.CANCELLED
    ]

    # Open events the volunteer has NOT opted into yet (call to action cards).
    opted_event_ids = {o.event_id for o in my_optins}
    open_events = Event.objects.filter(
        status=Event.Status.SCHEDULED, event_date__gte=today,
    ).exclude(id__in=opted_event_ids)

    # Gallery: media from any event they participated in (not cancelled).
    participating_ids = {o.event_id for o in my_optins} - {
        o.event_id for o in my_optins if o.status == EventOptIn.Status.CANCELLED
    }
    gallery = MediaItem.objects.filter(event_id__in=participating_ids)[:24]

    attendance = Attendance.objects.filter(volunteer=request.user).select_related("event")

    return render(
        request,
        "events/dashboard.html",
        {
            "upcoming_optins": upcoming,
            "past_optins": past,
            "open_events": open_events,
            "gallery": gallery,
            "attendance": attendance,
            "today": today,
            "profile_change_notifications": profile_change_notifications,
        },
    )


@role_required("volunteer")
def profile_view(request):
    """Keep the original profile URL while using the expanded account profile page."""
    from accounts.views import my_volunteer_profile

    return my_volunteer_profile(request)


# --- Warden media management ----------------------------------------------------

@role_required("warden", "sdm_dc")
def event_media(request, event_id):
    """Upload + manage photos for one event."""
    event = get_object_or_404(Event, id=event_id)
    form = MediaItemForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.event = event
        item.uploaded_by = request.user
        item.save()
        log_audit_action(
            request.user,
            "Uploaded",
            "Media",
            event.title,
            "MediaItem",
            item.id,
            f"Uploaded media for event '{event.title}'.",
        )
        messages.success(request, _("Photo uploaded."))
        return redirect("events:event_media", event_id=event.id)
    return render(
        request,
        "events/event_media.html",
        {"event": event, "form": form, "media": event.media.all()},
    )


@role_required("warden", "sdm_dc")
@require_POST
def media_delete(request, media_id):
    item = get_object_or_404(MediaItem, id=media_id)
    event_id = item.event_id
    item.image.delete(save=False)  # also removes the file from /media
    item.delete()
    messages.success(request, _("Photo deleted."))
    return redirect("events:event_media", event_id=event_id)
