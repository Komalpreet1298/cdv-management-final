"""Authenticated JSON endpoints for the shared CDVMS command assistant."""

import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .assistant_agent import (
    confirm_pending_action_for_turn,
    format_confirmed_action,
    is_agent_task_turn,
    run_agent_turn,
)
from .assistant_service import (
    _GENERAL_FALLBACK,
    LiveAssistantError,
    LiveToolError,
    LiveToolPermissionError,
    _is_staff,
    allow_request,
    ask_gemini,
    create_live_access_token,
    execute_live_tool,
    get_assistant_actions,
    get_assistant_page_context,
    format_database_answer,
    get_enrolment_guidance_context,
    get_database_context,
)
from .assistant_tools import (
    AssistantToolError,
    AssistantToolPermissionError,
    execute_registered_tool,
    get_registered_tool,
    valid_conversation_id,
)

MAX_CHAT_BODY = 16_000
ALLOWED_LANGUAGES = {"en-IN", "hi-IN", "pa-IN"}


def _authenticated_json_user(request):
    if not request.user.is_authenticated:
        return None, JsonResponse(
            {"error": "Please sign in to use the command assistant."},
            status=401,
        )
    if request.user.role not in {"warden", "sdm_dc", "volunteer", "official"}:
        return None, JsonResponse({"error": "This account cannot use the assistant."}, status=403)
    return request.user, None


def _parse_json_body(request):
    if len(request.body) > MAX_CHAT_BODY:
        return None
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _validated_history(value):
    if not isinstance(value, list):
        return []
    history = []
    for item in value[-8:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        text = item.get("text")
        if role in {"user", "assistant"} and isinstance(text, str):
            entry = {"role": role, "text": text[:1000]}
            guide_step = item.get("guide_step")
            if role == "assistant" and isinstance(guide_step, int) and 1 <= guide_step <= 7:
                entry["guide_step"] = guide_step
            history.append(entry)
    return history


@require_POST
@csrf_protect
def command_assistant_chat(request):
    user, error = _authenticated_json_user(request)
    if error:
        return error
    if not allow_request(user, "chat", 12):
        return JsonResponse(
            {"error": "You have reached the chat limit. Please wait a minute and try again."},
            status=429,
        )

    payload = _parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "The chat request must be valid JSON."}, status=400)
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > 2000:
        return JsonResponse(
            {"error": "Enter a message of 1 to 2,000 characters."},
            status=400,
        )
    language = payload.get("language", "en-IN")
    if language not in ALLOWED_LANGUAGES:
        language = "en-IN"
    history = _validated_history(payload.get("history"))
    conversation_id = payload.get("conversation_id")

    current_page = get_assistant_page_context(payload.get("current_path"), user)
    if is_agent_task_turn(user, message.strip(), conversation_id):
        if not valid_conversation_id(conversation_id):
            return JsonResponse(
                {"error": "Refresh the assistant and start a new conversation."},
                status=400,
            )
        action_context = get_database_context(message.strip(), user)
        actions = get_assistant_actions(
            user, message.strip(), action_context, language
        )
        try:
            confirmed_result = confirm_pending_action_for_turn(
                user, conversation_id, message.strip()
            )
        except AssistantToolPermissionError as error:
            return JsonResponse({"error": str(error)}, status=403)
        except AssistantToolError as error:
            return JsonResponse({"error": str(error)}, status=409)
        if confirmed_result is not None:
            response_payload = {
                "response": format_confirmed_action(confirmed_result, language),
                "source": "agent",
                "actions": actions,
            }
            if confirmed_result.get("status") == "registered":
                response_payload["action_result"] = {
                    "type": "event_registration",
                    "event_id": confirmed_result["event_id"],
                    "registration_status": confirmed_result["registration_status"],
                    "slots_left": confirmed_result["slots_left"],
                }
            return JsonResponse(response_payload)
        response_text = run_agent_turn(
            user,
            message.strip(),
            history,
            language,
            conversation_id,
            current_page,
        )
        if response_text:
            return JsonResponse({
                "response": response_text,
                "source": "agent",
                "actions": actions,
            })
        return JsonResponse(
            {
                "error": (
                    "The action assistant is unavailable. Check the Gemini configuration "
                    "and try again; no new action was completed."
                )
            },
            status=503,
        )

    context = get_enrolment_guidance_context(message.strip(), history)
    if context is None:
        context = get_database_context(message.strip(), user)
    actions = get_assistant_actions(user, message.strip(), context, language)
    fallback = format_database_answer(context, language)
    if context and context.get("kind") == "restricted":
        return JsonResponse({
            "response": fallback,
            "source": "permissions",
            "actions": actions,
        })

    ai_response = ask_gemini(
        message.strip(),
        context,
        history,
        language,
        page_context=current_page,
        available_actions=actions,
        user=user,
    )
    guide_step = (
        context["data"]["step"]
        if context and context.get("kind") == "enrolment_guidance"
        else None
    )
    if ai_response:
        result = {"response": ai_response, "source": "gemini", "actions": actions}
        if guide_step is not None:
            result["guide_step"] = guide_step
        return JsonResponse(result)
    if fallback:
        result = {"response": fallback, "source": "database", "actions": actions}
        if guide_step is not None:
            result["guide_step"] = guide_step
        return JsonResponse(result)
    if context is None and _is_staff(user):
        return JsonResponse({
            "response": _GENERAL_FALLBACK,
            "source": "help",
            "actions": actions,
        })
    if context is None:
        return JsonResponse(
            {
                "response": (
                    "I can answer questions about your own profile and attendance, "
                    "and upcoming events. Try asking about one of those."
                ),
                "source": "help",
                "actions": actions,
            }
        )
    return JsonResponse(
        {
            "response": (
                "Gemini is unavailable right now. The database result could not be prepared; "
                "please try again shortly."
            ),
            "source": "unavailable",
        },
        status=503,
    )


@require_POST
@csrf_protect
def command_assistant_live_token(request):
    user, error = _authenticated_json_user(request)
    if error:
        return error
    if not allow_request(user, "live-token", 3):
        return JsonResponse(
            {"error": "Please wait a minute before starting another voice session."},
            status=429,
        )
    payload = _parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "The voice session request must be valid JSON."}, status=400)
    current_page = get_assistant_page_context(payload.get("current_path"), user)
    try:
        session = create_live_access_token(user, current_page)
    except LiveAssistantError as error:
        return JsonResponse({"error": str(error)}, status=503)
    return JsonResponse(session)


@require_POST
@csrf_protect
def command_assistant_live_tool(request):
    user, error = _authenticated_json_user(request)
    if error:
        return error
    if not allow_request(user, "live-tool", 30):
        return JsonResponse(
            {"error": "The voice assistant is making too many database requests. Try again shortly."},
            status=429,
        )
    payload = _parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "The tool request must be valid JSON."}, status=400)
    name = payload.get("name")
    arguments = payload.get("args", {})
    conversation_id = payload.get("conversation_id")
    confirmation_text = payload.get("current_turn_text", "")
    if not isinstance(name, str) or len(name) > 80 or not isinstance(arguments, dict):
        return JsonResponse({"error": "The database function request is invalid."}, status=400)
    if get_registered_tool(name):
        if not valid_conversation_id(conversation_id):
            return JsonResponse(
                {"error": "Start a new assistant conversation and try again."},
                status=400,
            )
        try:
            result = execute_registered_tool(
                user,
                name,
                arguments,
                conversation_id=conversation_id,
                confirmation_text=confirmation_text,
            )
        except AssistantToolPermissionError as error:
            return JsonResponse({"error": str(error)}, status=403)
        except AssistantToolError as error:
            return JsonResponse({"error": str(error)}, status=400)
        return JsonResponse({"result": result})
    try:
        result = execute_live_tool(user, name, arguments)
    except LiveToolPermissionError as error:
        return JsonResponse({"error": str(error)}, status=403)
    except LiveToolError as error:
        return JsonResponse({"error": str(error)}, status=400)
    return JsonResponse({"result": result})
