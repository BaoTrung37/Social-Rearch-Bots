from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.bots import FacebookBot, RedditBot, RssWebBot, ThreadsBot, XBot
from src.config import BotConfig
from src.exporters import deduplicate_posts, export_csv, export_json, normalize_url
from src.http_client import HttpClient
from src.models import ResearchPost
from src.search_providers import SearchHit, SearchProvider


class FakeHttpClient(HttpClient):
    def __init__(
        self,
        json_map: dict[str, Any] | None = None,
        text_map: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self.json_map = json_map or {}
        self.text_map = text_map or {}
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def request_json(
        self,
        url: str,
        *,
        method: str = "GET",
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        self.calls.append((url, params))
        for prefix, payload in self.json_map.items():
            if url.startswith(prefix):
                return payload
        raise AssertionError(f"Unexpected JSON request: {url}")

    def request_text(
        self,
        url: str,
        *,
        method: str = "GET",
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        form_body: dict[str, Any] | None = None,
    ) -> str:
        self.calls.append((url, params))
        for prefix, payload in self.text_map.items():
            if url.startswith(prefix):
                return payload
        raise AssertionError(f"Unexpected text request: {url}")


class FakeSearchProvider(SearchProvider):
    def __init__(self, hits: list[SearchHit]) -> None:
        super().__init__(BotConfig(), FakeHttpClient())
        self.hits = hits
        self.queries: list[str] = []

    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        self.queries.append(query)
        return self.hits[:limit]


class TestSocialResearchBots(unittest.TestCase):
    def test_facebook_bot_graph_and_search(self) -> None:
        cfg = BotConfig(
            meta_access_token="meta_tok",
            facebook_page_ids=["techpage"],
        )
        http = FakeHttpClient(
            json_map={
                "https://graph.facebook.com/v21.0/techpage/posts": {
                    "data": [
                        {
                            "id": "123_456",
                            "message": "AI Agent research update 2026\nFull details here",
                            "created_time": "2026-05-01T10:00:00+0000",
                            "permalink_url": "https://www.facebook.com/techpage/posts/456",
                            "shares": {"count": 12},
                            "reactions": {"summary": {"total_count": 88}},
                            "comments": {"summary": {"total_count": 15}},
                        }
                    ]
                }
            }
        )
        search = FakeSearchProvider(
            [
                SearchHit(
                    title="Facebook Post",
                    snippet="Snippet about AI Agent",
                    url="https://www.facebook.com/someauthor/posts/999",
                    provider="serper",
                )
            ]
        )
        bot = FacebookBot(cfg, http, search)
        posts = bot.collect("AI Agent", limit=5)

        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0].source_method, "meta_graph_api")
        self.assertEqual(posts[0].likes, 88)
        self.assertEqual(posts[0].shares, 12)
        self.assertEqual(posts[1].author, "someauthor")
        self.assertIn('site:facebook.com "AI Agent"', search.queries[0])

    def test_threads_bot_api_and_search(self) -> None:
        cfg = BotConfig(threads_access_token="threads_tok")
        http = FakeHttpClient(
            json_map={
                "https://graph.threads.net/v1.0/keyword_search": {
                    "data": [
                        {
                            "id": "th_1",
                            "text": "Thảo luận về AI Agent trên Threads",
                            "username": "researcher_vn",
                            "permalink": "https://www.threads.net/@researcher_vn/post/abc",
                            "timestamp": "2026-06-01T08:00:00+0000",
                            "media_type": "TEXT_POST",
                        }
                    ]
                }
            }
        )
        search = FakeSearchProvider(
            [
                SearchHit(
                    title="Threads post",
                    snippet="More AI Agent notes",
                    url="https://www.threads.com/@devuser/post/xyz",
                    provider="duckduckgo",
                )
            ]
        )
        bot = ThreadsBot(cfg, http, search)
        posts = bot.collect("AI Agent", limit=5)

        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0].source_method, "threads_api")
        self.assertEqual(posts[0].author, "@researcher_vn")
        self.assertEqual(posts[1].author, "@devuser")
        self.assertIn("site:threads.net OR site:threads.com", search.queries[0])

    def test_x_bot_v2_api(self) -> None:
        cfg = BotConfig(x_bearer_token="x_tok")
        http = FakeHttpClient(
            json_map={
                "https://api.twitter.com/2/tweets/search/recent": {
                    "data": [
                        {
                            "id": "999001",
                            "text": "Benchmarks for AI Agents",
                            "author_id": "u1",
                            "created_at": "2026-06-10T12:00:00Z",
                            "lang": "en",
                            "public_metrics": {
                                "like_count": 42,
                                "reply_count": 5,
                                "retweet_count": 9,
                            },
                        }
                    ],
                    "includes": {"users": [{"id": "u1", "username": "ml_builder"}]},
                }
            }
        )
        bot = XBot(cfg, http, FakeSearchProvider([]))
        posts = bot.collect("AI Agents", limit=1)

        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].author, "@ml_builder")
        self.assertEqual(posts[0].url, "https://x.com/ml_builder/status/999001")
        self.assertEqual(posts[0].likes, 42)

    def test_reddit_bot_json_and_since_filter(self) -> None:
        cfg = BotConfig(subreddits=["artificial"])
        http = FakeHttpClient(
            json_map={
                "https://www.reddit.com/r/artificial/search.json": {
                    "data": {
                        "children": [
                            {
                                "data": {
                                    "title": "New AI Agent paper",
                                    "selftext": "Summary of findings",
                                    "author": "alice",
                                    "subreddit": "artificial",
                                    "score": 150,
                                    "num_comments": 33,
                                    "created_utc": 1775001600,  # 2026-04-01
                                    "permalink": "/r/artificial/comments/abc/new_paper/",
                                }
                            },
                            {
                                "data": {
                                    "title": "Old post",
                                    "selftext": "Old content",
                                    "author": "bob",
                                    "subreddit": "artificial",
                                    "score": 10,
                                    "num_comments": 1,
                                    "created_utc": 1704067200,  # 2024-01-01
                                    "permalink": "/r/artificial/comments/old/old_post/",
                                }
                            },
                        ]
                    }
                }
            }
        )
        bot = RedditBot(cfg, http, FakeSearchProvider([]))
        posts = bot.collect("AI Agent", limit=10, since="2026-01-01")

        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].author, "u/alice")
        self.assertEqual(posts[0].likes, 150)

    def test_rss_bot_parses_rss_and_atom(self) -> None:
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Nghiên cứu AI Agent tại Việt Nam</title>
            <description><![CDATA[<p>Nội dung bài viết <b>chi tiết</b></p>]]></description>
            <link>https://example.com/ai-agent</link>
            <pubDate>Tue, 02 Jun 2026 08:00:00 GMT</pubDate>
            <source>TechNews</source>
          </item>
          <item>
            <title>Bản tin thời tiết</title>
            <description>Trời nắng</description>
            <link>https://example.com/weather</link>
          </item>
        </channel></rss>"""

        cfg = BotConfig(rss_feeds=["https://example.com/rss.xml"])
        http = FakeHttpClient(
            text_map={
                "https://example.com/rss.xml": rss_xml,
                "https://news.google.com/rss/search": "<rss><channel></channel></rss>",
            }
        )
        bot = RssWebBot(cfg, http, FakeSearchProvider([]))
        posts = bot.collect("AI Agent", limit=5)

        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].title, "Nghiên cứu AI Agent tại Việt Nam")
        self.assertEqual(posts[0].content, "Nội dung bài viết chi tiết")
        self.assertEqual(posts[0].author, "TechNews")

    def test_ddg_html_parser(self) -> None:
        sample_html = """
        <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.threads.net%2F%40demo%2Fpost%2F1">Demo <b>Threads</b> Post</a>
        <a class="result__snippet">This is a <b>snippet</b>.</a>
        """
        hits = SearchProvider._parse_ddg_html(sample_html, limit=5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].url, "https://www.threads.net/@demo/post/1")
        self.assertEqual(hits[0].title, "Demo Threads Post")
        self.assertEqual(hits[0].snippet, "This is a snippet.")

    def test_dedup_and_exports(self) -> None:
        p1 = ResearchPost(
            platform="facebook",
            source_method="serper",
            query="AI",
            title="Bài viết 1",
            content="Nội dung tiếng Việt",
            url="https://facebook.com/page/posts/1?fbclid=abc123&utm_source=x",
        )
        p2 = ResearchPost(
            platform="facebook",
            source_method="meta_graph_api",
            query="AI",
            title="Bài viết 1 (trùng)",
            content="Nội dung trùng",
            url="https://facebook.com/page/posts/1/",
        )
        self.assertEqual(normalize_url(p1.url), normalize_url(p2.url))
        deduped = deduplicate_posts([p1, p2])
        self.assertEqual(len(deduped), 1)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = export_csv(deduped, Path(tmpdir) / "out.csv")
            json_path = export_json(deduped, Path(tmpdir) / "out.json", queries=["AI"])

            with csv_path.open("r", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["title"], "Bài viết 1")

            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(data["total_posts"], 1)
            self.assertEqual(data["counts_by_platform"], {"facebook": 1})


if __name__ == "__main__":
    unittest.main()
