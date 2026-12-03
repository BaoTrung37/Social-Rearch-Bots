from __future__ import annotations

import csv
import hashlib
import json
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .models import ResearchPost

TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "s",
    "t",
}


def normalize_url(url: str) -> str:
    """Normalize URL by stripping common tracking parameters and trailing slashes."""
    if not url:
        return ""
    parsed = urllib.parse.urlsplit(url.strip())
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    clean_query = urllib.parse.urlencode(query_pairs)
    clean_path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), clean_path, clean_query, "")
    )


def deduplicate_posts(posts: list[ResearchPost]) -> list[ResearchPost]:
    """Remove duplicate posts by normalized URL or content fingerprint."""
    seen: set[str] = set()
    unique: list[ResearchPost] = []
    for post in posts:
        norm_url = normalize_url(post.url)
        if norm_url:
            key = f"url:{norm_url}"
        else:
            raw = f"{post.platform}|{post.title.lower()}|{post.content[:200].lower()}"
            key = f"hash:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"
        if key not in seen:
            seen.add(key)
            unique.append(post)
    return unique


def export_csv(posts: list[ResearchPost], output_path: str | Path) -> Path:
    """Export posts to UTF-8-SIG CSV (opens cleanly in Excel with Vietnamese text)."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "platform",
        "source_method",
        "query",
        "title",
        "content",
        "url",
        "author",
        "published_at",
        "likes",
        "comments",
        "shares",
        "collected_at",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for post in posts:
            writer.writerow(post.to_flat_dict())
    return path


def export_json(
    posts: list[ResearchPost],
    output_path: str | Path,
    *,
    queries: list[str] | None = None,
) -> Path:
    """Export posts with summary metadata to JSON."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter(p.platform for p in posts)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "queries": queries or [],
        "total_posts": len(posts),
        "counts_by_platform": dict(counts),
        "posts": [p.to_dict() for p in posts],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
