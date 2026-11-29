"""Registry for authenticated, explicitly approved CDVMS assistant tools."""

import re
from dataclasses import dataclass
from typing import Any, Callable

from django.core.cache import cache

CONVERSATION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
TASK_CACHE_TTL = 30 * 60


class AssistantToolError(Exception):
    """A safe-to-display tool validation or execution error."""


class AssistantToolPermissionError(AssistantToolError):
    """The current role is not permitted to execute a tool."""


@dataclass(frozen=True)
class AssistantTool:
    name: str
    description: str
    parameters: dict[str, Any]
    roles: frozenset[str]
    handler: Callable[..., dict[str, Any]]


_TOOL_REGISTRY: dict[str, AssistantTool] = {}


def register_tool(*, name, description, parameters, roles):
    """Register a callable using a fixed schema and an explicit role allowlist."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", name):
        raise ValueError("Assistant tool names must be safe snake_case identifiers.")

    def decorator(handler):
        if name in _TOOL_REGISTRY:
            raise ValueError(f"Assistant tool {name!r} is already registered.")
        _TOOL_REGISTRY[name] = AssistantTool(
            name=name,
            description=description,
            parameters=parameters,
            roles=frozenset(roles),
            handler=handler,
        )
        return handler

    return decorator


def get_registered_tool(name):
    return _TOOL_REGISTRY.get(name)


def tool_declarations_for(user):
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        }
        for tool in _TOOL_REGISTRY.values()
        if user.role in tool.roles
    ]


def execute_registered_tool(
    user,
    name,
    arguments,
    *,
    conversation_id,
    confirmation_text="",
):
    if not user.is_authenticated:
        raise AssistantToolPermissionError("Sign in before using CDVMS tools.")
    tool = get_registered_tool(name)
    if tool is None:
        raise AssistantToolError("That assistant tool is not registered.")
    if user.role not in tool.roles:
        raise AssistantToolPermissionError("This tool is not available for your role.")
    if not isinstance(arguments, dict):
        raise AssistantToolError("Tool arguments must be an object.")
    properties = tool.parameters.get("properties", {})
    if set(arguments) - set(properties):
        raise AssistantToolError("The tool received unsupported arguments.")
    if not valid_conversation_id(conversation_id):
        raise AssistantToolError("Start a new assistant conversation and try again.")
    if not isinstance(confirmation_text, str) or len(confirmation_text) > 2000:
        raise AssistantToolError("The confirmation message is invalid.")
    return tool.handler(
        user,
        arguments,
        conversation_id=conversation_id,
        confirmation_text=confirmation_text,
    )


def valid_conversation_id(value):
    return isinstance(value, str) and CONVERSATION_ID_RE.fullmatch(value) is not None


def _task_cache_key(user, conversation_id):
    if not valid_conversation_id(conversation_id):
        raise AssistantToolError("Start a new assistant conversation and try again.")
    return f"cdvms-assistant-task:{user.pk}:{conversation_id}"


def get_pending_task(user, conversation_id):
    return cache.get(_task_cache_key(user, conversation_id))


def save_pending_task(user, conversation_id, task):
    cache.set(_task_cache_key(user, conversation_id), task, timeout=TASK_CACHE_TTL)


def clear_pending_task(user, conversation_id):
    cache.delete(_task_cache_key(user, conversation_id))
