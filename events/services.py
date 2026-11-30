"""
Event business logic: volunteer opt-in and warden list management.

All functions here run inside a transaction and lock the event row, because
they change `slots_filled` — the one number that must never drift out of
sync with the actual opted-in rows.
"""

from django.db import transaction
from django.utils.translation import gettext_lazy as _

from accounts.models import AuditLog
from accounts.services import log_audit_action
from attendance.models import Attendance
from .forms import EventForm
from .models import Event, EventOptIn


class OptInError(Exception):
    """Raised when an opt-in/change is not allowed; message is user-facing."""


def create_event(actor, form):
    """Create an event from a validated EventForm and record its audit entry."""
    if not form.is_valid():
        raise ValueError("Cannot create an event from an invalid form.")
    event = form.save(commit=False)
    event.created_by = actor
    event.save()
    log_audit_action(
        actor,
        "Created",
        "Event",
        event.title,
        "Event",
        event.id,
        f"Created event '{event.title}' in {event.location}.",
    )
    return event


@transaction.atomic
def ensure_attendance_record(event, volunteer, selection_source, marked_by=None, notes=""):
    """Create or refresh the attendance row for a volunteer on an event."""
    if selection_source == Attendance.SelectionSource.MANUAL_ADDED:
        obj, created = Attendance.objects.get_or_create(
            event=event,
            volunteer=volunteer,
            defaults={
                "status": Attendance.Status.ABSENT,
                "selection_source": selection_source,
                "marked_by": marked_by,
                "notes": notes,
            },
        )
        if created:
            return obj
        if obj.selection_source == Attendance.SelectionSource.AUTO_SELECTED:
            obj.selection_source = selection_source
            obj.marked_by = marked_by
            obj.notes = notes or obj.notes
            obj.save(update_fields=["selection_source", "marked_by", "notes"])
        return obj

    obj, created = Attendance.objects.get_or_create(
        event=event,
        volunteer=volunteer,
        defaults={
            "status": Attendance.Status.ABSENT,
            "selection_source": selection_source,
            "marked_by": marked_by,
            "notes": notes,
        },
    )
    if created:
        return obj

    if obj.selection_source == Attendance.SelectionSource.MANUAL_ADDED:
        return obj

    if obj.status != Attendance.Status.ABSENT:
        obj.status = Attendance.Status.ABSENT
    obj.marked_by = marked_by
    if notes:
        obj.notes = notes
    obj.selection_source = selection_source
    obj.save(update_fields=["status", "selection_source", "marked_by", "notes"])
    return obj


@transaction.atomic
def opt_in(volunteer, event_id):
    """
    Confirm `volunteer` into `event` if slots remain.

    THE RACE-CONDITION "WHY" (design-doc flagged spot #2):

    Two volunteers click the LAST slot at the same moment. A naive
    check-then-write (`if slots_filled < slots_total: slots_filled += 1`)
    lets BOTH pass the check before either write lands → the event ends up
    with more confirmed volunteers than it has slots.

    Fix: `select_for_update()` takes a database-level lock on the Event row
    inside this transaction. The second request BLOCKS until the first
    transaction commits, then reads the UPDATED slots_filled and correctly
    sees the event as full. The decision happens in the database, where
    concurrent requests are serialised — not in Python, where they aren't.
    """
    event = Event.objects.select_for_update().get(id=event_id)

    if event.status != Event.Status.SCHEDULED:
        raise OptInError(_("This event is not open for opt-ins."))

    if event.event_date < timezone_today():
        raise OptInError(_("This event has already happened."))

    existing = EventOptIn.objects.filter(event=event, volunteer=volunteer).first()
    if existing:
        if existing.status == EventOptIn.Status.OPTED_IN:
            raise OptInError(_("You have already opted in to this event."))
        if existing.status == EventOptIn.Status.RESERVE:
            raise OptInError(_("You are already on the reserve list for this event."))
        # previously cancelled: fall through and re-confirm below

    if event.slots_filled >= event.slots_total:
        # No free slot: put the volunteer on the reserve list instead of a
        # hard failure, so they still show up in warden management views.
        if existing:  # was cancelled before → reuse row
            existing.status = EventOptIn.Status.RESERVE
            existing.save()
            log_audit_action(
                volunteer,
                AuditLog.Action.RESERVE,
                "Event",
                event.title,
                "EventOptIn",
                existing.id,
                f"{volunteer.get_full_name() or volunteer.username} joined the reserve list for {event.title}.",
            )
            return existing
        result = EventOptIn.objects.create(
            event=event, volunteer=volunteer, status=EventOptIn.Status.RESERVE,
        )
        log_audit_action(
            volunteer,
            AuditLog.Action.RESERVE,
            "Event",
            event.title,
            "EventOptIn",
            result.id,
            f"{volunteer.get_full_name() or volunteer.username} joined the reserve list for {event.title}.",
        )
        return result

    if existing:  # cancelled → re-confirm, consumes a slot again
        existing.status = EventOptIn.Status.OPTED_IN
        existing.save()
        result = existing
    else:
        result = EventOptIn.objects.create(event=event, volunteer=volunteer)
    event.slots_filled += 1
    event.save(update_fields=["slots_filled"])
    ensure_attendance_record(
        event=event,
        volunteer=volunteer,
        selection_source=Attendance.SelectionSource.AUTO_SELECTED,
        notes="Auto-created from confirmed opt-in.",
    )
    log_audit_action(
        volunteer,
        AuditLog.Action.OPTED_IN,
        "Event",
        event.title,
        "EventOptIn",
        result.id,
        f"{volunteer.get_full_name() or volunteer.username} opted in to {event.title}.",
    )
    return result


@transaction.atomic
def set_optin_status(actor, optin_id, new_status):
    """
    Warden action: move an entry between opted_in / reserve / cancelled.

    Keeps `slots_filled` in sync:
      leaving OPTED_IN (→ reserve/cancelled) frees a slot;
      entering OPTED_IN (← reserve) needs a free slot.
    """
    optin = (
        EventOptIn.objects.select_related("event")
        .select_for_update()
        .get(id=optin_id)
    )
    event = Event.objects.select_for_update().get(id=optin.event_id)
    old = optin.status
    if old == new_status:
        return optin  # nothing to do

    if old == EventOptIn.Status.OPTED_IN and new_status != EventOptIn.Status.OPTED_IN:
        event.slots_filled -= 1  # freeing a place
    if new_status == EventOptIn.Status.OPTED_IN and old != EventOptIn.Status.OPTED_IN:
        if event.slots_filled >= event.slots_total:
            raise OptInError("No free slots — cannot confirm this volunteer.")
        event.slots_filled += 1  # taking a place

    optin.status = new_status
    optin.save(update_fields=["status"])
    event.save(update_fields=["slots_filled"])

    if new_status == EventOptIn.Status.OPTED_IN:
        ensure_attendance_record(
            event=event,
            volunteer=optin.volunteer,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
            notes="Auto-created from confirmed opt-in.",
            marked_by=actor,
        )
        log_audit_action(
            actor,
            AuditLog.Action.ASSIGNED,
            "Attendance",
            f"{optin.volunteer.get_full_name() or optin.volunteer.username}",
            "EventOptIn",
            optin.id,
            f"Assigned {optin.volunteer.get_full_name() or optin.volunteer.username} to {event.title} as a confirmed volunteer.",
        )
    elif new_status in {EventOptIn.Status.RESERVE, EventOptIn.Status.CANCELLED}:
        Attendance.objects.filter(
            event=event,
            volunteer=optin.volunteer,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
        ).delete()
        log_audit_action(
            actor,
            AuditLog.Action.UPDATED,
            "Event",
            optin.volunteer.get_full_name() or optin.volunteer.username,
            "EventOptIn",
            optin.id,
            f"Updated volunteer status for {event.title}: {new_status}.",
        )

    return optin


def timezone_today():
    """Local (IST) today as a plain date — used for 'upcoming' comparisons."""
    from django.utils import timezone

    return timezone.localdate()
