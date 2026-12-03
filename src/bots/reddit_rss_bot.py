from __future__ import annotations

import html
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from ..models import ResearchPost
from .base import BaseBot

logger = logging.getLogger(__name__)


class RedditBot(BaseBot):
    """Collects public Reddit posts using Reddit's public JSON search endpoints (no API key needed)."""

    platform = "reddit"

    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        posts: list[ResearchPost] = []
        subreddits = self.config.subreddits or [None]
        per_target = max(1, limit // len(subreddits))

        for sub in subreddits:
            if sub:
                url = f"https://www.reddit.com/r/{sub}/search.json"
                params: dict[str, object] = {
                    "q": query,
                    "restrict_sr": "1",
                    "sort": "relevance",
                    "limit": min(per_target, 100),
                }
            else:
                url = "https://www.reddit.com/search.json"
                params = {
                    "q": query,
                    "sort": "relevance",
                    "limit": min(limit, 100),
                }

            try:
                data = self.http.request_json(url, params=params)
            except Exception as exc:
                logger.warning("Reddit search failed (%s): %s", url, exc)
                continue

            for child in data.get("data", {}).get("children", []):
                item = child.get("data", {})
                created_utc = item.get("created_utc")
                published = (
                    datetime.fromtimestamp(created_utc, tz=timezone.utc).isoformat()
                    if created_utc
                    else ""
                )
                if since and published and published[:10] < since[:10]:
                    continue

                permalink = item.get("permalink", "")
                full_url = (
                    f"https://www.reddit.com{permalink}"
                    if permalink.startswith("/")
                    else item.get("url", "")
                )
                posts.append(
                    ResearchPost(
                        platform=self.platform,
                        source_method="reddit_json",
                        query=query,
                        title=(item.get("title") or "").strip(),
                        content=(item.get("selftext") or "").strip()[:2000],
                        url=full_url,
                        author=f"u/{item['author']}" if item.get("author") else "",
                        published_at=published,
                        likes=item.get("score"),
                        comments=item.get("num_comments"),
                        extra={"subreddit": item.get("subreddit", "")},
                    )
                )
        return posts[:limit]


class RssWebBot(BaseBot):
    """Collects articles from Google News RSS (free, no key) and any custom RSS/Atom feeds."""

    platform = "rss"

    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        posts: list[ResearchPost] = []

        # 1) Custom RSS/Atom feeds filtered by keyword
        for feed_url in self.config.rss_feeds:
            try:
                xml_text = self.http.request_text(feed_url)
                posts.extend(
                    self._parse_feed(
                        xml_text,
                        query=query,
                        source_method="rss_feed",
                        filter_by_query=True,
                        feed_url=feed_url,
                    )
                )
            except Exception as exc:
                logger.warning("RSS feed failed (%s): %s", feed_url, exc)

        # 2) Google News RSS search (no API key required)
        remaining = max(0, limit - len(posts))
        if remaining > 0:
            encoded_q = urllib.parse.quote_plus(query)
            hl = self.config.language or "vi"
            gl = (self.config.country or "VN").upper()
            gnews_url = (
                f"https://news.google.com/rss/search?q={encoded_q}"
                f"&hl={hl}&gl={gl}&ceid={gl}:{hl}"
            )
            try:
                xml_text = self.http.request_text(gnews_url)
                posts.extend(
                    self._parse_feed(
                        xml_text,
                        query=query,
                        source_method="google_news_rss",
                        filter_by_query=False,
                        feed_url=gnews_url,
                    )
                )
            except Exception as exc:
                logger.warning("Google News RSS failed: %s", exc)

        return posts[:limit]

    def _parse_feed(
        self,
        xml_text: str,
        *,
        query: str,
        source_method: str,
        filter_by_query: bool,
        feed_url: str,
    ) -> list[ResearchPost]:
        root = ET.fromstring(xml_text)
        keywords = [k.lower() for k in query.split() if k.strip()]
        posts: list[ResearchPost] = []

        # RSS 2.0 <item>
        for item in root.findall(".//item"):
            title = _clean_text(item.findtext("title") or "")
            desc = _clean_text(item.findtext("description") or "")
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            source_el = item.find("source")
            author = (
                _clean_text(source_el.text or "")
                if source_el is not None and source_el.text
                else _clean_text(item.findtext("author") or "")
            )
            if filter_by_query and keywords:
                haystack = f"{title} {desc}".lower()
                if not any(k in haystack for k in keywords):
                    continue
            posts.append(
                ResearchPost(
                    platform=self.platform,
                    source_method=source_method,
                    query=query,
                    title=title,
                    content=desc,
                    url=link,
                    author=author,
                    published_at=pub_date,
                    extra={"feed_url": feed_url},
                )
            )

        # Atom <entry>
        atom_ns = "{http://www.w3.org/2005/Atom}"
        for entry in root.findall(f".//{atom_ns}entry"):
            title = _clean_text(entry.findtext(f"{atom_ns}title") or "")
            summary = _clean_text(
                entry.findtext(f"{atom_ns}summary")
                or entry.findtext(f"{atom_ns}content")
                or ""
            )
            link_el = entry.find(f"{atom_ns}link")
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            published = (
                entry.findtext(f"{atom_ns}published")
                or entry.findtext(f"{atom_ns}updated")
                or ""
            ).strip()
            author = _clean_text(entry.findtext(f"{atom_ns}author/{atom_ns}name") or "")
            if filter_by_query and keywords:
                haystack = f"{title} {summary}".lower()
                if not any(k in haystack for k in keywords):
                    continue
            posts.append(
                ResearchPost(
                    platform=self.platform,
                    source_method=source_method,
                    query=query,
                    title=title,
                    content=summary,
                    url=link,
                    author=author,
                    published_at=published,
                    extra={"feed_url": feed_url},
                )
            )

        return posts


def _clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()
