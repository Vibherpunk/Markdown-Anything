"""Tier 2 Site Harness base classes and registry."""

from __future__ import annotations

import fnmatch
import json
import urllib.parse
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..http_client import HttpClient
from ..models import IMDFDocument


class HarnessError(RuntimeError):
    """Raised by a SiteHarness when resolution fails and should fall back to Tier 3."""

    def __init__(
        self,
        message: str,
        *,
        status: Optional[int] = None,
        rate_limited: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.rate_limited = rate_limited


class SiteHarness(ABC):
    """Base class for domain-specific Tier 2 site harnesses."""

    name: str = ""
    version: str = "1.0.0"
    description: str = ""
    domains: Tuple[str, ...] = ()
    capabilities: Tuple[str, ...] = ()

    @classmethod
    def matches(cls, url: str) -> bool:
        """Return True if *url*'s hostname matches any configured domain pattern."""
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if not host:
            return False
        for pattern in cls.domains:
            pat = pattern.lower()
            if fnmatch.fnmatch(host, pat):
                return True
            if not pat.startswith("*.") and host == f"www.{pat}":
                return True
        return False

    @abstractmethod
    def resolve(self, url: str, http_client: HttpClient) -> IMDFDocument:
        """Resolve *url* into an ``IMDFDocument`` (Tier 2 harness)."""


class HarnessRegistry:
    """Registry managing built-in and user-registered Tier 2 site harnesses."""

    def __init__(self, registry_path: Optional[Path] = None) -> None:
        self._harnesses: Dict[str, SiteHarness] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._registry_path = registry_path or (Path(__file__).parent / "registry.json")
        self._load_registry_metadata()

    def _load_registry_metadata(self) -> None:
        if not self._registry_path.exists():
            return
        try:
            data = json.loads(self._registry_path.read_text(encoding="utf-8"))
            for entry in data.get("harnesses", []):
                name = str(entry.get("name", "")).strip()
                if name:
                    self._metadata[name] = dict(entry)
        except Exception:
            pass

    def register(self, harness: SiteHarness) -> None:
        """Register a ``SiteHarness`` instance."""
        if not harness.name:
            raise ValueError("SiteHarness must define a non-empty 'name'.")
        self._harnesses[harness.name] = harness
        if harness.name not in self._metadata:
            self._metadata[harness.name] = {
                "name": harness.name,
                "version": harness.version,
                "description": harness.description,
                "domains": list(harness.domains),
                "capabilities": list(harness.capabilities),
            }

    def get(self, name: str) -> Optional[SiteHarness]:
        return self._harnesses.get(name)

    def match(self, url: str) -> Optional[SiteHarness]:
        for harness in self._harnesses.values():
            if harness.matches(url):
                return harness
        return None

    def list_entries(self) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        for name, meta in sorted(self._metadata.items()):
            item = dict(meta)
            item["installed"] = name in self._harnesses
            entries.append(item)
        return entries

    def search(self, query: str) -> List[Dict[str, Any]]:
        q = query.strip().lower()
        if not q:
            return self.list_entries()
        results: List[Dict[str, Any]] = []
        for entry in self.list_entries():
            haystack = " ".join(
                [
                    str(entry.get("name", "")),
                    str(entry.get("description", "")),
                    " ".join(entry.get("domains", [])),
                    " ".join(entry.get("capabilities", [])),
                ]
            ).lower()
            if q in haystack:
                results.append(entry)
        return results

    def info(self, name: str) -> Optional[Dict[str, Any]]:
        meta = self._metadata.get(name)
        if meta is None:
            return None
        result = dict(meta)
        result["installed"] = name in self._harnesses
        return result
