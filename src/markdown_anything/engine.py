"""3-Tier Resolution Engine (Tier 1 Native -> Tier 2 Site Harnesses -> Tier 3 Generic HTML)."""

from __future__ import annotations

import urllib.parse
from typing import List, Optional

from .harnesses import HarnessError, HarnessRegistry, create_default_registry
from .http_client import DEFAULT_ACCEPT_HEADER, HttpClient, HttpError, HttpResponse
from .models import DiscoverReport, IMDFDocument, ResolutionTier
from .resolvers import (
    GenericHTMLResolver,
    NativeMarkdownResolver,
    is_native_markdown_response,
)

_EXPLICIT_NATIVE_SUFFIXES = ("/llms.txt", "/llms-full.txt", "/webagents.md", ".md", ".markdown")


def normalize_url(url: str) -> str:
    """Ensure *url* has an HTTP(S) scheme."""
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("URL must not be empty.")
    parsed = urllib.parse.urlparse(cleaned)
    if not parsed.scheme:
        return f"https://{cleaned}"
    return cleaned


class ResolutionEngine:
    """Orchestrates 3-tier resolution and agent-readiness discovery."""

    def __init__(
        self,
        http_client: Optional[HttpClient] = None,
        registry: Optional[HarnessRegistry] = None,
    ) -> None:
        self.http_client = http_client or HttpClient()
        self.registry = registry or create_default_registry()
        self.native_resolver = NativeMarkdownResolver(self.http_client)
        self.generic_resolver = GenericHTMLResolver(self.http_client)

    def resolve(
        self,
        url: str,
        *,
        tier: str = "auto",
        render_js: bool = False,
    ) -> IMDFDocument:
        """Resolve *url* into an ``IMDFDocument`` using the 3-tier pipeline.

        Parameters
        ----------
        url:
            Target URL (scheme defaults to ``https://`` if omitted).
        tier:
            ``"auto"`` (default), ``"native"``, ``"harness"``, or ``"generic"``.
        render_js:
            If True, render via Playwright in Tier 3.
        """
        target = normalize_url(url)
        tier_l = tier.lower().strip()
        warnings: List[str] = []

        if tier_l == ResolutionTier.GENERIC.value:
            return self.generic_resolver.resolve(target, render_js=render_js)

        if tier_l == ResolutionTier.NATIVE.value:
            doc = self.native_resolver.resolve(target)
            if doc is not None:
                return doc
            warnings.append("Server did not return native Markdown; fell back to Tier 3 generic HTML.")
            return self.generic_resolver.resolve(
                target, render_js=render_js, warnings=warnings
            )

        parsed = urllib.parse.urlparse(target)
        is_explicit_native = any(
            parsed.path.lower().endswith(s) for s in _EXPLICIT_NATIVE_SUFFIXES
        )

        # Tier 1 shortcut for explicit Markdown / agent-manifest URLs
        if is_explicit_native and tier_l == "auto":
            native_doc = self.native_resolver.resolve(target)
            if native_doc is not None:
                return native_doc

        # Tier 2: Site Harness
        harness = self.registry.match(target)
        if harness is not None and not render_js:
            try:
                return harness.resolve(target, self.http_client)
            except (HarnessError, HttpError) as exc:
                reason = "rate-limited" if getattr(exc, "rate_limited", False) else str(exc)
                warnings.append(
                    f"Tier 2 harness '{harness.name}' failed ({reason}); fell back to Tier 3 generic HTML."
                )
        elif tier_l == ResolutionTier.HARNESS.value and harness is None:
            warnings.append(
                f"No Tier 2 harness registered for {parsed.hostname or target}; fell back to Tier 3 generic HTML."
            )

        # Tier 1 content-negotiation probe (single HTTP fetch shared with Tier 3 fallback)
        if not render_js:
            resp = self.http_client.get(
                target,
                headers={"Accept": DEFAULT_ACCEPT_HEADER},
            )
            if resp.status < 400 and is_native_markdown_response(resp):
                doc = self.native_resolver.from_response(resp)
                for w in warnings:
                    if w not in doc.warnings:
                        doc.warnings.append(w)
                return doc
            return self.generic_resolver.resolve(
                target, response=resp, render_js=False, warnings=warnings
            )

        # Tier 3 with Playwright JS rendering
        return self.generic_resolver.resolve(
            target, render_js=True, warnings=warnings
        )

    def discover(self, url: str) -> DiscoverReport:
        """Probe *url* for native Markdown, ``/llms.txt``, ``/webagents.md``, and Tier 2 harnesses."""
        target = normalize_url(url)
        parsed = urllib.parse.urlparse(target)
        origin = f"{parsed.scheme}://{parsed.netloc}"

        report = DiscoverReport(url=target)

        # 1. Probe Accept: text/markdown on target URL
        try:
            resp = self.http_client.get(target, headers={"Accept": DEFAULT_ACCEPT_HEADER})
            if resp.status < 400 and is_native_markdown_response(resp):
                report.supports_markdown = True
                report.markdown_content_type = resp.content_type or "text/markdown"
                report.notes.append("Target URL natively responds to Accept: text/markdown.")
        except HttpError as exc:
            report.notes.append(f"Primary URL probe failed: {exc}")

        # 2. Probe /llms.txt
        llms_url = f"{origin}/llms.txt"
        try:
            llms_resp = self.http_client.get(llms_url, headers={"Accept": DEFAULT_ACCEPT_HEADER})
            if self._is_valid_text_manifest(llms_resp):
                report.has_llms_txt = True
                report.llms_txt_url = llms_resp.url or llms_url
                report.notes.append("Found /llms.txt site manifest.")
        except HttpError:
            pass

        # 3. Probe /webagents.md
        webagents_url = f"{origin}/webagents.md"
        try:
            wa_resp = self.http_client.get(webagents_url, headers={"Accept": DEFAULT_ACCEPT_HEADER})
            if self._is_valid_text_manifest(wa_resp):
                report.has_webagents_md = True
                report.webagents_md_url = wa_resp.url or webagents_url
                report.notes.append("Found /webagents.md agent manifest.")
        except HttpError:
            pass

        # 4. Check Tier 2 harness registry
        harness = self.registry.match(target)
        if harness is not None:
            report.matched_harness = harness.name
            report.notes.append(f"Matched built-in Tier 2 harness: '{harness.name}'.")

        # Calculate recommended tier and readiness score
        score = 20  # Baseline Tier 3 HTML-to-IMDF
        if report.supports_markdown:
            score += 40
        if report.has_llms_txt:
            score += 20
        if report.has_webagents_md:
            score += 20
        if report.matched_harness:
            score += 25
        report.agent_readiness_score = min(100, score)

        if report.supports_markdown:
            report.recommended_tier = ResolutionTier.NATIVE.value
        elif report.matched_harness:
            report.recommended_tier = ResolutionTier.HARNESS.value
        else:
            report.recommended_tier = ResolutionTier.GENERIC.value

        return report

    @staticmethod
    def _is_valid_text_manifest(resp: HttpResponse) -> bool:
        if resp.status != 200 or not (resp.text or "").strip():
            return False
        ctype = resp.content_type
        if "html" in ctype:
            return False
        head = resp.text.lstrip()[:50].lower()
        if head.startswith("<!doctype html") or head.startswith("<html"):
            return False
        return True
