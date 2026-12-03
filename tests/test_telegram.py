from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.config import BotConfig
from src.models import ResearchPost
from src.telegram_client import (
    TelegramClient,
    _build_multipart_body,
    format_posts_for_telegram,
    split_telegram_message,
)
from telegram_bot import BotStateStore, TelegramResearchBot


class FakeTelegramClient(TelegramClient):
    def __init__(self) -> None:
        super().__init__(bot_token="fake:token")
        self.messages: list[tuple[str, str]] = []
        self.documents: list[tuple[str, Path, str]] = []

    def send_message(
        self,
        chat_id: str | int,
        text: str,
        *,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        self.messages.append((str(chat_id), text))
        return {"ok": True}

    def send_document(
        self,
        chat_id: str | int,
        file_path: str | Path,
        *,
        caption: str = "",
    ) -> dict[str, Any]:
        self.documents.append((str(chat_id), Path(file_path), caption))
        return {"ok": True}


class TestTelegramIntegration(unittest.TestCase):
    def test_format_and_split_messages(self) -> None:
        posts = [
            ResearchPost(
                platform="threads",
                source_method="threads_api",
                query="AI",
                title="Bài viết <test> & phân tích",
                content="Nội dung nghiên cứu chi tiết",
                url="https://threads.net/@alice/post/1",
                author="@alice",
                likes=120,
            )
        ]
        html_msg = format_posts_for_telegram(posts, queries=["AI"])
        self.assertIn("&lt;test&gt; &amp; phân tích", html_msg)
        self.assertIn("THREADS · @alice · 👍 120", html_msg)

        long_text = "\n".join(f"Line {i} " + ("x" * 100) for i in range(60))
        chunks = split_telegram_message(long_text, max_len=1000)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(len(c) <= 1000 for c in chunks))

    def test_multipart_body_contains_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "report.csv"
            p.write_text("a,b\n1,2\n", encoding="utf-8")
            body = _build_multipart_body(
                boundary="TESTBOUNDARY",
                fields={"chat_id": "123", "caption": "CSV"},
                file_field="document",
                file_path=p,
            )
            self.assertIn(b'name="chat_id"', body)
            self.assertIn(b'filename="report.csv"', body)
            self.assertIn(b"a,b\n1,2\n", body)

    def test_bot_commands_watch_scan_and_auth(self) -> None:
        sample_posts = [
            ResearchPost(
                platform="facebook",
                source_method="serper",
                query="AI Agent",
                title="Facebook AI Post",
                content="Nội dung nghiên cứu",
                url="https://facebook.com/page/posts/100?fbclid=xyz",
                author="page",
            )
        ]

        def fake_collector(**kwargs: Any) -> list[ResearchPost]:
            return list(sample_posts)

        with tempfile.TemporaryDirectory() as tmpdir:
            state = BotStateStore(Path(tmpdir) / "state.json")
            tg = FakeTelegramClient()
            cfg = BotConfig(
                telegram_bot_token="fake:token",
                telegram_allowed_chat_ids=["1001"],
            )
            bot = TelegramResearchBot(
                config=cfg,
                telegram=tg,
                state=state,
                output_dir=Path(tmpdir) / "out",
                collector_fn=fake_collector,
            )

            # Unauthorized user rejected
            bot.handle_update({"message": {"chat": {"id": 9999}, "text": "/search AI"}})
            self.assertIn("chưa được cấp quyền", tg.messages[-1][1])

            # Authorized /fb search sends summary + CSV + JSON
            bot.handle_update({"message": {"chat": {"id": 1001}, "text": "/fb AI Agent"}})
            self.assertEqual(len(tg.documents), 2)
            self.assertTrue(tg.documents[0][1].name.endswith(".csv"))
            self.assertTrue(tg.documents[1][1].name.endswith(".json"))

            # Watch + first /scan delivers 1 fresh post; second /scan sees 0 new
            bot.handle_update({"message": {"chat": {"id": 1001}, "text": "/watch AI Agent"}})
            self.assertEqual(state.get_watchlist("1001"), ["AI Agent"])

            bot.handle_update({"message": {"chat": {"id": 1001}, "text": "/scan"}})
            self.assertEqual(len(tg.documents), 4)

            bot.handle_update({"message": {"chat": {"id": 1001}, "text": "/scan"}})
            self.assertEqual(len(tg.documents), 4)
            self.assertIn("chưa có bài viết mới", tg.messages[-1][1])


if __name__ == "__main__":
    unittest.main()
