from __future__ import annotations

import logging
import re

from ..models import ResearchPost
from .base import BaseBot

logger = logging.getLogger(__name__)


class XBot(BaseBot):
    """Collects public X (Twitter) posts via X API v2 Recent Search (if X_BEARER_TOKEN is set)
    and/or Search API (`site:x.com OR site:twitter.com`)."""

    platform = "x"

    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        posts: list[ResearchPost] = []

        if self.config.x_bearer_token:
            posts.extend(self._collect_via_x_api(query, limit, since))

        remaining = max(0, limit - len(posts))
        if remaining > 0:
            posts.extend(self._collect_via_search(query, remaining, since))

        return posts[:limit]

    def _collect_via_x_api(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        params: dict[str, object] = {
            "query": f"{query} -is:retweet",
            "max_results": max(10, min(limit, 100)),
            "tweet.fields": "created_at,author_id,public_metrics,lang",
            "expansions": "author_id",
            "user.fields": "username,name",
        }
        if since:
            params["start_time"] = f"{since}T00:00:00Z" if len(since) == 10 else since

        try:
            data = self.http.request_json(
                "https://api.twitter.com/2/tweets/search/recent",
                params=params,
                headers={"Authorization": f"Bearer {self.config.x_bearer_token}"},
            )
        except Exception as exc:
            logger.warning("X API v2 search failed: %s", exc)
            return []

        users = {
            u["id"]: u.get("username", "")
            for u in data.get("includes", {}).get("users", [])
            if "id" in u
        }

        results: list[ResearchPost] = []
        for tweet in data.get("data", [])[:limit]:
            text = (tweet.get("text") or "").strip()
            author_id = tweet.get("author_id", "")
            username = users.get(author_id, author_id)
            metrics = tweet.get("public_metrics", {})
            tweet_id = tweet.get("id", "")
            url = (
                f"https://x.com/{username}/status/{tweet_id}"
                if username and tweet_id
                else ""
            )
            results.append(
                ResearchPost(
                    platform=self.platform,
                    source_method="x_api_v2",
                    query=query,
                    title=text.splitlines()[0][:120] if text else f"Tweet {tweet_id}",
                    content=text,
                    url=url,
                    author=f"@{username}" if username else "",
                    published_at=tweet.get("created_at", ""),
                    likes=metrics.get("like_count"),
                    comments=metrics.get("reply_count"),
                    shares=metrics.get("retweet_count"),
                    extra={"tweet_id": tweet_id, "lang": tweet.get("lang", "")},
                )
            )
        return results

    def _collect_via_search(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        search_q = f'(site:x.com OR site:twitter.com) "{query}"'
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
        match = re.search(r"(?:x|twitter)\.com/([^/?#]+)", url, re.IGNORECASE)
        if not match:
            return ""
        handle = match.group(1)
        if handle.lower() in {"search", "hashtag", "explore", "i", "home"}:
            return ""
        return f"@{handle}"
