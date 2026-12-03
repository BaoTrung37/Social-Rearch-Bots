from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.bots import BOT_REGISTRY, LinkedInBot
from src.config import BotConfig
from src.http_client import HttpClient
from src.models import ResearchPost
from src.search_providers import SearchHit, SearchProvider
from telegram_bot import ALL_PLATFORMS, BotStateStore, TelegramResearchBot
from tests.test_telegram import FakeTelegramClient


class FakeHttpClient(HttpClient):
    def __init__(self, json_map: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.json_map = json_map or {}

    def request_json(
        self,
        url: str,
        *,
        method: str = "GET",
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        for prefix, payload in self.json_map.items():
            if url.startswith(prefix):
                return payload
        raise AssertionError(f"Unexpected JSON request: {url}")


class FakeSearchProvider(SearchProvider):
    def __init__(self, hits: list[SearchHit]) -> None:
        super().__init__(BotConfig(), FakeHttpClient())
        self.hits = hits
        self.queries: list[str] = []

    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        self.queries.append(query)
        return self.hits[:limit]


class TestLinkedInBot(unittest.TestCase):
    def test_linkedin_registered_in_registry_and_telegram_platforms(self) -> None:
        self.assertIn("linkedin", BOT_REGISTRY)
        self.assertIs(BOT_REGISTRY["linkedin"], LinkedInBot)
        self.assertIn("linkedin", ALL_PLATFORMS)

    def test_linkedin_bot_search_extracts_posts_and_authors(self) -> None:
        cfg = BotConfig()
        search = FakeSearchProvider(
            [
                SearchHit(
                    title="Nguyen Van A on LinkedIn: AI Agents in Enterprise",
                    snippet="Practical lessons deploying AI agents at scale...",
                    url="https://www.linkedin.com/posts/nguyenvana_ai-agents-activity-7199999999999999-abcd",
                    provider="serper",
                    published_at="2026-05-12",
                ),
                SearchHit(
                    title="Future of SaaS | LinkedIn Pulse",
                    snippet="Deep dive article on B2B SaaS growth.",
                    url="https://www.linkedin.com/pulse/future-saas-acme-corp-12345",
                    provider="serper",
                ),
            ]
        )
        bot = LinkedInBot(cfg, FakeHttpClient(), search)
        posts = bot.collect("AI Agents", limit=5, since="2026-01-01")

        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0].platform, "linkedin")
        self.assertEqual(posts[0].author, "nguyenvana")
        self.assertEqual(posts[0].published_at, "2026-05-12")
        self.assertIn("site:linkedin.com/posts OR site:linkedin.com/pulse", search.queries[0])
        self.assertIn("after:2026-01-01", search.queries[0])

    def test_linkedin_bot_official_rest_api_collects_and_filters(self) -> None:
        cfg = BotConfig(
            linkedin_access_token="li_tok",
            linkedin_author_urns=["urn:li:organization:12345"],
        )
        http = FakeHttpClient(
            json_map={
                "https://api.linkedin.com/rest/posts": {
                    "elements": [
                        {
                            "id": "urn:li:share:7001",
                            "author": "urn:li:organization:12345",
                            "commentary": "AI Agents benchmark report 2026\nKey takeaways inside.",
                            "publishedAt": 1775001600000,  # 2026-04-01T00:00:00Z
                        },
                        {
                            "id": "urn:li:share:7002",
                            "author": "urn:li:organization:12345",
                            "commentary": "Unrelated company picnic announcement.",
                            "publishedAt": 1775001600000,
                        },
                    ]
                }
            }
        )
        bot = LinkedInBot(cfg, http, FakeSearchProvider([]))
        posts = bot.collect("AI Agents", limit=5)

        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].source_method, "linkedin_api")
        self.assertEqual(posts[0].author, "urn:li:organization:12345")
        self.assertIn("linkedin.com/feed/update/urn:li:share:7001", posts[0].url)
        self.assertTrue(posts[0].published_at.startswith("2026-04-01"))

    def test_telegram_bot_supports_linkedin_command(self) -> None:
        captured_platforms: list[list[str]] = []

        def fake_collector(**kwargs: Any) -> list[ResearchPost]:
            captured_platforms.append(list(kwargs["platforms"]))
            return [
                ResearchPost(
                    platform="linkedin",
                    source_method="serper",
                    query=kwargs["queries"][0],
                    title="LinkedIn Post",
                    content="Summary",
                    url="https://www.linkedin.com/posts/demo_ai-activity-123",
                    author="demo",
                )
            ]

        with tempfile.TemporaryDirectory() as tmpdir:
            tg = FakeTelegramClient()
            bot = TelegramResearchBot(
                config=BotConfig(telegram_bot_token="fake:token"),
                telegram=tg,
                state=BotStateStore(Path(tmpdir) / "state.json"),
                output_dir=Path(tmpdir) / "out",
                collector_fn=fake_collector,
            )
            bot.handle_update({"message": {"chat": {"id": 42}, "text": "/li AI Agents"}})
            self.assertEqual(captured_platforms, [["linkedin"]])
            self.assertEqual(len(tg.documents), 2)


if __name__ == "__main__":
    unittest.main()
