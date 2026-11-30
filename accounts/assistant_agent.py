"""Bounded Gemini function-calling orchestration for CDVMS write tasks."""

import json
import re

from .assistant_tools import (
    AssistantToolError,
    get_pending_task,
    tool_declarations_for,
    execute_registered_tool,
    valid_conversation_id,
)
from .assistant_builtin_tools import _is_explicit_confirmation
from .assistant_service import _generate_gemini_content

MAX_TOOL_ROUNDS = 4
LANGUAGE_NAMES = {
    "en-IN": "English",
    "hi-IN": "Hindi",
    "pa-IN": "Punjabi",
}


def is_agent_task_turn(user, message, conversation_id):
    if valid_conversation_id(conversation_id) and get_pending_task(user, conversation_id):
        return True

    text = message.casefold()
    if user.role in {"warden", "sdm_dc"}:
        return bool(re.search(
            r"(create|make|add|schedule|organize|organise|plan|बना|बनाएं|बनाइए|बनाएँ|"
            r"आयोजित|करें|करिए|ਰੱਖ|ਬਣਾਓ|ਕਰਵਾਓ).{0,60}"
            r"(event|exercise|drill|कार्यक्रम|इवेंट|ਸਮਾਗਮ|"
            r"ਅਭਿਆਸ)|(event|exercise|drill|कार्यक्रम|इवेंट|ਸਮਾਗਮ).{0,60}"
            r"(create|make|add|schedule|बना|बनाएं|बनाइए|बनाएँ|करें|करिए|रखें|"
            r"ਰੱਖ|ਬਣਾਓ|ਕਰਵਾਓ)",
            text,
        ))
    if user.role == "volunteer":
        return bool(re.search(
            r"(register me|sign me up|opt ?in|join (the|an|this)? ?event|"
            r"i want to (join|attend)|enroll me|मेरे लिए पंजीकरण|मुझे .* में शामिल|"
            r"कार्यक्रम में शामिल|रजिस्टर कर|ਮੇਰਾ ਨਾਮ ਦਰਜ|ਮੈਨੂੰ .* ਵਿੱਚ ਸ਼ਾਮਲ|"
            r"ਸਮਾਗਮ ਵਿੱਚ ਸ਼ਾਮਲ|ਮੈਨੂੰ ਰਜਿਸਟਰ|ਮੇਰੇ ਲਈ .* ਦਰਜ|"
            r"ਇਸ ਸਮਾਗਮ ਵਿੱਚ ਸ਼ਾਮਲ)",
            text,
        ))
    return False


def _tool_result(user, name, arguments, conversation_id, confirmation_text):
    try:
        return execute_registered_tool(
            user,
            name,
            arguments,
            conversation_id=conversation_id,
            confirmation_text=confirmation_text,
        )
    except AssistantToolError as error:
        return {"error": str(error)}


def confirm_pending_action_for_turn(user, conversation_id, utterance):
    """Execute a pending action directly when this turn explicitly confirms it."""
    task = get_pending_task(user, conversation_id)
    if not task or task.get("phase") != "awaiting_confirmation":
        return None
    if not _is_explicit_confirmation(utterance):
        return None
    return execute_registered_tool(
        user,
        "confirm_pending_action",
        {},
        conversation_id=conversation_id,
        confirmation_text=utterance,
    )


def format_confirmed_action(result, language):
    status = result.get("status")
    if status == "registered":
        event = result["event"]
        registration_status = result.get("registration_status", "")
        if language == "hi-IN":
            label = "आरक्षित सूची" if registration_status == "Reserve" else "पुष्ट"
            return f'"{event}" के लिए आपका पंजीकरण पूरा हुआ ({label})।'
        if language == "pa-IN":
            label = "ਰਿਜ਼ਰਵ ਸੂਚੀ" if registration_status == "Reserve" else "ਪੁਸ਼ਟੀ ਹੋਈ"
            return f'"{event}" ਲਈ ਤੁਹਾਡਾ ਨਾਮ ਦਰਜ ਹੋ ਗਿਆ ਹੈ ({label})।'
        return f'You are registered for "{event}" ({registration_status}).'

    if status == "created":
        event = result["event"]
        time_text = event.get("time")
        if language == "hi-IN":
            time_label = f' समय {time_text}' if time_text else ""
            return (
                f'"{event["title"]}" कार्यक्रम {event["date"]}{time_label} '
                f'"{event["location"]}" में बना दिया गया।'
            )
        if language == "pa-IN":
            time_label = f' ਸਮਾਂ {time_text}' if time_text else ""
            return (
                f'"{event["title"]}" ਸਮਾਗਮ {event["date"]}{time_label} '
                f'"{event["location"]}" ਵਿਖੇ ਬਣਾ ਦਿੱਤਾ ਗਿਆ ਹੈ।'
            )
        time_label = f' at {time_text}' if time_text else ""
        return (
            f'Created "{event["title"]}" for {event["date"]}{time_label} '
            f'in {event["location"]}.'
        )

    return result.get("message", "The requested action could not be completed.")


def run_agent_turn(
    user, question, history, language, conversation_id, page_context=None
):
    """Run a bounded Gemini function-call loop; tools enforce all write rules."""
    declarations = tool_declarations_for(user)
    if not declarations or not valid_conversation_id(conversation_id):
        return None

    pending = get_pending_task(user, conversation_id)
    pending_context = (
        {
            key: pending[key]
            for key in ("kind", "phase", "data", "event")
            if key in pending
        }
        if pending
        else None
    )
    prompt = {
        "question": question,
        "recent_conversation": history[-8:],
        "pending_action": pending_context,
        "reply_language": LANGUAGE_NAMES.get(language, "English"),
        "role": user.get_role_display(),
        "current_page": page_context,
    }
    payload = {
        "system_instruction": {
            "parts": [{
                "text": (
                    "You are the CDVMS action assistant. Continue the current task from its "
                    "server-provided pending_action and recent conversation. Reply concisely in "
                    "the requested language (English, Hindi, or Punjabi). For event creation, "
                    "collect title, date, time, location, and capacity; description is optional. "
                    "Use update_event_draft to validate and retain details, then show the exact "
                    "validated preview and ask for confirmation. For volunteer registration, "
                    "use find_upcoming_events, resolve the volunteer's chosen event, and call "
                    "prepare_event_registration to show a preview and ask for confirmation. "
                    "Only call confirm_pending_action when the current question itself clearly "
                    "confirms the exact pending action; the server independently verifies this. "
                    "Never imply that an action succeeded unless the tool result says so. Use "
                    "only registered function tools for CDVMS operations; never invent facts, "
                    "execute SQL/code, or request sensitive personal information. If the user "
                    "changes details, update the draft and request confirmation again. Use the "
                    "current page to tailor guidance; never invent URLs because verified "
                    "role-appropriate navigation links are rendered separately."
                )
            }]
        },
        "contents": [{
            "role": "user",
            "parts": [{"text": json.dumps(prompt, ensure_ascii=False)}],
        }],
        "tools": [{"function_declarations": declarations}],
        # Gemini 3.5 Flash-Lite no longer accepts explicit sampling settings.
        "generationConfig": {"maxOutputTokens": 700},
    }

    for _ in range(MAX_TOOL_ROUNDS):
        model_content = _generate_gemini_content(payload)
        if not model_content:
            return None
        parts = model_content.get("parts", [])
        calls = [
            part["functionCall"]
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("functionCall"), dict)
        ]
        if not calls:
            response_text = "\n".join(
                part["text"] for part in parts
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
            return response_text[:4000].strip() or None

        payload["contents"].append(model_content)
        function_responses = []
        for call in calls[:4]:
            name = call.get("name")
            arguments = call.get("args", {})
            result = (
                _tool_result(user, name, arguments, conversation_id, question)
                if isinstance(name, str)
                else {"error": "The requested function is invalid."}
            )
            function_response = {
                "name": name if isinstance(name, str) else "",
                "response": {"result": result},
            }
            if isinstance(call.get("id"), str):
                function_response["id"] = call["id"]
            function_responses.append({"functionResponse": function_response})
        payload["contents"].append({
            "role": "user",
            "parts": function_responses,
        })
    return None
