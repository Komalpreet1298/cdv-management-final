"""Focused tests for official news ingestion, the public board and its assistant."""

import json
from datetime import datetime, timezone
from unittest.mock import patch

from django.core.cache import caches
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .assistant import answer_news_question
from .ingestion import NewsFeedError, _category_for, _parse_feed, refresh_news
from .models import CivilDefenceNewsItem
from .sources import NewsFeed


FEED = NewsFeed(
    "ndma",
    "National Disaster Management Authority (NDMA)",
    "https://ndma.gov.in/en/rss.xml",
)

TEST_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "news-tests-default",
    },
    "public_assistant": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "news-tests-public-assistant",
    },
}


def create_news_item(**overrides):
    values = {
        "source_key": "ndma",
        "source_name": "National Disaster Management Authority (NDMA)",
        "title": "Civil Defence preparedness update",
        "description": "Official update about community disaster preparedness.",
        "category": CivilDefenceNewsItem.Category.DISASTER,
        "published_at": datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
        "url": "https://ndma.gov.in/en/node/1",
    }
    values.update(overrides)
    return CivilDefenceNewsItem.objects.create(**values)


class NewsFeedParsingTests(TestCase):
    def test_notice_category_does_not_get_overridden_by_a_hazard_keyword(self):
        self.assertEqual(
            _category_for("Advertisement for heatwave programme", ""),
            CivilDefenceNewsItem.Category.NOTICE,
        )
        self.assertEqual(
            _category_for("Heatwave warning for residents", ""),
            CivilDefenceNewsItem.Category.DISASTER,
        )

    def test_rss_parser_keeps_dated_relevant_official_entries_only(self):
        body = b"""<?xml version="1.0"?>
        <rss version="2.0"><channel>
          <item>
            <title>Disaster preparedness advisory</title>
            <link>https://ndma.gov.in/en/node/20</link>
            <description><![CDATA[<p>Official guidance for flood preparedness.</p>]]></description>
            <pubDate>Sat, 28 Nov 2026 12:00:00 +0000</pubDate>
          </item>
          <item>
            <title>Shri Example</title>
            <link>https://ndma.gov.in/en/node/21</link>
            <description>Profile details only.</description>
            <pubDate>Sat, 28 Nov 2026 12:00:00 +0000</pubDate>
          </item>
          <item>
            <title>Disaster notice on an external site</title>
            <link>https://example.com/not-official</link>
            <description>Unofficial notice.</description>
            <pubDate>Sat, 28 Nov 2026 12:00:00 +0000</pubDate>
          </item>
        </channel></rss>"""

        items = _parse_feed(body, FEED)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://ndma.gov.in/en/node/20")
        self.assertEqual(
            items[0]["category"],
            CivilDefenceNewsItem.Category.DISASTER,
        )
        self.assertEqual(items[0]["description"], "Official guidance for flood preparedness.")

    def test_feed_parser_rejects_xml_entity_declarations(self):
        with self.assertRaises(NewsFeedError):
            _parse_feed(
                b'<!DOCTYPE rss [<!ENTITY x "unsafe">]><rss>&x;</rss>',
                FEED,
            )

    @patch("news.ingestion._fetch_feed", side_effect=NewsFeedError("offline"))
    @patch("news.ingestion.NEWS_FEEDS", (FEED,))
    def test_all_source_failures_preserve_existing_items(self, _fetch):
        existing = create_news_item()

        with self.assertRaises(NewsFeedError):
            refresh_news()

        self.assertTrue(CivilDefenceNewsItem.objects.filter(pk=existing.pk).exists())


class PublicNewsDashboardTests(TestCase):
    def setUp(self):
        self.url = reverse("news:dashboard")
        self.first = create_news_item(
            title="Flood warning for the region",
            category=CivilDefenceNewsItem.Category.DISASTER,
            url="https://ndma.gov.in/en/node/30",
            published_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
        )
        self.second = create_news_item(
            title="Civil Defence training programme",
            category=CivilDefenceNewsItem.Category.TRAINING,
            url="https://ndma.gov.in/en/node/31",
            published_at=datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc),
        )

    def test_dashboard_is_public_and_displays_source_metadata(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.first.title)
        self.assertContains(response, "National Disaster Management Authority")
        self.assertContains(response, self.first.url)
        self.assertContains(response, reverse("news:assistant"))

    def test_search_category_and_sort_filters_are_applied(self):
        response = self.client.get(self.url, {
            "q": "Civil Defence",
            "category": CivilDefenceNewsItem.Category.TRAINING,
            "sort": "oldest",
        })

        self.assertEqual(list(response.context["page_obj"].object_list), [self.second])


@override_settings(CACHES=TEST_CACHES, DEBUG=True)
class NewsAssistantTests(TestCase):
    def setUp(self):
        caches["public_assistant"].clear()
        self.url = reverse("news:assistant")
        self.item = create_news_item(
            title="Civil Defence flood training announced",
            description="The official update describes a flood response training programme.",
            category=CivilDefenceNewsItem.Category.TRAINING,
            url="https://ndma.gov.in/en/node/40",
        )

    @patch("news.assistant._generate_gemini_content")
    def test_assistant_uses_retrieved_news_and_returns_its_date_and_source(self, generate):
        generate.return_value = {"parts": [{"text": "A flood response training programme is described."}]}

        result = answer_news_question(
            "question",
            "What training was announced?",
            [self.item],
            "en",
        )

        self.assertEqual(result["sources"][0]["url"], self.item.url)
        self.assertEqual(result["sources"][0]["published_at"], "28 Nov 2026")
        prompt = generate.call_args.args[0]
        self.assertIn(self.item.title, prompt["contents"][0]["parts"][0]["text"])
        self.assertNotIn("database", prompt["contents"][0]["parts"][0]["text"].casefold())

    @patch("news.assistant._generate_gemini_content")
    def test_unmatched_question_abstains_without_calling_gemini(self, generate):
        result = answer_news_question("question", "Tell me about space travel.", [self.item])

        self.assertEqual(result["sources"], [])
        self.assertIn("couldn't find an update", result["answer"])
        generate.assert_not_called()

    def test_public_endpoint_returns_grounded_answer_and_citations(self):
        with patch("news.views.answer_news_question") as answer:
            answer.return_value = {
                "answer": "A flood response training programme was announced.",
                "sources": [{
                    "title": self.item.title,
                    "source": self.item.source_name,
                    "published_at": "28 Nov 2026",
                    "url": self.item.url,
                }],
            }
            response = self.client.post(
                self.url,
                data=json.dumps({
                    "mode": "question",
                    "question": "What training was announced?",
                    "item_ids": [self.item.pk],
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sources"][0]["published_at"], "28 Nov 2026")

    def test_invalid_item_id_is_rejected(self):
        response = self.client.post(
            self.url,
            data=json.dumps({
                "mode": "summarize",
                "item_ids": [True],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_assistant_post_requires_csrf_protection(self):
        csrf_client = Client(enforce_csrf_checks=True)

        response = csrf_client.post(
            self.url,
            data=json.dumps({
                "mode": "summarize",
                "item_ids": [self.item.pk],
            }),
            content_type="application/json",
            HTTP_HOST="localhost",
        )

        self.assertEqual(response.status_code, 403)
