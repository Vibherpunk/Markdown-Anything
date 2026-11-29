"""Tier 2 Site Harness for Wikipedia (articles with Markdown headings & search)."""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any, Dict, List

from ..http_client import HttpClient
from ..models import Action, FormAction, FormField, IMDFDocument, ResolutionTier
from ..sanitize import sanitize_inline_label
from .base import HarnessError, SiteHarness

_MW_HEADING_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.MULTILINE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _mediawiki_headings_to_markdown(extract: str) -> str:
    """Convert MediaWiki ``== Heading ==`` syntax into Markdown ``## Heading``."""

    def _replace(match: re.Match[str]) -> str:
        level = len(match.group(1))
        text = match.group(2).strip()
        return f"{'#' * level} {text}"

    return _MW_HEADING_RE.sub(_replace, extract)


class WikipediaHarness(SiteHarness):
    """Structured IMDF harness for ``*.wikipedia.org`` via the MediaWiki API."""

    name = "wikipedia"
    version = "1.0.0"
    description = "Wikipedia articles with clean Markdown headings and full-text article search."
    domains = ("*.wikipedia.org",)
    capabilities = ("article", "headings", "search")

    def _api_get(self, http_client: HttpClient, host: str, params: Dict[str, str]) -> Any:
        qs = urllib.parse.urlencode(params)
        url = f"https://{host}/w/api.php?{qs}"
        resp = http_client.get(url, headers={"Accept": "application/json"})
        if resp.status in {403, 429}:
            raise HarnessError(
                f"Wikipedia API rate-limited (HTTP {resp.status}).",
                status=resp.status,
                rate_limited=True,
            )
        if resp.status >= 400:
            raise HarnessError(
                f"Wikipedia API returned HTTP {resp.status}.",
                status=resp.status,
            )
        try:
            return resp.json()
        except Exception as exc:
            raise HarnessError(f"Invalid JSON from Wikipedia API: {exc}") from exc

    def _search_form(self, host: str, default_q: str = "") -> FormAction:
        return FormAction(
            id="@f1",
            label="Search Wikipedia",
            action_url=f"https://{host}/w/index.php",
            method="GET",
            fields=[
                FormField(
                    name="search",
                    field_type="search",
                    label="Search",
                    required=True,
                    default=default_q,
                    placeholder="Search Wikipedia articles...",
                )
            ],
        )

    def resolve(self, url: str, http_client: HttpClient) -> IMDFDocument:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "en.wikipedia.org").lower()
        query = urllib.parse.parse_qs(parsed.query)

        if (
            parsed.path.startswith("/w/index.php")
            or parsed.path.lower().startswith("/wiki/special:search")
        ) and "search" in query:
            search_term = (query.get("search") or [""])[0]
            return self._resolve_search(url, host, search_term, http_client)

        if parsed.path.startswith("/wiki/"):
            raw_title = parsed.path[len("/wiki/") :]
            article_title = urllib.parse.unquote(raw_title).replace("_", " ").strip()
            if not article_title:
                raise HarnessError("Empty Wikipedia article title.")
            return self._resolve_article(url, host, article_title, http_client)

        raise HarnessError(f"Unsupported Wikipedia route: {parsed.path}")

    def _resolve_article(
        self, url: str, host: str, article_title: str, http_client: HttpClient
    ) -> IMDFDocument:
        data = self._api_get(
            http_client,
            host,
            {
                "action": "query",
                "prop": "extracts|info|links",
                "explaintext": "1",
                "inprop": "url",
                "pllimit": "10",
                "plnamespace": "0",
                "redirects": "1",
                "titles": article_title,
                "format": "json",
            },
        )
        pages = (data.get("query") or {}).get("pages") or {}
        if not pages:
            raise HarnessError(f"Wikipedia article '{article_title}' not found.")

        page = next(iter(pages.values()))
        if "missing" in page:
            raise HarnessError(f"Wikipedia article '{article_title}' does not exist.", status=404)

        title = sanitize_inline_label(page.get("title") or article_title)
        full_url = page.get("fullurl") or url
        extract = page.get("extract") or ""
        md_extract = _mediawiki_headings_to_markdown(extract).strip()

        actions: List[Action] = []
        links_data = page.get("links") or []
        related_lines: List[str] = []
        for idx, link in enumerate(links_data[:10], start=1):
            link_title = sanitize_inline_label(link.get("title") or "")
            if not link_title:
                continue
            slug = urllib.parse.quote(link_title.replace(" ", "_"))
            aid = f"@a{idx}"
            actions.append(
                Action(id=aid, label=link_title, url=f"https://{host}/wiki/{slug}")
            )
            related_lines.append(f"- [{link_title}]({aid})")

        body_parts = [f"# {title}", "", md_extract]
        if related_lines:
            body_parts.extend(["", "## Related Articles", ""] + related_lines)

        return IMDFDocument(
            url=full_url,
            title=f"{title} — Wikipedia",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(body_parts),
            actions=actions,
            forms=[self._search_form(host)],
        )

    def _resolve_search(
        self, url: str, host: str, search_term: str, http_client: HttpClient
    ) -> IMDFDocument:
        if not search_term.strip():
            return IMDFDocument(
                url=url,
                title="Wikipedia Search",
                tier=ResolutionTier.HARNESS.value,
                harness=self.name,
                status=200,
                body="# Wikipedia Search\n\nSubmit a search query using `@f1`.",
                forms=[self._search_form(host)],
            )

        data = self._api_get(
            http_client,
            host,
            {
                "action": "query",
                "list": "search",
                "srsearch": search_term,
                "srlimit": "15",
                "format": "json",
            },
        )
        results = (data.get("query") or {}).get("search") or []
        actions: List[Action] = []
        lines = [f"# Wikipedia Search: `{search_term}`", ""]

        for idx, item in enumerate(results, start=1):
            title = sanitize_inline_label(item.get("title") or "")
            snippet = html.unescape(_HTML_TAG_RE.sub("", item.get("snippet") or "")).strip()
            slug = urllib.parse.quote(title.replace(" ", "_"))
            aid = f"@a{idx}"
            actions.append(
                Action(id=aid, label=title, url=f"https://{host}/wiki/{slug}")
            )
            lines.append(f"{idx}. [{title}]({aid})")
            if snippet:
                lines.append(f"   {snippet}")

        if not results:
            lines.append("_No matching Wikipedia articles found._")

        return IMDFDocument(
            url=url,
            title=f"Wikipedia Search: {search_term}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
            forms=[self._search_form(host, default_q=search_term)],
        )
