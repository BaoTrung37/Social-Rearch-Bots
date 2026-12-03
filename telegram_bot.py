#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import logging
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from run import run_collection
from src.config import BotConfig
from src.exporters import export_csv, export_json, normalize_url
from src.models import ResearchPost
from src.telegram_client import TelegramClient, format_posts_for_telegram

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("telegram-research-bot")

ALL_PLATFORMS = ["facebook", "threads", "linkedin", "x", "reddit", "rss"]

HELP_TEXT = """<b>Social Research Bot — Hướng dẫn lệnh</b>

<b>Tìm kiếm tức thì (trả tóm tắt + file CSV/JSON):</b>
• <code>/search &lt;từ khóa&gt;</code> (hoặc <code>/tim</code>) — Tìm trên tất cả nền tảng
• <code>/fb &lt;từ khóa&gt;</code> — Tìm trên Facebook
• <code>/threads &lt;từ khóa&gt;</code> — Tìm trên Threads
• <code>/li &lt;từ khóa&gt;</code> (hoặc <code>/linkedin</code>) — Tìm trên LinkedIn
• <code>/x &lt;từ khóa&gt;</code> — Tìm trên X (Twitter)
• <code>/reddit &lt;từ khóa&gt;</code> — Tìm trên Reddit
• <code>/rss &lt;từ khóa&gt;</code> — Tìm trên Google News &amp; RSS

<b>Theo dõi từ khóa tự động (chỉ báo bài mới):</b>
• <code>/watch &lt;từ khóa&gt;</code> — Thêm từ khóa theo dõi
• <code>/unwatch &lt;từ khóa&gt;</code> — Xóa từ khóa theo dõi
• <code>/watchlist</code> — Xem danh sách đang theo dõi
• <code>/scan</code> — Quét ngay danh sách đang theo dõi
"""


class BotStateStore:
    """Thread-safe JSON persistence for per-chat watchlists and seen URLs."""

    def __init__(self, path: str | Path = "data/telegram_state.json") -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {"watchlists": {}, "seen_urls": {}}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                self._data["watchlists"] = loaded.get("watchlists", {})
                self._data["seen_urls"] = loaded.get("seen_urls", {})
            except Exception as exc:
                logger.warning("Failed to load state %s: %s", self.path, exc)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add_watch(self, chat_id: str, query: str) -> list[str]:
        with self._lock:
            items: list[str] = self._data["watchlists"].setdefault(chat_id, [])
            if query not in items:
                items.append(query)
                self._save()
            return list(items)

    def remove_watch(self, chat_id: str, query: str) -> bool:
        with self._lock:
            items: list[str] = self._data["watchlists"].get(chat_id, [])
            if query in items:
                items.remove(query)
                self._save()
                return True
            return False

    def get_watchlist(self, chat_id: str) -> list[str]:
        with self._lock:
            return list(self._data["watchlists"].get(chat_id, []))

    def all_watchlists(self) -> dict[str, list[str]]:
        with self._lock:
            return {k: list(v) for k, v in self._data["watchlists"].items() if v}

    def filter_unseen_and_mark(
        self, chat_id: str, posts: list[ResearchPost]
    ) -> list[ResearchPost]:
        with self._lock:
            seen_list: list[str] = self._data["seen_urls"].setdefault(chat_id, [])
            seen_set = set(seen_list)
            fresh: list[ResearchPost] = []
            for post in posts:
                key = normalize_url(post.url) or f"{post.platform}:{post.title.lower()}"
                if key not in seen_set:
                    seen_set.add(key)
                    seen_list.append(key)
                    fresh.append(post)
            # Keep seen list bounded to last 5000 entries per chat
            if len(seen_list) > 5000:
                self._data["seen_urls"][chat_id] = seen_list[-5000:]
            if fresh:
                self._save()
            return fresh


class TelegramResearchBot:
    """Interactive Telegram bot orchestrating multi-platform research collectors."""

    def __init__(
        self,
        *,
        config: BotConfig,
        telegram: TelegramClient,
        state: BotStateStore | None = None,
        output_dir: str | Path = "output/telegram",
        default_limit: int = 10,
        collector_fn: Callable[..., list[ResearchPost]] = run_collection,
    ) -> None:
        self.config = config
        self.telegram = telegram
        self.state = state or BotStateStore()
        self.output_dir = Path(output_dir)
        self.default_limit = default_limit
        self.collector_fn = collector_fn

    def is_authorized(self, chat_id: str) -> bool:
        allowed = self.config.telegram_allowed_chat_ids
        if not allowed:
            return True
        return str(chat_id) in allowed

    def handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message") or update.get("edited_message")
        if not message:
            return
        chat = message.get("chat", {})
        chat_id = str(chat.get("id", ""))
        text = (message.get("text") or "").strip()
        if not chat_id or not text:
            return

        if not self.is_authorized(chat_id):
            logger.warning("Unauthorized chat_id=%s ignored.", chat_id)
            self.telegram.send_message(
                chat_id,
                f"Chat ID <code>{html.escape(chat_id)}</code> chưa được cấp quyền. "
                "Thêm ID này vào <code>TELEGRAM_ALLOWED_CHAT_IDS</code> trong .env.",
            )
            return

        cmd, arg = _parse_command(text)
        if cmd in ("/start", "/help"):
            self.telegram.send_message(chat_id, HELP_TEXT)
            return
        if cmd == "/id":
            self.telegram.send_message(chat_id, f"Chat ID của bạn: <code>{chat_id}</code>")
            return

        platform_commands = {
            "/search": ALL_PLATFORMS,
            "/tim": ALL_PLATFORMS,
            "/fb": ["facebook"],
            "/facebook": ["facebook"],
            "/threads": ["threads"],
            "/li": ["linkedin"],
            "/linkedin": ["linkedin"],
            "/x": ["x"],
            "/twitter": ["x"],
            "/reddit": ["reddit"],
            "/rss": ["rss"],
        }
        if cmd in platform_commands:
            if not arg:
                self.telegram.send_message(
                    chat_id, f"Vui lòng nhập từ khóa. Ví dụ: <code>{cmd} AI Agent</code>"
                )
                return
            self._run_search_and_reply(chat_id, [arg], platform_commands[cmd])
            return

        if cmd == "/watch":
            if not arg:
                self.telegram.send_message(
                    chat_id, "Ví dụ: <code>/watch AI Agent 2026</code>"
                )
                return
            items = self.state.add_watch(chat_id, arg)
            self.telegram.send_message(
                chat_id,
                f"Đã thêm <code>{html.escape(arg)}</code> vào watchlist ({len(items)} từ khóa).",
            )
            return

        if cmd == "/unwatch":
            if not arg:
                self.telegram.send_message(
                    chat_id, "Ví dụ: <code>/unwatch AI Agent 2026</code>"
                )
                return
            removed = self.state.remove_watch(chat_id, arg)
            msg = (
                f"Đã xóa <code>{html.escape(arg)}</code> khỏi watchlist."
                if removed
                else f"Không tìm thấy <code>{html.escape(arg)}</code> trong watchlist."
            )
            self.telegram.send_message(chat_id, msg)
            return

        if cmd == "/watchlist":
            items = self.state.get_watchlist(chat_id)
            if not items:
                self.telegram.send_message(
                    chat_id,
                    "Watchlist đang trống. Dùng <code>/watch &lt;từ khóa&gt;</code> để thêm.",
                )
            else:
                listing = "\n".join(f"• <code>{html.escape(q)}</code>" for q in items)
                self.telegram.send_message(
                    chat_id, f"<b>Danh sách đang theo dõi:</b>\n{listing}"
                )
            return

        if cmd == "/scan":
            self.scan_watchlist_for_chat(chat_id, notify_if_empty=True)
            return

        self.telegram.send_message(
            chat_id, "Lệnh không hợp lệ. Gửi <code>/help</code> để xem danh sách lệnh."
        )

    def _run_search_and_reply(
        self,
        chat_id: str,
        queries: list[str],
        platforms: list[str],
    ) -> list[ResearchPost]:
        self.telegram.send_message(
            chat_id,
            f"Đang tìm <code>{html.escape(', '.join(queries))}</code> "
            f"trên <b>{', '.join(platforms)}</b>...",
        )
        posts = self.collector_fn(
            queries=queries,
            platforms=platforms,
            config=self.config,
            limit=self.default_limit,
        )
        self._deliver_results(chat_id, queries, posts)
        return posts

    def scan_watchlist_for_chat(
        self,
        chat_id: str,
        *,
        notify_if_empty: bool = False,
    ) -> list[ResearchPost]:
        queries = self.state.get_watchlist(chat_id)
        if not queries:
            if notify_if_empty:
                self.telegram.send_message(chat_id, "Watchlist đang trống.")
            return []

        posts = self.collector_fn(
            queries=queries,
            platforms=ALL_PLATFORMS,
            config=self.config,
            limit=self.default_limit,
        )
        fresh = self.state.filter_unseen_and_mark(chat_id, posts)
        if fresh:
            self._deliver_results(chat_id, queries, fresh)
        elif notify_if_empty:
            self.telegram.send_message(
                chat_id,
                f"Đã quét {len(queries)} từ khóa watchlist — chưa có bài viết mới.",
            )
        return fresh

    def _deliver_results(
        self,
        chat_id: str,
        queries: list[str],
        posts: list[ResearchPost],
    ) -> None:
        summary = format_posts_for_telegram(posts, queries=queries, max_items=10)
        self.telegram.send_message(chat_id, summary)
        if not posts:
            return

        slug = _safe_slug(queries[0])
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = export_csv(posts, self.output_dir / f"{slug}_{ts}.csv")
        json_path = export_json(
            posts, self.output_dir / f"{slug}_{ts}.json", queries=queries
        )
        self.telegram.send_document(chat_id, csv_path, caption=f"CSV ({len(posts)} bài)")
        self.telegram.send_document(chat_id, json_path, caption=f"JSON ({len(posts)} bài)")

    def run_polling(self, watch_interval_minutes: int = 60) -> None:
        me = self.telegram.get_me()
        logger.info("Telegram bot started: @%s", me.get("username", "unknown"))

        stop_event = threading.Event()
        if watch_interval_minutes > 0:
            thread = threading.Thread(
                target=self._watch_loop,
                args=(watch_interval_minutes, stop_event),
                daemon=True,
            )
            thread.start()
            logger.info("Auto-watch enabled every %d minutes.", watch_interval_minutes)

        offset: int | None = None
        try:
            while True:
                try:
                    updates = self.telegram.get_updates(offset=offset, timeout=25)
                    for upd in updates:
                        offset = upd["update_id"] + 1
                        try:
                            self.handle_update(upd)
                        except Exception as exc:
                            logger.exception("Error handling update: %s", exc)
                except Exception as exc:
                    logger.warning("Polling error: %s — retrying in 3s", exc)
                    time.sleep(3)
        except KeyboardInterrupt:
            logger.info("Stopping Telegram bot...")
            stop_event.set()

    def _watch_loop(self, interval_minutes: int, stop_event: threading.Event) -> None:
        interval_sec = max(60, interval_minutes * 60)
        while not stop_event.wait(interval_sec):
            for chat_id in list(self.state.all_watchlists().keys()):
                try:
                    logger.info("Running scheduled watchlist scan for chat_id=%s", chat_id)
                    self.scan_watchlist_for_chat(chat_id, notify_if_empty=False)
                except Exception as exc:
                    logger.error("Scheduled scan failed for %s: %s", chat_id, exc)


def _parse_command(text: str) -> tuple[str, str]:
    parts = text.split(None, 1)
    cmd = parts[0].split("@", 1)[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    return cmd, arg


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip())[:32].strip("_")
    return slug or "research"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run interactive Telegram bot for social research collection."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Max posts per platform per query (default: 10).",
    )
    parser.add_argument(
        "--watch-interval",
        type=int,
        default=60,
        help="Minutes between automatic watchlist scans (0 to disable, default: 60).",
    )
    parser.add_argument(
        "--out-dir",
        default="output/telegram",
        help="Directory for exported files sent to Telegram.",
    )
    args = parser.parse_args(argv)

    config = BotConfig.from_env()
    if not config.telegram_bot_token:
        print(
            "Error: TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env and add your token from @BotFather.",
            file=sys.stderr,
        )
        return 1

    tg = TelegramClient(config.telegram_bot_token)
    bot = TelegramResearchBot(
        config=config,
        telegram=tg,
        output_dir=args.out_dir,
        default_limit=args.limit,
    )
    bot.run_polling(watch_interval_minutes=args.watch_interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
