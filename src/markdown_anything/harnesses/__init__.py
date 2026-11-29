"""Built-in Tier 2 Site Harnesses and default registry factory."""

from __future__ import annotations

from .base import HarnessError, HarnessRegistry, SiteHarness
from .github import GitHubHarness
from .hackernews import HackerNewsHarness
from .search import SearchHarness, unwrap_ddg_redirect
from .wikipedia import WikipediaHarness


def create_default_registry() -> HarnessRegistry:
    """Create a ``HarnessRegistry`` pre-populated with all built-in site harnesses."""
    registry = HarnessRegistry()
    registry.register(GitHubHarness())
    registry.register(HackerNewsHarness())
    registry.register(WikipediaHarness())
    registry.register(SearchHarness())
    return registry


__all__ = [
    "GitHubHarness",
    "HackerNewsHarness",
    "HarnessError",
    "HarnessRegistry",
    "SearchHarness",
    "SiteHarness",
    "WikipediaHarness",
    "create_default_registry",
    "unwrap_ddg_redirect",
]
