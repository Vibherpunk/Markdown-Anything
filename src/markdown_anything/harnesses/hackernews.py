"""Tier 2 Site Harness for Hacker News (feeds & nested comment threads)."""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from ..http_client import HttpClient
from ..models import Action, IMDFDocument, ResolutionTier
from ..sanitize import sanitize_inline_label
from .base import HarnessError, SiteHarness

_TAG_RE = re.compile(r"<[^>]+>")


def _hn_html_to_text(raw: str) -> str:
    if not raw:
        return ""
    text = raw.replace("<p>", "\n\n").replace("</p>", "")
    text = re.sub(r"<a\s+[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", r"[\2](\1)", text, flags=re.I)
    text = _TAG_RE.sub("", text)
    return html.unescape(text).strip()


class HackerNewsHarness(SiteHarness):
    """Structured IMDF harness for ``news.ycombinator.com`` via the HN Firebase API."""

    name = "hackernews"
    version = "1.0.0"
    description = "Hacker News feeds (top, new, best, ask, show, jobs) and nested comment threads."
    domains = ("news.ycombinator.com",)
    capabilities = ("feed", "pagination", "comments", "nested-threads")

    API_BASE = "https://hacker-news.firebaseio.com/v0"
    FEED_MAP = {
        "": ("topstories", "Top Stories"),
        "news": ("topstories", "Top Stories"),
        "newest": ("newstories", "New Stories"),
        "best": ("beststories", "Best Stories"),
        "ask": ("askstories", "Ask HN"),
        "show": ("showstories", "Show HN"),
        "jobs": ("jobstories", "Jobs"),
    }

    def __init__(self, *, page_size: int = 15, max_comments: int = 30, max_depth: int = 4) -> None:
        self.page_size = page_size
        self.max_comments = max_comments
        self.max_depth = max_depth

    def _api_get(self, http_client: HttpClient, path: str) -> Any:
        resp = http_client.get(f"{self.API_BASE}{path}")
        if resp.status in {403, 429}:
            raise HarnessError(
                f"Hacker News API rate-limited (HTTP {resp.status}).",
                status=resp.status,
                rate_limited=True,
            )
        if resp.status >= 400:
            raise HarnessError(
                f"Hacker News API returned HTTP {resp.status} for {path}.",
                status=resp.status,
            )
        try:
            return resp.json()
        except Exception as exc:
            raise HarnessError(f"Invalid JSON from Hacker News API: {exc}") from exc

    def resolve(self, url: str, http_client: HttpClient) -> IMDFDocument:
        parsed = urllib.parse.urlparse(url)
        path = parsed.path.strip("/").lower()
        query = urllib.parse.parse_qs(parsed.query)

        if path == "item":
            item_id = (query.get("id") or [""])[0]
            if not item_id.isdigit():
                raise HarnessError(f"Missing or invalid HN item id in {url}")
            return self._resolve_item(url, int(item_id), http_client)

        if path in self.FEED_MAP:
            page = max(1, int((query.get("p") or ["1"])[0]))
            endpoint, feed_title = self.FEED_MAP[path]
            return self._resolve_feed(url, path or "news", endpoint, feed_title, page, http_client)

        raise HarnessError(f"Unsupported Hacker News route: {parsed.path}")

    def _resolve_feed(
        self,
        url: str,
        feed_slug: str,
        endpoint: str,
        feed_title: str,
        page: int,
        http_client: HttpClient,
    ) -> IMDFDocument:
        story_ids = self._api_get(http_client, f"/{endpoint}.json")
        if not isinstance(story_ids, list):
            raise HarnessError("Unexpected response format from HN stories endpoint.")

        start = (page - 1) * self.page_size
        slice_ids = story_ids[start : start + self.page_size]

        actions: List[Action] = []
        lines = [f"# Hacker News — {feed_title} (Page {page})", ""]
        action_idx = 1

        for rank, sid in enumerate(slice_ids, start=start + 1):
            item = self._api_get(http_client, f"/item/{sid}.json")
            if not isinstance(item, dict):
                continue
            title = sanitize_inline_label(item.get("title") or f"Item {sid}")
            by = item.get("by", "unknown")
            score = item.get("score", 0)
            descendants = item.get("descendants", 0)
            ext_url = item.get("url")
            item_url = f"https://news.ycombinator.com/item?id={sid}"

            if ext_url:
                link_aid = f"@a{action_idx}"
                action_idx += 1
                actions.append(Action(id=link_aid, label=title, url=str(ext_url)))
                comments_aid = f"@a{action_idx}"
                action_idx += 1
                actions.append(
                    Action(
                        id=comments_aid,
                        label=f"Comments ({descendants}) — {title}",
                        url=item_url,
                    )
                )
                lines.append(
                    f"{rank}. [{title}]({link_aid}) — {score} points by {by} | "
                    f"[{descendants} comments]({comments_aid})"
                )
            else:
                comments_aid = f"@a{action_idx}"
                action_idx += 1
                actions.append(Action(id=comments_aid, label=title, url=item_url))
                lines.append(
                    f"{rank}. [{title}]({comments_aid}) — {score} points by {by} ({descendants} comments)"
                )

        if start + self.page_size < len(story_ids):
            next_url = f"https://news.ycombinator.com/{feed_slug}?p={page + 1}"
            actions.append(
                Action(id="@next", label=f"Page {page + 1}", url=next_url, kind="pagination")
            )
            lines.extend(["", "[More stories](@next)"])

        return IMDFDocument(
            url=url,
            title=f"Hacker News — {feed_title}",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
        )

    def _resolve_item(
        self, url: str, item_id: int, http_client: HttpClient
    ) -> IMDFDocument:
        item = self._api_get(http_client, f"/item/{item_id}.json")
        if not isinstance(item, dict):
            raise HarnessError(f"HN item {item_id} not found.")

        title = sanitize_inline_label(item.get("title") or f"HN Item {item_id}")
        by = item.get("by", "unknown")
        score = item.get("score", 0)
        descendants = item.get("descendants", 0)
        ext_url = item.get("url")
        body_text = _hn_html_to_text(item.get("text") or "")

        actions: List[Action] = []
        lines = [f"# {title}", ""]
        if ext_url:
            actions.append(Action(id="@a1", label="Read Article", url=str(ext_url)))
            lines.append(f"- **Link:** [Read Article](@a1) ({ext_url})")
        actions.append(
            Action(
                id=f"@a{len(actions) + 1}",
                label="Hacker News Front Page",
                url="https://news.ycombinator.com/news",
            )
        )
        lines.append(
            f"- **Points:** {score} | **Author:** {by} | **Comments:** {descendants}"
        )
        if body_text:
            lines.extend(["", body_text])

        kids = item.get("kids") or []
        if kids:
            lines.extend(["", "---", "", "## Comments"])
            counter = [0]
            self._render_comments(kids, 0, lines, http_client, counter)

        return IMDFDocument(
            url=url,
            title=f"{title} | Hacker News",
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=200,
            body="\n".join(lines),
            actions=actions,
        )

    def _render_comments(
        self,
        kid_ids: List[int],
        depth: int,
        lines: List[str],
        http_client: HttpClient,
        counter: List[int],
    ) -> None:
        if depth > self.max_depth:
            return
        prefix = "> " * (depth + 1)
        for cid in kid_ids:
            if counter[0] >= self.max_comments:
                return
            comment = self._api_get(http_client, f"/item/{cid}.json")
            if not isinstance(comment, dict) or comment.get("deleted") or comment.get("dead"):
                continue
            counter[0] += 1
            author = comment.get("by", "unknown")
            text = _hn_html_to_text(comment.get("text") or "")
            if not text:
                continue
            lines.append("")
            lines.append(f"{prefix}**{author}**:")
            for paragraph_line in text.splitlines():
                lines.append(f"{prefix}{paragraph_line}" if paragraph_line else prefix.rstrip())
            sub_kids = comment.get("kids") or []
            if sub_kids and depth + 1 <= self.max_depth:
                self._render_comments(sub_kids, depth + 1, lines, http_client, counter)
