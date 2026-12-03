from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

from .config import BotConfig
from .http_client import HttpClient


@dataclass
class SearchHit:
    title: str
    snippet: str
    url: str
    provider: str
    published_at: str = ""


class SearchProvider:
    """Unified search client supporting Serper, Google CSE, and DuckDuckGo."""

    def __init__(self, config: BotConfig, http: HttpClient) -> None:
        self.config = config
        self.http = http

    def resolve_provider(self) -> str:
        pref = self.config.search_provider.lower()
        if pref != "auto":
            return pref
        if self.config.serper_api_key:
            return "serper"
        if self.config.google_cse_api_key and self.config.google_cse_cx:
            return "google_cse"
        return "duckduckgo"

    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        provider = self.resolve_provider()
        if provider == "serper":
            return self._search_serper(query, limit)
        if provider == "google_cse":
            return self._search_google_cse(query, limit)
        if provider == "duckduckgo":
            return self._search_duckduckgo(query, limit)
        raise ValueError(f"Unsupported search provider: {provider}")

    def _search_serper(self, query: str, limit: int) -> list[SearchHit]:
        if not self.config.serper_api_key:
            raise RuntimeError("SERPER_API_KEY is required for serper provider.")
        payload: dict[str, Any] = {
            "q": query,
            "num": min(limit, 100),
            "hl": self.config.language,
            "gl": self.config.country.lower(),
        }
        data = self.http.request_json(
            "https://google.serper.dev/search",
            method="POST",
            headers={"X-API-KEY": self.config.serper_api_key},
            json_body=payload,
        )
        hits: list[SearchHit] = []
        for item in data.get("organic", [])[:limit]:
            hits.append(
                SearchHit(
                    title=item.get("title", "").strip(),
                    snippet=item.get("snippet", "").strip(),
                    url=item.get("link", "").strip(),
                    provider="serper",
                    published_at=item.get("date", ""),
                )
            )
        return hits

    def _search_google_cse(self, query: str, limit: int) -> list[SearchHit]:
        if not self.config.google_cse_api_key or not self.config.google_cse_cx:
            raise RuntimeError(
                "GOOGLE_CSE_API_KEY and GOOGLE_CSE_CX are required for google_cse."
            )
        hits: list[SearchHit] = []
        start = 1
        while len(hits) < limit and start <= 91:
            batch_size = min(10, limit - len(hits))
            data = self.http.request_json(
                "https://www.googleapis.com/customsearch/v1",
                params={
                    "key": self.config.google_cse_api_key,
                    "cx": self.config.google_cse_cx,
                    "q": query,
                    "num": batch_size,
                    "start": start,
                    "lr": f"lang_{self.config.language}" if self.config.language else None,
                },
            )
            items = data.get("items", [])
            if not items:
                break
            for item in items:
                hits.append(
                    SearchHit(
                        title=item.get("title", "").strip(),
                        snippet=item.get("snippet", "").strip(),
                        url=item.get("link", "").strip(),
                        provider="google_cse",
                    )
                )
            start += len(items)
            if len(items) < batch_size:
                break
        return hits[:limit]

    def _search_duckduckgo(self, query: str, limit: int) -> list[SearchHit]:
        # Prefer installed ddgs / duckduckgo_search library if available
        try:
            try:
                from ddgs import DDGS  # type: ignore
            except ImportError:
                from duckduckgo_search import DDGS  # type: ignore

            hits: list[SearchHit] = []
            with DDGS() as ddgs:
                for item in ddgs.text(query, max_results=limit):
                    hits.append(
                        SearchHit(
                            title=(item.get("title") or "").strip(),
                            snippet=(item.get("body") or "").strip(),
                            url=(item.get("href") or "").strip(),
                            provider="duckduckgo",
                        )
                    )
            return hits
        except ImportError:
            pass

        # Stdlib fallback: DuckDuckGo HTML endpoint
        raw_html = self.http.request_text(
            "https://html.duckduckgo.com/html/",
            method="POST",
            form_body={"q": query},
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            },
        )
        return self._parse_ddg_html(raw_html, limit)

    @staticmethod
    def _parse_ddg_html(raw_html: str, limit: int) -> list[SearchHit]:
        hits: list[SearchHit] = []
        link_pattern = re.compile(
            r'<a[^>]+class="result__a"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>',
            re.IGNORECASE | re.DOTALL,
        )
        snippet_pattern = re.compile(
            r'<a[^>]+class="result__snippet"[^>]*>(?P<snippet>.*?)</a>|'
            r'<div[^>]+class="result__snippet"[^>]*>(?P<snippet2>.*?)</div>',
            re.IGNORECASE | re.DOTALL,
        )
        links = list(link_pattern.finditer(raw_html))
        snippets = list(snippet_pattern.finditer(raw_html))

        for idx, match in enumerate(links[:limit]):
            raw_url = html.unescape(match.group("href"))
            # Unwrap uddg redirect if present
            uddg = re.search(r"uddg=([^&]+)", raw_url)
            if uddg:
                import urllib.parse

                url = urllib.parse.unquote(uddg.group(1))
            else:
                url = raw_url

            title = _strip_tags(match.group("title"))
            snippet = ""
            if idx < len(snippets):
                snippet_raw = snippets[idx].group("snippet") or snippets[idx].group("snippet2") or ""
                snippet = _strip_tags(snippet_raw)

            if url:
                hits.append(
                    SearchHit(
                        title=title,
                        snippet=snippet,
                        url=url,
                        provider="duckduckgo",
                    )
                )
        return hits


def _strip_tags(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", "", text)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()
