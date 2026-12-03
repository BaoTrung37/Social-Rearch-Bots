from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from ..models import ResearchPost
from .base import BaseBot

logger = logging.getLogger(__name__)


class LinkedInBot(BaseBot):
    """Collects public LinkedIn posts & Pulse articles via LinkedIn REST API
    (when LINKEDIN_ACCESS_TOKEN + linkedin_author_urns are configured) and/or
    Search API (`site:linkedin.com/posts OR site:linkedin.com/pulse`)."""

    platform = "linkedin"

    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        posts: list[ResearchPost] = []

        if self.config.linkedin_access_token and self.config.linkedin_author_urns:
            posts.extend(self._collect_via_linkedin_api(query, limit, since))

        remaining = max(0, limit - len(posts))
        if remaining > 0:
            posts.extend(self._collect_via_search(query, remaining, since))

        return posts[:limit]

    def _collect_via_linkedin_api(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        results: list[ResearchPost] = []
        keywords = [w.lower() for w in query.split() if w.strip()]

        for author_urn in self.config.linkedin_author_urns:
            if len(results) >= limit:
                break
            try:
                data = self.http.request_json(
                    "https://api.linkedin.com/rest/posts",
                    params={
                        "author": author_urn,
                        "q": "author",
                        "count": min(limit, 50),
                    },
                    headers={
                        "Authorization": f"Bearer {self.config.linkedin_access_token}",
                        "Linkedin-Version": "202405",
                        "X-Restli-Protocol-Version": "2.0.0",
                    },
                )
            except Exception as exc:
                logger.warning("LinkedIn REST API failed for %s: %s", author_urn, exc)
                continue

            for item in data.get("elements", []):
                commentary = (item.get("commentary") or "").strip()
                if keywords and not all(k in commentary.lower() for k in keywords):
                    continue

                pub_ms = item.get("publishedAt") or item.get("createdAt")
                published = (
                    datetime.fromtimestamp(pub_ms / 1000, tz=timezone.utc).isoformat()
                    if isinstance(pub_ms, (int, float))
                    else ""
                )
                if since and published and published[:10] < since[:10]:
                    continue

                post_urn = item.get("id", "")
                url = (
                    f"https://www.linkedin.com/feed/update/{post_urn}"
                    if post_urn
                    else ""
                )
                title = (
                    commentary.splitlines()[0][:120]
                    if commentary
                    else f"LinkedIn Post {post_urn}"
                )
                results.append(
                    ResearchPost(
                        platform=self.platform,
                        source_method="linkedin_api",
                        query=query,
                        title=title,
                        content=commentary,
                        url=url,
                        author=item.get("author", author_urn),
                        published_at=published,
                        extra={"post_urn": post_urn},
                    )
                )
        return results[:limit]

    def _collect_via_search(
        self,
        query: str,
        limit: int,
        since: str | None,
    ) -> list[ResearchPost]:
        search_q = f'(site:linkedin.com/posts OR site:linkedin.com/pulse) "{query}"'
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
                    author=self._extract_author_from_url(hit.url),
                    published_at=hit.published_at,
                )
            )
        return posts

    @staticmethod
    def _extract_author_from_url(url: str) -> str:
        # e.g. linkedin.com/posts/nguyenvana_topic-activity-1234
        m_post = re.search(r"linkedin\.com/posts/([^_/?#]+)", url, re.IGNORECASE)
        if m_post:
            return m_post.group(1)
        m_profile = re.search(
            r"linkedin\.com/(?:in|company)/([^/?#]+)", url, re.IGNORECASE
        )
        if m_profile:
            return m_profile.group(1)
        return ""
