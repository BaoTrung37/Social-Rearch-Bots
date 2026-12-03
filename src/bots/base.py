from __future__ import annotations

from abc import ABC, abstractmethod

from ..config import BotConfig
from ..http_client import HttpClient
from ..models import ResearchPost
from ..search_providers import SearchProvider


class BaseBot(ABC):
    """Abstract base class for all platform research bots."""

    platform: str = "unknown"

    def __init__(
        self,
        config: BotConfig,
        http: HttpClient,
        search_provider: SearchProvider,
    ) -> None:
        self.config = config
        self.http = http
        self.search_provider = search_provider

    @abstractmethod
    def collect(
        self,
        query: str,
        limit: int = 20,
        since: str | None = None,
    ) -> list[ResearchPost]:
        """Collect public posts matching query."""
        raise NotImplementedError
