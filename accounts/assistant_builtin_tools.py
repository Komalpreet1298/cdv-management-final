"""Built-in CDVMS tools registered with the assistant's approved tool registry."""

import re
import uuid

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from events.forms import EventForm
from events.models import Event, EventOptIn
from events.services import OptInError, create_event, opt_in

from .assistant_tools import (
    AssistantToolError,
    clear_pending_task,
    get_pending_task,
    register_tool,
    save_pending_task,
)
from .models import User

ALL_ROLES = {
    User.Role.WARDEN,
    User.Role.SDM_DC,
    User.Role.VOLUNTEER,
    User.Role.OFFICIAL,
}
STAFF_ROLES = {User.Role.WARDEN, User.Role.SDM_DC}
VOLUNTEER_ROLES = {User.Role.VOLUNTEER}


def _parameters(properties=None, required=None):
    return {
        "type": "OBJECT",
        "properties": properties or {},
        "required": required or [],
    }


def _field(kind, description, **options):
    return {"type": kind, "description": description, **options}


def _task_conflict(user, conversation_id, expected_kind):
    task = get_pending_task(user, conversation_id)
    if task and task.get("kind") != expected_kind:
        return {
            "status": "another_task_pending",
            "message": (
                "There is another CDVMS action awaiting confirmation. Ask the user "
                "to confirm or cancel it before starting a different action."
            ),
        }
    return None


def _upcoming_events(limit=20):
    return [
        {
            "event_id": event.pk,
            "title": event.title,
            "date": event.event_date.isoformat(),
            "time": event.event_time.strftime("%H:%M") if event.event_time else None,
            "location": event.location,
            "description": event.description,
            "slots_left": event.slots_left,
            "status": event.get_status_display(),
        }
        for event in Event.objects.filter(
            status=Event.Status.SCHEDULED,
            event_date__gte=timezone.localdate(),
        ).order_by("event_date", "event_time", "title")[:limit]
    ]


@register_tool(
    name="find_upcoming_events",
    description=(
        "Find public upcoming scheduled events and return IDs, dates, times, locations, "
        "descriptions, and available slots. Use before preparing a volunteer registration."
    ),
    parameters=_parameters(),
    roles=ALL_ROLES,
)
def find_upcoming_events(user, arguments, *, conversation_id, confirmation_text):
    if arguments:
        raise AssistantToolError("This tool takes no arguments.")
    return {"events": _upcoming_events()}


@register_tool(
    name="update_event_draft",
    description=(
        "Create or update a draft for a new CDVMS event. This does not save the event. "
        "Call with any details provided so far; the tool returns missing fields, validation "
        "errors, or a full preview that must be explicitly confirmed before creation."
    ),
    parameters=_parameters({
        "title": _field("STRING", "Event name, at most 150 characters."),
        "event_date": _field("STRING", "Event date in YYYY-MM-DD format."),
        "event_time": _field("STRING", "Start time in 24-hour HH:MM format."),
        "location": _field("STRING", "Event location, at most 200 characters."),
        "description": _field("STRING", "Short event description."),
        "slots_total": _field("INTEGER", "Positive number of volunteer places."),
    }),
    roles=STAFF_ROLES,
)
def update_event_draft(user, arguments, *, conversation_id, confirmation_text):
    conflict = _task_conflict(user, conversation_id, "create_event")
    if conflict:
        return conflict

    task = get_pending_task(user, conversation_id) or {
        "kind": "create_event",
        "phase": "collecting",
        "data": {},
    }
    draft = dict(task.get("data") or {})
    for key, value in arguments.items():
        if value is None:
            continue
        if key == "slots_total":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10000:
                raise AssistantToolError("Volunteer places must be a whole number from 1 to 10,000.")
        elif not isinstance(value, str):
            raise AssistantToolError(f"{key} must be text.")
        elif len(value.strip()) > (10000 if key == "description" else 200):
            raise AssistantToolError(f"{key} is too long.")
        draft[key] = value.strip() if isinstance(value, str) else value

    required = ("title", "event_date", "event_time", "location", "slots_total")
    missing = [field for field in required if not draft.get(field)]
    task["data"] = draft
    if missing:
        task["phase"] = "collecting"
        save_pending_task(user, conversation_id, task)
        return {
            "status": "collecting_details",
            "missing_fields": missing,
            "collected_fields": sorted(draft),
        }

    form_data = {
        **draft,
        "status": Event.Status.SCHEDULED,
        "description": draft.get("description", ""),
    }
    form = EventForm(data=form_data)
    if not form.is_valid():
        task["phase"] = "collecting"
        save_pending_task(user, conversation_id, task)
        return {
            "status": "validation_errors",
            "field_errors": {
                name: [str(error) for error in errors]
                for name, errors in form.errors.items()
            },
        }

    cleaned_date = form.cleaned_data["event_date"]
    if cleaned_date < timezone.localdate():
        task["phase"] = "collecting"
        save_pending_task(user, conversation_id, task)
        return {
            "status": "validation_errors",
            "field_errors": {
                "event_date": ["Choose today or a future date for a scheduled event."]
            },
        }

    cleaned = form.cleaned_data
    draft = {
        "title": cleaned["title"],
        "event_date": cleaned_date.isoformat(),
        "event_time": cleaned["event_time"].strftime("%H:%M"),
        "location": cleaned["location"],
        "description": cleaned.get("description", ""),
        "slots_total": cleaned["slots_total"],
        "status": Event.Status.SCHEDULED,
    }
    task.update({
        "phase": "awaiting_confirmation",
        "data": draft,
        "confirmation_id": uuid.uuid4().hex,
    })
    save_pending_task(user, conversation_id, task)
    return {"status": "awaiting_confirmation", "event": draft}


@register_tool(
    name="prepare_event_registration",
    description=(
        "Prepare a volunteer's opt-in for one public upcoming event. If event_id is omitted, "
        "return the upcoming event choices. Preparation never registers the volunteer; it "
        "returns a confirmation preview first."
    ),
    parameters=_parameters({
        "event_id": _field("INTEGER", "ID of the event selected by the volunteer."),
        "title": _field("STRING", "Event name when its ID is not yet known."),
    }),
    roles=VOLUNTEER_ROLES,
)
def prepare_event_registration(user, arguments, *, conversation_id, confirmation_text):
    conflict = _task_conflict(user, conversation_id, "register_event")
    if conflict:
        return conflict

    event_id = arguments.get("event_id")
    title = arguments.get("title")
    if event_id is None and not title:
        return {"status": "choose_event", "events": _upcoming_events()}
    if event_id is not None and (isinstance(event_id, bool) or not isinstance(event_id, int)):
        raise AssistantToolError("Choose an event from the available list.")

    events = Event.objects.filter(
        status=Event.Status.SCHEDULED,
        event_date__gte=timezone.localdate(),
    )
    if event_id is not None:
        event = events.filter(pk=event_id).first()
        matches = [event] if event else []
    else:
        matches = list(events.filter(title__icontains=title.strip()).order_by("event_date")[:6])
    if len(matches) != 1:
        return {
            "status": "choose_event",
            "events": [
                {
                    "event_id": event.pk,
                    "title": event.title,
                    "date": event.event_date.isoformat(),
                    "time": event.event_time.strftime("%H:%M") if event.event_time else None,
                    "location": event.location,
                }
                for event in matches
            ] or _upcoming_events(),
        }

    event = matches[0]
    existing = EventOptIn.objects.filter(event=event, volunteer=user).first()
    if existing and existing.status != EventOptIn.Status.CANCELLED:
        return {
            "status": "already_registered",
            "event": event.title,
            "registration_status": existing.get_status_display(),
        }

    task = {
        "kind": "register_event",
        "phase": "awaiting_confirmation",
        "event_id": event.pk,
        "event": {
            "title": event.title,
            "date": event.event_date.isoformat(),
            "time": event.event_time.strftime("%H:%M") if event.event_time else None,
            "location": event.location,
            "slots_left": event.slots_left,
        },
        "confirmation_id": uuid.uuid4().hex,
    }
    save_pending_task(user, conversation_id, task)
    return {
        "status": "awaiting_confirmation",
        "event": {
            "event_id": event.pk,
            "title": event.title,
            "date": event.event_date.isoformat(),
            "time": event.event_time.strftime("%H:%M") if event.event_time else None,
            "location": event.location,
            "slots_left": event.slots_left,
            "note": "If capacity is full when confirmed, the existing service may place the volunteer on the reserve list.",
        },
    }


_YES_PREFIXES = (
    "yes", "yeah", "yep", "confirm", "confirmed", "i confirm", "go ahead", "do it",
    "sounds good",
    "create it", "register me", "sign me up", "please do",
    "हाँ", "हां", "जी हाँ", "जी हां", "ठीक है", "कर दीजिए", "बना दीजिए",
    "हाँ कर दो", "हां कर दो", "haan", "han", "haan ji", "hanji", "theek hai", "kar do",
    "ਬਿਲਕੁਲ", "ਹਾਂ", "ਹਾਂ ਜੀ", "ਠੀਕ ਹੈ", "ਕਰ ਦਿਓ", "ਬਣਾ ਦਿਓ",
    "haan ji", "hanji", "theek aa", "bilkul",
)
_NO_OR_CHANGE_WORDS = (
    "not", "don't", "do not", "cancel", "wait", "stop", "change", "edit", "instead",
    "नहीं", "मत", "रुक", "बदल", "ਨਹੀਂ", "ਨਾ", "ਰੁਕ", "ਬਦਲ",
)


def _is_explicit_confirmation(value):
    if not isinstance(value, str) or not value.strip():
        return False
    normalized = re.sub(r"[^\w\s]", " ", value.casefold(), flags=re.UNICODE)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if any(term in normalized for term in _NO_OR_CHANGE_WORDS):
        return False
    return any(
        normalized == prefix or normalized.startswith(prefix + " ")
        for prefix in _YES_PREFIXES
    )


def _create_or_register(user, task):
    if task["kind"] == "create_event":
        form = EventForm(data=task["data"])
        if not form.is_valid():
            return {
                "status": "validation_errors",
                "field_errors": {
                    name: [str(error) for error in errors]
                    for name, errors in form.errors.items()
                },
            }
        if form.cleaned_data["event_date"] < timezone.localdate():
            return {
                "status": "validation_errors",
                "field_errors": {
                    "event_date": ["Choose today or a future date for a scheduled event."]
                },
            }
        with transaction.atomic():
            event = create_event(user, form)
        return {
            "status": "created",
            "event": {
                "id": event.pk,
                "title": event.title,
                "date": event.event_date.isoformat(),
                "time": event.event_time.strftime("%H:%M") if event.event_time else None,
                "location": event.location,
            },
        }

    try:
        result = opt_in(user, task["event_id"])
    except Event.DoesNotExist as error:
        raise AssistantToolError("That event is no longer available.") from error
    except OptInError as error:
        raise AssistantToolError(str(error)) from error
    return {
        "status": "registered",
        "event_id": result.event_id,
        "event": result.event.title,
        "registration_status": result.get_status_display(),
        "slots_left": result.event.slots_left,
    }


@register_tool(
    name="confirm_pending_action",
    description=(
        "Execute the pending CDVMS event creation or event registration only after the "
        "current user message is an explicit yes/confirmation. Never call this based only "
        "on earlier conversation."
    ),
    parameters=_parameters(),
    roles=STAFF_ROLES | VOLUNTEER_ROLES,
)
def confirm_pending_action(user, arguments, *, conversation_id, confirmation_text):
    if arguments:
        raise AssistantToolError("This tool takes no arguments.")
    task = get_pending_task(user, conversation_id)
    if not task or task.get("phase") != "awaiting_confirmation":
        return {"status": "nothing_to_confirm"}
    if not _is_explicit_confirmation(confirmation_text):
        return {"status": "explicit_confirmation_required"}

    cache_key = f"cdvms-assistant-task-confirm:{user.pk}:{conversation_id}"
    if not cache.add(cache_key, task.get("confirmation_id"), timeout=60):
        return {"status": "confirmation_in_progress"}
    try:
        result = _create_or_register(user, task)
        if result.get("status") in {"created", "registered"}:
            clear_pending_task(user, conversation_id)
        return result
    finally:
        cache.delete(cache_key)


@register_tool(
    name="cancel_pending_action",
    description=(
        "Cancel a pending event creation or event registration after the user clearly asks "
        "to cancel it. This tool never changes an event or opt-in record."
    ),
    parameters=_parameters(),
    roles=STAFF_ROLES | VOLUNTEER_ROLES,
)
def cancel_pending_action(user, arguments, *, conversation_id, confirmation_text):
    if arguments:
        raise AssistantToolError("This tool takes no arguments.")
    task = get_pending_task(user, conversation_id)
    if not task:
        return {"status": "nothing_to_cancel"}
    normalized = re.sub(
        r"[^\w\s]", " ", confirmation_text.casefold(), flags=re.UNICODE
    )
    if not any(term in normalized for term in (
        "cancel", "stop", "never mind", "nevermind", "रद्द", "छोड़", "ਰੱਦ", "ਛੱਡ",
    )):
        return {"status": "explicit_cancellation_required"}
    clear_pending_task(user, conversation_id)
    return {"status": "cancelled"}
