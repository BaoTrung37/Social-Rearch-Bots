from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def load_env_file(env_path: str | Path = ".env") -> None:
    """Load key=value pairs from .env without requiring third-party packages."""
    path = Path(env_path)
    if not path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(path)
        return
    except ImportError:
        pass

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class BotConfig:
    """Runtime credentials and research parameters."""

    # Search APIs
    serper_api_key: str = ""
    google_cse_api_key: str = ""
    google_cse_cx: str = ""

    # Official Social APIs
    meta_access_token: str = ""
    threads_access_token: str = ""
    linkedin_access_token: str = ""
    x_bearer_token: str = ""

    # Telegram Bot
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_allowed_chat_ids: list[str] = field(default_factory=list)

    # Optional targets
    facebook_page_ids: list[str] = field(default_factory=list)
    linkedin_author_urns: list[str] = field(default_factory=list)
    subreddits: list[str] = field(default_factory=list)
    rss_feeds: list[str] = field(default_factory=list)

    # Behavior
    search_provider: str = "auto"  # auto | serper | google_cse | duckduckgo
    language: str = "vi"
    country: str = "VN"
    max_results_per_platform: int = 20
    timeout_seconds: int = 15

    @classmethod
    def from_env(cls, overrides: dict[str, Any] | None = None) -> "BotConfig":
        load_env_file()
        cfg = cls(
            serper_api_key=os.getenv("SERPER_API_KEY", "").strip(),
            google_cse_api_key=os.getenv("GOOGLE_CSE_API_KEY", "").strip(),
            google_cse_cx=os.getenv("GOOGLE_CSE_CX", "").strip(),
            meta_access_token=os.getenv("META_ACCESS_TOKEN", "").strip(),
            threads_access_token=os.getenv("THREADS_ACCESS_TOKEN", "").strip(),
            linkedin_access_token=os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip(),
            x_bearer_token=os.getenv("X_BEARER_TOKEN", "").strip(),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            telegram_allowed_chat_ids=[
                x.strip()
                for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",")
                if x.strip()
            ],
            search_provider=os.getenv("SEARCH_PROVIDER", "auto").strip() or "auto",
            language=os.getenv("RESEARCH_LANG", "vi").strip() or "vi",
            country=os.getenv("RESEARCH_COUNTRY", "VN").strip() or "VN",
        )
        if overrides:
            for k, v in overrides.items():
                if hasattr(cfg, k) and v is not None:
                    setattr(cfg, k, v)
        return cfg

    @classmethod
    def from_json_file(cls, path: str | Path) -> tuple["BotConfig", dict[str, Any]]:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        cfg = cls.from_env(raw.get("settings", {}))
        return cfg, raw
