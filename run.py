#!/usr/bin/env python3
from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from src.bots import BOT_REGISTRY
from src.config import BotConfig
from src.exporters import deduplicate_posts, export_csv, export_json
from src.http_client import HttpClient
from src.models import ResearchPost
from src.search_providers import SearchProvider
from src.telegram_client import TelegramClient, format_posts_for_telegram

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("research-bots")


def run_collection(
    *,
    queries: list[str],
    platforms: list[str],
    config: BotConfig,
    limit: int = 20,
    since: str | None = None,
    max_workers: int = 4,
) -> list[ResearchPost]:
    http = HttpClient(timeout=config.timeout_seconds)
    search_provider = SearchProvider(config=config, http=http)

    tasks: list[tuple[str, str]] = []
    for platform in platforms:
        if platform not in BOT_REGISTRY:
            logger.warning("Unknown platform skipped: %s", platform)
            continue
        for q in queries:
            tasks.append((platform, q))

    all_posts: list[ResearchPost] = []

    def _run_one(platform: str, query: str) -> tuple[str, str, list[ResearchPost]]:
        bot_cls = BOT_REGISTRY[platform]
        bot = bot_cls(config=config, http=http, search_provider=search_provider)
        return platform, query, bot.collect(query=query, limit=limit, since=since)

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futures = {
            pool.submit(_run_one, platform, query): (platform, query)
            for platform, query in tasks
        }
        for future in as_completed(futures):
            platform, query = futures[future]
            try:
                _, _, posts = future.result()
                logger.info(
                    "[%s] query=%r -> %d posts", platform, query, len(posts)
                )
                all_posts.extend(posts)
            except Exception as exc:
                logger.error("[%s] query=%r failed: %s", platform, query, exc)

    return deduplicate_posts(all_posts)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Multi-platform research bot collector (Facebook, Threads, X, Reddit, RSS)."
    )
    parser.add_argument(
        "-q",
        "--query",
        action="append",
        help="Search keyword/topic (repeatable: -q 'AI agent' -q 'Locket').",
    )
    parser.add_argument(
        "-p",
        "--platforms",
        default="facebook,threads,linkedin,x,reddit,rss",
        help="Comma-separated platforms: facebook,threads,linkedin,x,reddit,rss",
    )
    parser.add_argument(
        "-c",
        "--config",
        help="Path to JSON campaign config file (e.g. config.example.json).",
    )
    parser.add_argument(
        "-l",
        "--limit",
        type=int,
        default=20,
        help="Max posts per platform per query (default: 20).",
    )
    parser.add_argument(
        "--since",
        help="Filter posts after date YYYY-MM-DD (e.g. 2026-01-01).",
    )
    parser.add_argument(
        "--provider",
        choices=["auto", "serper", "google_cse", "duckduckgo"],
        help="Override search provider.",
    )
    parser.add_argument(
        "-o",
        "--out-dir",
        default="output",
        help="Output directory for CSV/JSON files (default: output).",
    )
    parser.add_argument(
        "--format",
        choices=["both", "csv", "json"],
        default="both",
        help="Export format (default: both).",
    )
    parser.add_argument(
        "--prefix",
        help="Output filename prefix (default: research_YYYYMMDD_HHMMSS).",
    )
    parser.add_argument(
        "--notify-telegram",
        action="store_true",
        help="Send summary + exported CSV/JSON files to Telegram (requires TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    queries: list[str] = list(args.query or [])
    platforms: list[str] = [
        p.strip().lower() for p in args.platforms.split(",") if p.strip()
    ]
    limit = args.limit
    since = args.since

    if args.config:
        config, raw = BotConfig.from_json_file(args.config)
        if not queries:
            queries = list(raw.get("queries", []))
        if raw.get("platforms"):
            platforms = [p.strip().lower() for p in raw["platforms"] if p.strip()]
        if "limit" in raw and args.limit == 20:
            limit = int(raw["limit"])
        if not since and raw.get("since"):
            since = str(raw["since"])
    else:
        config = BotConfig.from_env()

    if args.provider:
        config.search_provider = args.provider

    if not queries:
        parser.error("Provide at least one --query or a --config file with queries.")

    logger.info(
        "Starting collection | platforms=%s | queries=%s | search_provider=%s",
        platforms,
        queries,
        SearchProvider(config, HttpClient()).resolve_provider(),
    )

    posts = run_collection(
        queries=queries,
        platforms=platforms,
        config=config,
        limit=limit,
        since=since,
    )

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix = args.prefix or f"research_{timestamp}"
    out_dir = Path(args.out_dir)

    exported: list[Path] = []
    if args.format in ("both", "csv"):
        exported.append(export_csv(posts, out_dir / f"{prefix}.csv"))
    if args.format in ("both", "json"):
        exported.append(export_json(posts, out_dir / f"{prefix}.json", queries=queries))

    counts = Counter(p.platform for p in posts)
    print("\n=== Collection Summary ===")
    print(f"Total unique posts: {len(posts)}")
    for plat, count in sorted(counts.items()):
        print(f"  - {plat}: {count}")
    for path in exported:
        print(f"Saved: {path.resolve()}")

    if args.notify_telegram:
        if not config.telegram_bot_token or not config.telegram_chat_id:
            logger.error(
                "Cannot notify Telegram: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env"
            )
            return 1
        tg = TelegramClient(config.telegram_bot_token)
        tg.send_message(
            config.telegram_chat_id,
            format_posts_for_telegram(posts, queries=queries, max_items=10),
        )
        for path in exported:
            tg.send_document(
                config.telegram_chat_id,
                path,
                caption=f"{path.name} ({len(posts)} bài)",
            )
        logger.info("Sent results to Telegram chat_id=%s", config.telegram_chat_id)

    return 0


if __name__ == "__main__":
    sys.exit(main())
