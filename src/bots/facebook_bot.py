from __future__ import annotations

import logging
import re

from ..models import ResearchPost
from .base import BaseBot

logger = logging.getLogger(__name__)


class FacebookBot(BaseBot):
    """Collects public Facebook posts via Meta Graph API (when token + page IDs exist)
    and falls back/augments with Search API (`site:facebook.com`)."""

    platform = "facebook"

    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        posts: list[ResearchPost] = []

        # 1) Official Meta Graph API for configured public Page IDs
        if self.config.meta_access_token and self.config.facebook_page_ids:
            posts.extend(self._collect_via_graph_api(query, limit, since))

        # 2) Search API for broad public post discovery
        remaining = max(0, limit - len(posts))
        if remaining > 0:
            posts.extend(self._collect_via_search(query, remaining, since))

        return posts[:limit]

    def _collect_via_graph_api(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        results: list[ResearchPost] = []
        keywords = [w.lower() for w in query.split() if w.strip()]

        for page_id in self.config.facebook_page_ids:
            if len(results) >= limit:
                break
            params: dict[str, object] = {
                "fields": (
                    "id,message,created_time,permalink_url,"
                    "shares,reactions.summary(true),comments.summary(true)"
                ),
                "limit": min(limit, 50),
                "access_token": self.config.meta_access_token,
            }
            if since:
                params["since"] = since

            try:
                data = self.http.request_json(
                    f"https://graph.facebook.com/v21.0/{page_id}/posts",
                    params=params,
                )
            except Exception as exc:
                logger.warning("Facebook Graph API failed for page %s: %s", page_id, exc)
                continue

            for item in data.get("data", []):
                message = (item.get("message") or "").strip()
                if keywords and not all(k in message.lower() for k in keywords):
                    continue
                first_line = message.splitlines()[0][:120] if message else f"Post {item.get('id', '')}"
                results.append(
                    ResearchPost(
                        platform=self.platform,
                        source_method="meta_graph_api",
                        query=query,
                        title=first_line,
                        content=message,
                        url=item.get("permalink_url", ""),
                        author=page_id,
                        published_at=item.get("created_time", ""),
                        likes=item.get("reactions", {}).get("summary", {}).get("total_count"),
                        comments=item.get("comments", {}).get("summary", {}).get("total_count"),
                        shares=item.get("shares", {}).get("count"),
                        extra={"post_id": item.get("id", ""), "page_id": page_id},
                    )
                )
        return results[:limit]

    def _collect_via_search(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        search_q = f'site:facebook.com "{query}"'
        if since:
            search_q += f" after:{since}"
        hits = self.search_provider.search(search_q, limit=limit)
        posts: list[ResearchPost] = []
        for hit in hits:
            author = self._extract_author_from_url(hit.url)
            posts.append(
                ResearchPost(
                    platform=self.platform,
                    source_method=hit.provider,
                    query=query,
                    title=hit.title,
                    content=hit.snippet,
                    url=hit.url,
                    author=author,
                    published_at=hit.published_at,
                )
            )
        return posts

    @staticmethod
    def _extract_author_from_url(url: str) -> str:
        match = re.search(r"facebook\.com/([^/?#]+)", url, re.IGNORECASE)
        if not match:
            return ""
        segment = match.group(1)
        if segment.lower() in {"watch", "reel", "share", "groups", "story.php", "permalink.php", "photo"}:
            return ""
        return segment
