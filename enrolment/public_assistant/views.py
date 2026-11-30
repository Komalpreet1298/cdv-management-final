"""Unauthenticated, source-grounded chatbot endpoint for public visitors."""

import hashlib
import hmac
import ipaddress
import json
import logging

from django.conf import settings
from django.core.cache import caches
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from redis.exceptions import RedisError

from .retrieval import PublicKnowledgeError
from .service import PublicAnswerUnavailable, answer_public_question

logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 16_000
MAX_MESSAGE_CHARACTERS = 2_000
MAX_HISTORY_ITEMS = 6
MAX_HISTORY_MESSAGE_CHARACTERS = 800
REQUESTS_PER_MINUTE = 8
SUPPORTED_LANGUAGES = {
    "en": "English",
    "en-us": "English",
    "en-in": "English",
    "hi": "Hindi",
    "hi-in": "Hindi",
    "pa": "Punjabi",
    "pa-in": "Punjabi",
}
CHAT_LANGUAGE_CODES = {"en-in", "hi-in", "pa-in"}


def _parse_request(request):
    if request.content_type != "application/json":
        return None, 415
    try:
        body = request.body
    except RequestDataTooBig:
        return None, 413
    if len(body) > MAX_REQUEST_BYTES:
        return None, 413
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, 400
    if not isinstance(payload, dict):
        return None, 400
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip():
        return None, 400
    if len(message.strip()) > MAX_MESSAGE_CHARACTERS:
        return None, 400
    language = payload.get("language")
    if language is not None and (
        not isinstance(language, str) or language.casefold() not in CHAT_LANGUAGE_CODES
    ):
        return None, 400
    return {
        "message": message.strip(),
        "history": _validated_history(payload.get("history")),
        "language": language.casefold() if language is not None else None,
    }, None


def _validated_history(value):
    if not isinstance(value, list):
        return []
    history = []
    for item in value[-MAX_HISTORY_ITEMS:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        text = item.get("text")
        if role in {"user", "assistant"} and isinstance(text, str) and text.strip():
            history.append({
                "role": role,
                "text": text.strip()[:MAX_HISTORY_MESSAGE_CHARACTERS],
            })
    return history


def _client_ip_key(request):
    address = request.META.get("REMOTE_ADDR", "")
    try:
        address = str(ipaddress.ip_address(address))
    except ValueError:
        return None
    digest = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        address.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"cdvms-public-chat:{digest}"


def _allow_request(request):
    key = _client_ip_key(request)
    if not key:
        return False
    cache = caches["public_assistant"]
    if cache.add(key, 1, timeout=60):
        return True
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=60)
        count = 1
    return count <= REQUESTS_PER_MINUTE


def _json_error(message, status):
    return JsonResponse({"error": message}, status=status)


@require_POST
@csrf_protect
def public_assistant_chat(request):
    if not settings.DEBUG and not settings.PUBLIC_ASSISTANT_REDIS_CONFIGURED:
        return _json_error(
            _("The public chatbot is unavailable until its shared rate-limit cache is configured."),
            503,
        )
    try:
        if not _allow_request(request):
            return _json_error(
                _("Please wait a moment before asking another question."),
                429,
            )
    except RedisError:
        logger.exception("Public assistant Redis rate-limit cache is unavailable.")
        return _json_error(
            _("The public chatbot is temporarily unavailable. Please try again later."),
            503,
        )

    payload, error_status = _parse_request(request)
    if error_status == 415:
        return _json_error(_("The chat request must use JSON."), error_status)
    if error_status == 413:
        return _json_error(_("The chat request is too large."), error_status)
    if error_status:
        return _json_error(
            _(
                "Enter a question of 1 to 2,000 characters in valid JSON and, "
                "if selecting a language, choose English, Hindi, or Punjabi."
            ),
            error_status,
        )

    language_code = payload["language"] or request.LANGUAGE_CODE.casefold()
    language = SUPPORTED_LANGUAGES.get(language_code, "English")
    try:
        result = answer_public_question(
            payload["message"],
            payload["history"],
            language,
        )
    except (PublicKnowledgeError, PublicAnswerUnavailable):
        logger.exception("Public assistant could not produce a grounded answer.")
        return _json_error(
            _("The public knowledge service is temporarily unavailable. Please try again later."),
            503,
        )
    return JsonResponse(result)
