"""Tier 2 Site Harness for DuckDuckGo web search with /l/?uddg= redirect unwrapping."""

from __future__ import annotations

import os
import urllib.parse
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from ..http_client import HttpClient
from ..models import Action, FormAction, FormField, IMDFDocument, ResolutionTier
from ..sanitize import sanitize_inline_label
from .base import HarnessError, SiteHarness


def unwrap_ddg_redirect(href: str) -> str:
    """Unwrap DuckDuckGo ``/l/?uddg=...`` redirect URLs to their target destination."""
    if not href:
        return ""
    raw = href.strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urllib.parse.urlparse(raw)
    if parsed.path.startswith("/l/"):
        qs = urllib.parse.parse_qs(parsed.query)
        uddg = qs.get("uddg")
        if uddg and uddg[0]:
            return urllib.parse.unquote(uddg[0])
    return raw


class _DDGHTMLResultParser(HTMLParser):
    """Minimal pure-Python parser for DuckDuckGo HTML search results."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: List[Dict[str, str]] = []
        self._in_result_link = False
        self._in_snippet = False
        self._current_title: List[str] = []
        self._current_href = ""
        self._current_snippet: List[str] = []

    def handle_starttag(self, tag: str, attrs_list: List[Tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        classes = set(attrs.get("class", "").split())

        if tag_l == "a" and ("result__a" in classes or "result-link" in classes):
            self._in_result_link = True
            self._current_title = []
            self._current_href = attrs.get("href", "")
        elif "result__snippet" in classes or "result-snippet" in classes:
            self._in_snippet = True
            self._current_snippet = []

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "a" and self._in_result_link:
            self._in_result_link = False
            title = sanitize_inline_label("".join(self._current_title))
            target = unwrap_ddg_redirect(self._current_href)
            if title and target:
                self.results.append({"title": title, "url": target, "snippet": ""})
        elif self._in_snippet and tag_l in {"a", "div", "span", "td", "p"}:
            self._in_snippet = False
            snippet = sanitize_inline_label("".join(self._current_snippet), max_len=280)
            if self.results and snippet:
                self.results[-1]["snippet"] = snippet

    def handle_data(self, data: str) -> None:
        if self._in_result_link:
            self._current_title.append(data)
        elif self._in_snippet:
            self._current_snippet.append(data)


class SearchHarness(SiteHarness):
    """Structured IMDF harness for DuckDuckGo search results."""

    name = "search"
    version = "1.0.0"
    description = "DuckDuckGo web search with numbered results and /l/?uddg= redirect unwrapping."
    domains = (
        "duckduckgo.com",
        "www.duckduckgo.com",
        "html.duckduckgo.com",
        "lite.duckduckgo.com",
    )
    capabilities = ("web-search", "redirect-unwrapping")

    def _search_form(self, default_q: str = "") -> FormAction:
        return FormAction(
            id="@f1",
            label="Web Search (DuckDuckGo)",
            action_url="https://html.duckduckgo.com/html/",
            method="GET",
            fields=[
                FormField(
                    name="q",
                    field_type="search",
                    label="Query",
                    required=True,
                    default=default_q,
                    placeholder="Search the web...",
                )
            ],
        )

    def resolve(self, url: str, http_client: HttpClient) -> IMDFDocument:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        query = (qs.get("q") or [""])[0].strip()

        if not query:
            return IMDFDocument(
                url=url,
                title="DuckDuckGo Web Search",
                tier=ResolutionTier.HARNESS.value,
                harness=self.name,
                status=200,
                body="# DuckDuckGo Web Search\n\nSubmit a search query using `@f1`.",
                forms=[self._search_form()],
            )

        searxng_url = (os.environ.get("SEARXNG_URL") or "").strip()
        if searxng_url:
            return self._resolve_searxng(url, query, searxng_url, http_client)

        brave_key = (os.environ.get("BRAVE_API_KEY") or "").strip()
        if brave_key:
            return self._resolve_brave(url, query, brave_key, http_client)

        target_url = (
            f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
        )
        resp = http_client.get(target_url, headers={"Accept": "text/html"})
        if resp.status in {403, 429}:
            raise HarnessError(
                f"DuckDuckGo search rate-limited (HTTP {resp.status}).",
                status=resp.status,
                rate_limited=True,
            )
        if resp.status >= 400:
            raise HarnessError(
                f"DuckDuckGo search returned HTTP {resp.status}.",
                status=resp.status,
            )

        parser = _DDGHTMLResultParser()
        parser.feed(resp.text or "")
        parser.close()

        warnings: List[str] = []
        if resp.status == 202 and not parser.results:
            warnings.append(
                "DuckDuckGo returned HTTP 202 (anti-bot challenge) instead of search results. "
                "Set SEARXNG_URL or BRAVE_API_KEY for reliable open-web search, or use --site github / --site wikipedia."
            )

        return self._build_results_doc(
            url=url,
            query=query,
            results=parser.results,
            status=resp.status,
            warnings=warnings,
            empty_message=(
                "_DuckDuckGo returned an anti-bot challenge (HTTP 202). "
                "Set `SEARXNG_URL` or `BRAVE_API_KEY`, or search with `--site github` / `--site wikipedia`._"
                if resp.status == 202
                else "_No search results found._"
            ),
        )

    def _resolve_searxng(
        self, url: str, query: str, searxng_url: str, http_client: HttpClient
    ) -> IMDFDocument:
        endpoint = (
            f"{searxng_url.rstrip('/')}/search?"
            f"q={urllib.parse.quote_plus(query)}&format=json"
        )
        resp = http_client.get(endpoint, headers={"Accept": "application/json"})
        if resp.status >= 400:
            raise HarnessError(
                f"SearXNG returned HTTP {resp.status}.",
                status=resp.status,
                rate_limited=resp.status in {403, 429},
            )
        try:
            data = resp.json()
        except Exception as exc:
            raise HarnessError(f"Invalid JSON from SearXNG: {exc}") from exc

        results: List[Dict[str, str]] = []
        for item in (data.get("results") or [])[:15]:
            target = str(item.get("url") or "").strip()
            title = sanitize_inline_label(str(item.get("title") or target))
            snippet = sanitize_inline_label(str(item.get("content") or ""), max_len=280)
            if target:
                results.append({"title": title, "url": target, "snippet": snippet})

        return self._build_results_doc(
            url=url,
            query=query,
            results=results,
            status=resp.status,
            provider_label="SearXNG",
        )

    def _resolve_brave(
        self, url: str, query: str, api_key: str, http_client: HttpClient
    ) -> IMDFDocument:
        endpoint = (
            f"https://api.search.brave.com/res/v1/web/search?"
            f"q={urllib.parse.quote_plus(query)}&count=15"
        )
        resp = http_client.get(
            endpoint,
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": api_key,
            },
        )
        if resp.status >= 400:
            raise HarnessError(
                f"Brave Search API returned HTTP {resp.status}.",
                status=resp.status,
                rate_limited=resp.status in {403, 429},
            )
        try:
            data = resp.json()
        except Exception as exc:
            raise HarnessError(f"Invalid JSON from Brave Search API: {exc}") from exc

        web_items = ((data.get("web") or {}).get("results")) or []
        results: List[Dict[str, str]] = []
        for item in web_items[:15]:
            target = str(item.get("url") or "").strip()
            title = sanitize_inline_label(str(item.get("title") or target))
            snippet = sanitize_inline_label(str(item.get("description") or ""), max_len=280)
            if target:
                results.append({"title": title, "url": target, "snippet": snippet})

        return self._build_results_doc(
            url=url,
            query=query,
            results=results,
            status=resp.status,
            provider_label="Brave Search",
        )

    def _build_results_doc(
        self,
        *,
        url: str,
        query: str,
        results: List[Dict[str, str]],
        status: int,
        warnings: Optional[List[str]] = None,
        provider_label: str = "",
        empty_message: str = "_No search results found._",
    ) -> IMDFDocument:
        actions: List[Action] = []
        heading = (
            f"# Search Results ({provider_label}): `{query}`"
            if provider_label
            else f"# Search Results: `{query}`"
        )
        lines = [heading, ""]

        for idx, item in enumerate(results, start=1):
            aid = f"@a{idx}"
            actions.append(Action(id=aid, label=item["title"], url=item["url"]))
            lines.append(f"{idx}. [{item['title']}]({aid})")
            lines.append(f"   `{item['url']}`")
            if item["snippet"]:
                lines.append(f"   {item['snippet']}")

        if not results:
            lines.append(empty_message)

        return IMDFDocument(
            url=url,
            title=f"Search: {query}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=status,
            body="\n".join(lines),
            actions=actions,
            forms=[self._search_form(default_q=query)],
            warnings=list(warnings or []),
        )
