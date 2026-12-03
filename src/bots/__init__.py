from __future__ import annotations

from .base import BaseBot
from .facebook_bot import FacebookBot
from .linkedin_bot import LinkedInBot
from .reddit_rss_bot import RedditBot, RssWebBot
from .threads_bot import ThreadsBot
from .x_bot import XBot

BOT_REGISTRY: dict[str, type[BaseBot]] = {
    "facebook": FacebookBot,
    "threads": ThreadsBot,
    "linkedin": LinkedInBot,
    "x": XBot,
    "reddit": RedditBot,
    "rss": RssWebBot,
}

__all__ = [
    "BaseBot",
    "FacebookBot",
    "ThreadsBot",
    "LinkedInBot",
    "XBot",
    "RedditBot",
    "RssWebBot",
    "BOT_REGISTRY",
]
