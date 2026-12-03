from __future__ import annotations

import html
import json
import mimetypes
import urllib.error
import urllib.request
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from .http_client import HttpClient, HttpError
from .models import ResearchPost

TELEGRAM_API_BASE = "https://api.telegram.org"


class TelegramClient:
    """Minimal stdlib Telegram Bot API client (sendMessage, sendDocument, getUpdates)."""

    def __init__(
        self,
        bot_token: str,
        http: HttpClient | None = None,
        timeout: int = 35,
    ) -> None:
        if not bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN is required.")
        self.bot_token = bot_token
        self.http = http or HttpClient(timeout=timeout, max_retries=1)
        self.timeout = timeout

    def _endpoint(self, method: str) -> str:
        return f"{TELEGRAM_API_BASE}/bot{self.bot_token}/{method}"

    def get_me(self) -> dict[str, Any]:
        resp = self.http.request_json(self._endpoint("getMe"))
        return resp.get("result", {})

    def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int = 25,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset
        resp = self.http.request_json(self._endpoint("getUpdates"), params=params)
        if not resp.get("ok"):
            raise HttpError(f"Telegram getUpdates failed: {resp}")
        return resp.get("result", [])

    def send_message(
        self,
        chat_id: str | int,
        text: str,
        *,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        chunks = split_telegram_message(text, max_len=4000)
        last_resp: dict[str, Any] = {}
        for chunk in chunks:
            payload = {
                "chat_id": str(chat_id),
                "text": chunk,
                "parse_mode": parse_mode,
                "disable_web_page_preview": disable_web_page_preview,
            }
            last_resp = self.http.request_json(
                self._endpoint("sendMessage"),
                method="POST",
                json_body=payload,
            )
        return last_resp

    def send_document(
        self,
        chat_id: str | int,
        file_path: str | Path,
        *,
        caption: str = "",
    ) -> dict[str, Any]:
        """Upload a local file to Telegram using multipart/form-data (stdlib only)."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        boundary = f"----ResearchBotBoundary{uuid.uuid4().hex}"
        body = _build_multipart_body(
            boundary=boundary,
            fields={"chat_id": str(chat_id), **({"caption": caption[:1024]} if caption else {})},
            file_field="document",
            file_path=path,
        )
        req = urllib.request.Request(
            self._endpoint("sendDocument"),
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": self.http.user_agent,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            raise HttpError(
                f"Telegram sendDocument HTTP {exc.code}: {err_body}",
                status_code=exc.code,
            ) from exc


def format_posts_for_telegram(
    posts: list[ResearchPost],
    *,
    queries: list[str],
    max_items: int = 10,
) -> str:
    """Format collected posts into a clean HTML Telegram summary."""
    query_str = ", ".join(html.escape(q) for q in queries)
    if not posts:
        return f"<b>Kết quả nghiên cứu</b> ({query_str})\nKhông tìm thấy bài viết mới nào."

    counts = Counter(p.platform for p in posts)
    stats = " | ".join(f"{plat}: {cnt}" for plat, cnt in sorted(counts.items()))
    lines = [
        f"<b>Kết quả nghiên cứu</b> — <code>{query_str}</code>",
        f"Tổng: <b>{len(posts)}</b> bài ({html.escape(stats)})",
        "",
    ]

    for idx, post in enumerate(posts[:max_items], start=1):
        title = html.escape((post.title or "(Không tiêu đề)")[:120])
        snippet = html.escape((post.content or "")[:160])
        url = html.escape(post.url or "")
        meta_parts = [post.platform.upper()]
        if post.author:
            meta_parts.append(html.escape(post.author))
        if post.likes is not None:
            meta_parts.append(f"👍 {post.likes}")
        meta = " · ".join(meta_parts)

        if url:
            lines.append(f"{idx}. [{meta}] <a href=\"{url}\">{title}</a>")
        else:
            lines.append(f"{idx}. [{meta}] <b>{title}</b>")
        if snippet and snippet != title:
            lines.append(f"   <i>{snippet}</i>")

    if len(posts) > max_items:
        lines.append(
            f"\n...và còn <b>{len(posts) - max_items}</b> bài nữa (xem chi tiết trong file CSV/JSON đính kèm)."
        )

    return "\n".join(lines)


def split_telegram_message(text: str, max_len: int = 4000) -> list[str]:
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if current_len + len(line) > max_len and current:
            chunks.append("".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += len(line)
    if current:
        chunks.append("".join(current))
    return chunks


def _build_multipart_body(
    *,
    boundary: str,
    fields: dict[str, str],
    file_field: str,
    file_path: Path,
) -> bytes:
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        )
        parts.append(f"{value}\r\n".encode("utf-8"))

    mime_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    parts.append(f"--{boundary}\r\n".encode("utf-8"))
    parts.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; '
            f'filename="{file_path.name}"\r\n'
        ).encode("utf-8")
    )
    parts.append(f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8"))
    parts.append(file_path.read_bytes())
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts)
