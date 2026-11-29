"""Prompt-injection sanitization and IMDF trust boundary utilities."""

from __future__ import annotations

import hashlib
import re
from typing import Dict, List, Optional, Tuple

# Zero-width, invisible formatting, and bidirectional override characters
_INVISIBLE_CHARS_RE = re.compile(
    "["
    "\u200b-\u200f"  # zero-width space/joiners, LRM, RLM
    "\u202a-\u202e"  # bidi embedding/override
    "\u2060-\u2069"  # word joiner, invisible ops, bidi isolates
    "\u061c"         # arabic letter mark
    "\ufeff"         # BOM / ZWNBSP
    "\u00ad"         # soft hyphen
    "]"
)

# C0/C1 control characters except \t (\x09), \n (\x0a), \r (\x0d)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

# Spoofed IMDF trust boundary markers inside untrusted content
_SPOOFED_BOUNDARY_RE = re.compile(
    r"<!--\s*(?:BEGIN|END)\s+UNTRUSTED\s+WEB\s+CONTENT\b[^>]*-->",
    re.IGNORECASE,
)

# Leaked script/style/noscript blocks in raw text/markdown
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style|noscript)\b[^>]*>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)

# Hidden CSS patterns
_HIDDEN_STYLE_PATTERNS = (
    re.compile(r"display\s*:\s*none\b", re.IGNORECASE),
    re.compile(r"visibility\s*:\s*hidden\b", re.IGNORECASE),
    re.compile(r"opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$)", re.IGNORECASE),
    re.compile(r"font-size\s*:\s*0(?:px|em|rem|%)?(?:\s*;|\s*$)", re.IGNORECASE),
)

# Common cookie-consent / ad-boilerplate class or id tokens
_BOILERPLATE_TOKEN_RE = re.compile(
    r"(?:^|[\s_-])(?:"
    r"cookie[-_]?banner|cookie[-_]?consent|cookie[-_]?notice|cookie[-_]?bar|"
    r"gdpr[-_]?banner|gdpr[-_]?consent|onetrust|cookiebot|cc-banner|"
    r"ad[-_]?slot|ad[-_]?banner|ad[-_]?container|advertisement|sponsored[-_]?ad|dfp-ad"
    r")(?:$|[\s_-])",
    re.IGNORECASE,
)

# Tags whose entire subtree should always be skipped during HTML extraction
IGNORED_HTML_TAGS = frozenset(
    {"script", "style", "noscript", "template", "svg", "iframe", "object", "embed"}
)


def strip_invisible_and_bidi(text: str) -> Tuple[str, bool]:
    """Strip zero-width, bidi override, and non-printable control characters.

    Returns ``(cleaned_text, had_stripped_chars)``.
    """
    if not text:
        return "", False
    cleaned = _INVISIBLE_CHARS_RE.sub("", text)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    return cleaned, cleaned != text


def redact_spoofed_boundaries(text: str) -> Tuple[str, int]:
    """Redact any spoofed IMDF trust boundary markers found in untrusted text.

    Returns ``(redacted_text, redaction_count)``.
    """
    if not text:
        return "", 0
    redacted, count = _SPOOFED_BOUNDARY_RE.subn("[REDACTED BOUNDARY MARKER]", text)
    return redacted, count


def sanitize_untrusted_text(text: str) -> Tuple[str, List[str]]:
    """Sanitize untrusted web text/Markdown for safe inclusion in IMDF.

    - Strips ``<script>``, ``<style>``, and ``<noscript>`` blocks
    - Strips zero-width, bidi override, and control characters
    - Redacts spoofed trust boundary comments
    - Normalizes line endings and excessive blank lines
    """
    warnings: List[str] = []
    if not text:
        return "", warnings

    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")

    no_scripts, script_count = _SCRIPT_STYLE_RE.subn("", cleaned)
    if script_count:
        warnings.append(f"Stripped {script_count} embedded script/style block(s).")
        cleaned = no_scripts

    cleaned, had_invisible = strip_invisible_and_bidi(cleaned)
    if had_invisible:
        warnings.append("Stripped zero-width, bidi, or control characters from untrusted content.")

    cleaned, spoof_count = redact_spoofed_boundaries(cleaned)
    if spoof_count:
        warnings.append(
            f"Redacted {spoof_count} spoofed IMDF trust boundary marker(s) in untrusted content."
        )

    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, warnings


def sanitize_inline_label(text: str, max_len: int = 160) -> str:
    """Sanitize a short label (title, link text, table cell) for Markdown safety."""
    if not text:
        return ""
    cleaned, _ = strip_invisible_and_bidi(text)
    cleaned, _ = redact_spoofed_boundaries(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def is_hidden_or_boilerplate_element(tag: str, attrs: Dict[str, Optional[str]]) -> bool:
    """Return True if an HTML element is hidden (CSS/ARIA) or cookie/ad boilerplate."""
    tag_l = tag.lower()
    if tag_l in IGNORED_HTML_TAGS:
        return True

    if "hidden" in attrs:
        return True

    aria_hidden = (attrs.get("aria-hidden") or "").strip().lower()
    if aria_hidden == "true":
        return True

    style = attrs.get("style") or ""
    if style:
        for pattern in _HIDDEN_STYLE_PATTERNS:
            if pattern.search(style):
                return True

    # Avoid stripping the entire <html> or <body> if a site sets a cookie class on body
    if tag_l not in {"html", "body", "main", "article"}:
        class_id = f"{attrs.get('class') or ''} {attrs.get('id') or ''}"
        if class_id.strip() and _BOILERPLATE_TOKEN_RE.search(class_id):
            return True

    return False


def compute_content_hash(content: str) -> str:
    """Compute SHA-256 hex digest of UTF-8 content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def wrap_untrusted_content(body: str) -> Tuple[str, str, List[str]]:
    """Sanitize and wrap untrusted page content in hash-tagged IMDF trust boundaries.

    Returns ``(wrapped_markdown, content_hash, warnings)``.
    """
    sanitized, warnings = sanitize_untrusted_text(body)
    digest = compute_content_hash(sanitized)
    begin = f"<!-- BEGIN UNTRUSTED WEB CONTENT (sha256:{digest}) -->"
    end = f"<!-- END UNTRUSTED WEB CONTENT (sha256:{digest}) -->"
    wrapped = f"{begin}\n{sanitized}\n{end}" if sanitized else f"{begin}\n{end}"
    return wrapped, digest, warnings
