"""Fetch verified RSS feeds and retain the last successful official updates."""

from datetime import timezone as datetime_timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
import http.client
import logging
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import CivilDefenceNewsItem
from .sources import NEWS_FEEDS, NewsFeed, is_approved_source_url

logger = logging.getLogger(__name__)

MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_FEED_ITEMS = 100
MAX_DESCRIPTION_LENGTH = 4000

RELEVANT_TERMS = (
    "civil defence", "civil defense", "disaster", "emergency", "earthquake",
    "flood", "cyclone", "heatwave", "heat wave", "preparedness", "training",
    "volunteer", "relief", "evacuation", "tsunami", "storm", "landslide",
    "lightning", "warning", "alert", "advisory", "risk", "guideline",
    "mitigation", "recovery", "fire", "public notice", "notification",
    "recruitment", "drill",
)


class NewsFeedError(Exception):
    """A configured official feed could not be fetched or parsed safely."""


class _TextOnlyParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


class _ApprovedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        destination = urllib.parse.urljoin(request.full_url, new_url)
        if not is_approved_source_url(destination):
            raise NewsFeedError("The feed redirected to a non-approved source.")
        return super().redirect_request(
            request, file_pointer, code, message, headers, destination
        )


def _local_name(tag):
    return tag.rsplit("}", 1)[-1].casefold()


def _plain_text(value):
    parser = _TextOnlyParser()
    parser.feed(unescape(value or ""))
    return " ".join(" ".join(parser.parts).split())


def _entry_value(entry, name):
    for child in entry:
        if _local_name(child.tag) == name:
            if name == "link":
                return child.attrib.get("href") or (child.text or "").strip()
            return (child.text or "").strip()
    return ""


def _parse_publication_date(value):
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        parsed = parse_datetime(value)
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        parsed = parsed.replace(tzinfo=datetime_timezone.utc)
    return parsed


def _category_for(title, description):
    text = f"{title} {description}".casefold()
    if any(term in text for term in (
        "training", "capacity building", "mock drill", "exercise",
    )):
        return CivilDefenceNewsItem.Category.TRAINING
    if any(term in text for term in (
        "advertisement", "recruitment", "last date", "invitation", "application",
    )):
        return CivilDefenceNewsItem.Category.NOTICE
    if any(term in text for term in (
        "alert", "warning", "cyclone", "earthquake", "flood", "heatwave",
        "heat wave", "tsunami", "landslide", "lightning", "storm",
    )):
        return CivilDefenceNewsItem.Category.DISASTER
    if any(term in text for term in (
        "notice", "notification",
    )):
        return CivilDefenceNewsItem.Category.NOTICE
    if any(term in text for term in (
        "government", "ministry", "policy", "guideline", "scheme", "announces",
    )):
        return CivilDefenceNewsItem.Category.ANNOUNCEMENT
    return CivilDefenceNewsItem.Category.NEWS


def _parse_feed(body, feed):
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise NewsFeedError("The feed contains unsupported XML declarations.")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise NewsFeedError("The official feed did not contain valid XML.") from None

    entries = [
        element for element in root.iter()
        if _local_name(element.tag) in {"item", "entry"}
    ][:MAX_FEED_ITEMS]
    feed_host = urlparse(feed.feed_url).hostname
    items = []
    for entry in entries:
        title = _plain_text(_entry_value(entry, "title"))
        url = _entry_value(entry, "link")
        description = _plain_text(
            _entry_value(entry, "description")
            or _entry_value(entry, "summary")
            or _entry_value(entry, "content")
        )[:MAX_DESCRIPTION_LENGTH]
        published_text = (
            _entry_value(entry, "pubdate")
            or _entry_value(entry, "published")
            or _entry_value(entry, "updated")
        )
        published_at = _parse_publication_date(published_text)

        if (
            not title
            or not published_at
            or not is_approved_source_url(url)
            or urlparse(url).hostname != feed_host
        ):
            continue
        if not any(term in f"{title} {description}".casefold() for term in RELEVANT_TERMS):
            continue

        items.append({
            "source_key": feed.source_key,
            "source_name": feed.name,
            "title": title[:300],
            "description": description,
            "category": _category_for(title, description),
            "published_at": published_at,
            "url": url,
        })
    return items


def _fetch_feed(feed):
    if not isinstance(feed, NewsFeed) or not is_approved_source_url(feed.feed_url):
        raise NewsFeedError("The configured feed URL is not an approved HTTPS source.")

    request = urllib.request.Request(
        feed.feed_url,
        headers={"User-Agent": "CDVMS-Official-News/1.0", "Accept": "application/rss+xml, application/atom+xml, application/xml"},
    )
    opener = urllib.request.build_opener(_ApprovedRedirectHandler())
    try:
        with opener.open(request, timeout=20) as response:
            final_url = response.geturl()
            if not is_approved_source_url(final_url):
                raise NewsFeedError("The feed resolved to a non-approved URL.")
            body = response.read(MAX_FEED_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise NewsFeedError(f"The source returned HTTP {error.code}.") from None
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        TimeoutError,
        OSError,
    ) as error:
        logger.warning(
            "Could not fetch official news feed %s (%s).",
            feed.source_key,
            type(error).__name__,
        )
        raise NewsFeedError("The official feed could not be reached.") from None

    if len(body) > MAX_FEED_BYTES:
        raise NewsFeedError("The feed exceeded the configured size limit.")
    return body


def refresh_news():
    """Refresh each available feed while preserving saved items on source failures."""
    successful_sources = []
    failures = []
    new_or_updated = 0

    for feed in NEWS_FEEDS:
        try:
            items = _parse_feed(_fetch_feed(feed), feed)
        except NewsFeedError as error:
            failures.append((feed, str(error)))
            continue

        for item in items:
            _saved, created = CivilDefenceNewsItem.objects.update_or_create(
                url=item["url"],
                defaults=item,
            )
            if created:
                new_or_updated += 1
        successful_sources.append(feed)

    if not successful_sources:
        raise NewsFeedError(
            "No official news feed could be refreshed; saved news has been left unchanged."
        )
    return {
        "successful_sources": successful_sources,
        "failures": failures,
        "new_or_updated": new_or_updated,
    }
