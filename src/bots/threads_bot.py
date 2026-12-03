from __future__ import annotations

import logging
import re

from ..models import ResearchPost
from .base import BaseBot

logger = logging.getLogger(__name__)


class ThreadsBot(BaseBot):
    """Collects public Threads posts via official Meta Threads Keyword Search API
    (if THREADS_ACCESS_TOKEN is configured) and/or Search API (`site:threads.net OR site:threads.com`)."""

    platform = "threads"

    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        posts: list[ResearchPost] = []

        # 1) Official Meta Threads API (keyword_search)
        if self.config.threads_access_token:
            posts.extend(self._collect_via_threads_api(query, limit, since))

        # 2) Search API fallback / augmentation
        remaining = max(0, limit - len(posts))
        if remaining > 0:
            posts.extend(self._collect_via_search(query, remaining, since))

        return posts[:limit]

    def _collect_via_threads_api(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        params: dict[str, object] = {
            "q": query,
            "search_type": "TOP",
            "fields": "id,text,username,permalink,timestamp,media_type",
            "limit": min(limit, 50),
            "access_token": self.config.threads_access_token,
        }
        if since:
            params["since"] = since

        try:
            data = self.http.request_json(
                "https://graph.threads.net/v1.0/keyword_search",
                params=params,
            )
        except Exception as exc:
            logger.warning("Threads API keyword_search failed: %s", exc)
            return []

        results: list[ResearchPost] = []
        for item in data.get("data", [])[:limit]:
            text = (item.get("text") or "").strip()
            title = text.splitlines()[0][:120] if text else f"Thread {item.get('id', '')}"
            results.append(
                ResearchPost(
                    platform=self.platform,
                    source_method="threads_api",
                    query=query,
                    title=title,
                    content=text,
                    url=item.get("permalink", ""),
                    author=f"@{item['username']}" if item.get("username") else "",
                    published_at=item.get("timestamp", ""),
                    extra={
                        "thread_id": item.get("id", ""),
                        "media_type": item.get("media_type", ""),
                    },
                )
            )
        return results

    def _collect_via_search(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        search_q = f'(site:threads.net OR site:threads.com) "{query}"'
        if since:
            search_q += f" after:{since}"
        hits = self.search_provider.search(search_q, limit=limit)
        posts: list[ResearchPost] = []
        for hit in hits:
            posts.append(
                ResearchPost(
                    platform=self.platform,
                    source_method=hit.provider,
                    query=query,
                    title=hit.title,
                    content=hit.snippet,
                    url=hit.url,
                    author=self._extract_handle(hit.url),
                    published_at=hit.published_at,
                )
            )
        return posts

    @staticmethod
    def _extract_handle(url: str) -> str:
        match = re.search(r"threads\.(?:net|com)/(@[^/?#]+)", url, re.IGNORECASE)
        return match.group(1) if match else ""
