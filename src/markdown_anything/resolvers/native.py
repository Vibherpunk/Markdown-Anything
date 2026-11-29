"""Tier 1 Native Markdown resolver (Accept: text/markdown, /llms.txt, /webagents.md)."""

from __future__ import annotations

import re
import urllib.parse
from typing import Dict, List, Optional, Tuple

from ..http_client import DEFAULT_ACCEPT_HEADER, HttpClient, HttpResponse
from ..models import Action, IMDFDocument, ResolutionTier
from ..sanitize import sanitize_inline_label

_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MD_HEADING_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_NATIVE_PATH_SUFFIXES = ("/llms.txt", "/llms-full.txt", "/webagents.md", ".md", ".markdown")


def is_native_markdown_response(response: HttpResponse) -> bool:
    """Return True if an HTTP response is native Markdown or an agent manifest."""
    ctype = response.content_type
    if ctype in {"text/markdown", "text/x-markdown", "application/markdown"}:
        return True
    parsed = urllib.parse.urlparse(response.url)
    path_l = parsed.path.lower()
    if any(path_l.endswith(suffix) for suffix in _NATIVE_PATH_SUFFIXES):
        if ctype in {"text/plain", "text/markdown", "text/x-markdown", ""}:
            return True
    return False


def _extract_markdown_actions(
    markdown_text: str, base_url: str
) -> Tuple[str, List[Action]]:
    """Extract Markdown links as deterministic ``@aN`` actions and annotate inline."""
    actions: List[Action] = []
    url_to_id: Dict[str, str] = {}
    counter = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal counter
        raw_label = match.group(1)
        raw_href = match.group(2).strip()
        if raw_href.startswith(("#", "javascript:", "mailto:", "tel:", "@")):
            return match.group(0)
        resolved = urllib.parse.urljoin(base_url, raw_href)
        if resolved in url_to_id:
            action_id = url_to_id[resolved]
        else:
            counter += 1
            action_id = f"@a{counter}"
            url_to_id[resolved] = action_id
            actions.append(
                Action(
                    id=action_id,
                    label=sanitize_inline_label(raw_label) or resolved,
                    url=resolved,
                    kind="link",
                )
            )
        return f"[{raw_label}]({action_id})"

    annotated = _MD_LINK_RE.sub(_replace, markdown_text)
    return annotated, actions


class NativeMarkdownResolver:
    """Tier 1 resolver for native ``text/markdown``, ``/llms.txt``, and ``/webagents.md``."""

    def __init__(self, http_client: HttpClient) -> None:
        self.http_client = http_client

    def resolve(
        self,
        url: str,
        *,
        response: Optional[HttpResponse] = None,
    ) -> Optional[IMDFDocument]:
        """Resolve *url* if the server responds with native Markdown.

        Returns ``None`` if the response is not native Markdown (allowing fallback
        to Tier 2 / Tier 3).
        """
        resp = response
        if resp is None:
            resp = self.http_client.get(
                url,
                headers={"Accept": DEFAULT_ACCEPT_HEADER},
            )
        if resp.status >= 400 or not is_native_markdown_response(resp):
            return None

        return self.from_response(resp)

    def from_response(self, response: HttpResponse) -> IMDFDocument:
        """Convert a confirmed native Markdown ``HttpResponse`` into ``IMDFDocument``."""
        text = response.text or ""
        heading_match = _MD_HEADING_RE.search(text)
        title = (
            sanitize_inline_label(heading_match.group(1))
            if heading_match
            else response.url
        )
        annotated_body, actions = _extract_markdown_actions(text, response.url)
        return IMDFDocument(
            url=response.url,
            title=title,
            tier=ResolutionTier.NATIVE.value,
            harness=None,
            status=response.status,
            body=annotated_body,
            actions=actions,
        )
