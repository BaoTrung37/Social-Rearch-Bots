from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class ResearchPost:
    """Normalized representation of a post/article collected from any platform."""

    platform: str
    source_method: str  # e.g., "meta_graph_api", "threads_api", "serper", "google_cse", "duckduckgo", "reddit_json", "rss"
    query: str
    title: str
    content: str
    url: str
    author: str = ""
    published_at: str = ""
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    collected_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_flat_dict(self) -> dict[str, Any]:
        """Flatten structure for clean CSV export."""
        return {
            "platform": self.platform,
            "source_method": self.source_method,
            "query": self.query,
            "title": self.title,
            "content": self.content,
            "url": self.url,
            "author": self.author,
            "published_at": self.published_at,
            "likes": "" if self.likes is None else self.likes,
            "comments": "" if self.comments is None else self.comments,
            "shares": "" if self.shares is None else self.shares,
            "collected_at": self.collected_at,
        }
