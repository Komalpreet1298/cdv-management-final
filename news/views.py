"""Public Civil Defence news dashboard and its source-grounded assistant."""

import hashlib
import hmac
import ipaddress
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import caches
from django.core.exceptions import RequestDataTooBig
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from redis.exceptions import RedisError

from .assistant import NewsAssistantError, answer_news_question
from .models import CivilDefenceNewsItem
from .sources import OFFICIAL_SOURCE_LINKS

logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 12_000
MAX_ITEM_IDS = 100
MAX_QUESTION_CHARACTERS = 800
REQUESTS_PER_MINUTE = 8
ASSISTANT_MODES = {"question", "summarize", "important", "daily", "weekly"}


def dashboard(request):
    """Render a public, searchable notice board; no sign-in is required."""
    items = CivilDefenceNewsItem.objects.all()
    query = request.GET.get("q", "").strip()[:100]
    category = request.GET.get("category", "")
    sort = request.GET.get("sort", "latest")

    if query:
        items = items.filter(
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(source_name__icontains=query)
        )
    category_values = {value for value, _label in CivilDefenceNewsItem.Category.choices}
    if category in category_values:
        items = items.filter(category=category)
    else:
        category = ""
    if sort == "oldest":
        items = items.order_by("published_at", "pk")
    else:
        sort = "latest"
        items = items.order_by("-published_at", "-pk")

    paginator = Paginator(items, 12)
    page_obj = paginator.get_page(request.GET.get("page"))
    latest = CivilDefenceNewsItem.objects.order_by("-fetched_at").first()
    context = {
        "page_obj": page_obj,
        "categories": CivilDefenceNewsItem.Category.choices,
        "query": query,
        "selected_category": category,
        "selected_sort": sort,
        "last_refreshed": latest.fetched_at if latest else None,
        "official_sources": OFFICIAL_SOURCE_LINKS,
    }
    return render(request, "news/dashboard.html", context)


def _client_key(request):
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
    return f"cdvms-news-assistant:{digest}"


def _allow_request(request):
    key = _client_key(request)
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


def _parse_assistant_request(request):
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

    mode = payload.get("mode")
    question = payload.get("question", "")
    item_ids = payload.get("item_ids", [])
    if mode not in ASSISTANT_MODES:
        return None, 400
    if not isinstance(question, str) or len(question.strip()) > MAX_QUESTION_CHARACTERS:
        return None, 400
    if mode == "question" and not question.strip():
        return None, 400
    if not isinstance(item_ids, list) or len(item_ids) > MAX_ITEM_IDS:
        return None, 400
    if any(
        isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 1
        for item_id in item_ids
    ):
        return None, 400
    return {
        "mode": mode,
        "question": question.strip(),
        "item_ids": list(dict.fromkeys(item_ids)),
    }, None


@require_POST
@csrf_protect
def news_assistant(request):
    """Answer only from news records selected by the requested action."""
    if not settings.DEBUG and not settings.PUBLIC_ASSISTANT_REDIS_CONFIGURED:
        return _json_error(
            "The public news assistant requires a shared rate-limit cache in production.",
            503,
        )
    try:
        if not _allow_request(request):
            return _json_error("Please wait a moment before asking again.", 429)
    except RedisError:
        logger.exception("News assistant rate-limit cache is unavailable.")
        return _json_error("The news assistant is temporarily unavailable.", 503)

    payload, error_status = _parse_assistant_request(request)
    if error_status:
        return _json_error("The news assistant request is invalid.", error_status)

    if payload["mode"] in {"daily", "weekly"}:
        today = timezone.localdate()
        start_date = today if payload["mode"] == "daily" else today - timedelta(days=6)
        items = CivilDefenceNewsItem.objects.filter(
            published_at__date__gte=start_date,
            published_at__date__lte=today,
        ).order_by("-published_at")[:40]
    else:
        if not payload["item_ids"]:
            return _json_error("Select displayed news before asking the assistant.", 400)
        items = CivilDefenceNewsItem.objects.filter(
            pk__in=payload["item_ids"],
        ).order_by("-published_at")[:40]

    language = request.LANGUAGE_CODE.split("-", 1)[0].casefold()
    try:
        result = answer_news_question(
            payload["mode"],
            payload["question"],
            items,
            language,
        )
    except NewsAssistantError:
        logger.exception("The Gemini news assistant could not answer from retrieved news.")
        return _json_error("The news assistant could not produce a grounded answer.", 503)
    return JsonResponse(result)
