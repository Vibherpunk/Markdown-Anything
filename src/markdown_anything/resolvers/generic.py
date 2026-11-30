"""Tier 3 Generic HTML-to-IMDF converter using Python's stdlib ``html.parser``."""

from __future__ import annotations

import html
import re
import urllib.parse
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from ..http_client import DEFAULT_ACCEPT_HEADER, HttpClient, HttpResponse
from ..models import Action, FormAction, FormField, IMDFDocument, ResolutionTier
from ..sanitize import is_hidden_or_boilerplate_element, sanitize_inline_label

_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

_NEXT_TEXT_RE = re.compile(
    r"^(?:next(?:\s+page)?|older(?:\s+posts?)?|more|»|›|→|next\s*[»›→])$",
    re.IGNORECASE,
)
_PREV_TEXT_RE = re.compile(
    r"^(?:prev(?:ious)?(?:\s+page)?|newer(?:\s+posts?)?|«|‹|←|[«‹←]\s*prev(?:ious)?)$",
    re.IGNORECASE,
)


def _detect_pagination_kind(label: str, attrs: Dict[str, Optional[str]]) -> Optional[str]:
    rel = (attrs.get("rel") or "").lower().split()
    aria = (attrs.get("aria-label") or "").strip()
    if "next" in rel or _NEXT_TEXT_RE.match(label) or _NEXT_TEXT_RE.match(aria):
        return "next"
    if "prev" in rel or "previous" in rel or _PREV_TEXT_RE.match(label) or _PREV_TEXT_RE.match(aria):
        return "prev"
    return None


_CHROME_TAGS = frozenset({"nav", "footer", "aside"})
_CHROME_ROLES = frozenset({"navigation", "contentinfo", "banner"})
_HAS_MAIN_CONTENT_RE = re.compile(r"<(?:main|article)\b", re.IGNORECASE)


class _HTMLToIMDFParser(HTMLParser):
    """Stateful pure-Python HTML parser producing IMDF body, actions, and forms."""

    def __init__(self, base_url: str, *, strip_chrome: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.strip_chrome = strip_chrome

        self.title_parts: List[str] = []
        self._in_title = False

        # Depth of skipped (hidden / script / style / boilerplate) subtrees
        self._skip_depth = 0

        # Output buffer
        self._out: List[str] = []

        # Heading / inline state
        self._in_pre = False
        self._pre_lang = ""
        self._pre_buf: List[str] = []
        self._in_code = False
        self._blockquote_depth = 0
        self._list_stack: List[Tuple[str, int]] = []  # (tag, counter)

        # Link state
        self._link_stack: List[Dict[str, object]] = []
        self.actions: List[Action] = []
        self._action_url_map: Dict[Tuple[str, str], str] = {}
        self._link_counter = 0
        self._has_next = False
        self._has_prev = False

        # Table state
        self._in_table = False
        self._table_rows: List[List[str]] = []
        self._current_row: Optional[List[str]] = None
        self._in_cell = False
        self._cell_buf: List[str] = []

        # Form state
        self.forms: List[FormAction] = []
        self._current_form: Optional[FormAction] = None
        self._current_select: Optional[FormField] = None
        self._in_option = False
        self._option_value: Optional[str] = None
        self._option_selected = False
        self._option_text: List[str] = []
        self._in_textarea = False
        self._current_textarea: Optional[FormField] = None
        self._textarea_buf: List[str] = []
        self._in_label = False
        self._label_for: Optional[str] = None
        self._label_buf: List[str] = []
        self._labels_by_id: Dict[str, str] = {}

    def _emit(self, text: str) -> None:
        if self._in_cell:
            self._cell_buf.append(text)
        elif self._link_stack:
            buf = self._link_stack[-1]["buf"]
            assert isinstance(buf, list)
            buf.append(text)
        else:
            self._out.append(text)

    def _ensure_blank_line(self) -> None:
        if self._in_cell or self._link_stack:
            return
        if not self._out:
            return
        joined_tail = "".join(self._out[-4:])
        if not joined_tail.endswith("\n\n"):
            if joined_tail.endswith("\n"):
                self._out.append("\n")
            else:
                self._out.append("\n\n")

    def _ensure_newline(self) -> None:
        if self._in_cell or self._link_stack:
            return
        if not self._out:
            return
        if not self._out[-1].endswith("\n"):
            self._out.append("\n")

    def _prefix_blockquote(self) -> str:
        return "> " * self._blockquote_depth if self._blockquote_depth > 0 else ""

    def _register_action(
        self,
        url: str,
        label: str,
        pagination: Optional[str] = None,
    ) -> str:
        if pagination == "next" and not self._has_next:
            self._has_next = True
            action_id = "@next"
            self.actions.append(
                Action(id=action_id, label=label or "Next", url=url, kind="pagination")
            )
            self._action_url_map[(url, "pagination")] = action_id
            return action_id
        if pagination == "prev" and not self._has_prev:
            self._has_prev = True
            action_id = "@prev"
            self.actions.append(
                Action(id=action_id, label=label or "Previous", url=url, kind="pagination")
            )
            self._action_url_map[(url, "pagination")] = action_id
            return action_id

        key = (url, "link")
        if key in self._action_url_map:
            return self._action_url_map[key]

        self._link_counter += 1
        action_id = f"@a{self._link_counter}"
        self._action_url_map[key] = action_id
        self.actions.append(
            Action(
                id=action_id,
                label=sanitize_inline_label(label) or url,
                url=url,
                kind="link",
            )
        )
        return action_id

    def handle_starttag(self, tag: str, attrs_list: List[Tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        attrs: Dict[str, Optional[str]] = {k.lower(): v for k, v in attrs_list}

        if self._skip_depth > 0:
            if tag_l not in _VOID_TAGS:
                self._skip_depth += 1
            return

        if tag_l == "title":
            self._in_title = True
            return

        if is_hidden_or_boilerplate_element(tag_l, attrs):
            if tag_l not in _VOID_TAGS:
                self._skip_depth = 1
            return

        if self.strip_chrome and (
            tag_l in _CHROME_TAGS
            or (attrs.get("role") or "").strip().lower() in _CHROME_ROLES
        ):
            if tag_l not in _VOID_TAGS:
                self._skip_depth = 1
            return

        if tag_l in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(tag_l[1])
            self._ensure_blank_line()
            self._emit(f"{self._prefix_blockquote()}{'#' * level} ")
        elif tag_l == "p":
            self._ensure_blank_line()
            if self._blockquote_depth > 0:
                self._emit(self._prefix_blockquote())
        elif tag_l == "br":
            self._emit("\n" + self._prefix_blockquote())
        elif tag_l == "hr":
            self._ensure_blank_line()
            self._emit("---\n\n")
        elif tag_l in {"strong", "b"}:
            self._emit("**")
        elif tag_l in {"em", "i"}:
            self._emit("*")
        elif tag_l == "pre":
            self._ensure_blank_line()
            self._in_pre = True
            self._pre_lang = ""
            self._pre_buf = []
        elif tag_l == "code":
            if self._in_pre:
                cls = attrs.get("class") or ""
                m = re.search(r"language-([a-zA-Z0-9_+-]+)", cls)
                if m:
                    self._pre_lang = m.group(1)
            else:
                self._in_code = True
                self._emit("`")
        elif tag_l == "blockquote":
            self._ensure_blank_line()
            self._blockquote_depth += 1
        elif tag_l in {"ul", "ol"}:
            if not self._list_stack:
                self._ensure_blank_line()
            else:
                self._ensure_newline()
            self._list_stack.append((tag_l, 0))
        elif tag_l == "li":
            self._ensure_newline()
            indent = "  " * max(0, len(self._list_stack) - 1)
            if self._list_stack:
                list_type, count = self._list_stack[-1]
                count += 1
                self._list_stack[-1] = (list_type, count)
                marker = f"{count}. " if list_type == "ol" else "- "
            else:
                marker = "- "
            self._emit(f"{self._prefix_blockquote()}{indent}{marker}")
        elif tag_l == "a":
            href = (attrs.get("href") or "").strip()
            self._link_stack.append({"href": href, "attrs": attrs, "buf": []})
        elif tag_l == "img":
            src = (attrs.get("src") or "").strip()
            alt = sanitize_inline_label(attrs.get("alt") or "")
            if not src or src.lower().startswith("data:") or not alt:
                return
            resolved_src = urllib.parse.urljoin(self.base_url, src)
            if len(resolved_src) > 80 or "?" in resolved_src:
                self._emit(f"[Image: {alt}]")
            else:
                self._emit(f"![{alt}]({resolved_src})")
        elif tag_l == "table":
            self._ensure_blank_line()
            self._in_table = True
            self._table_rows = []
        elif tag_l == "tr" and self._in_table:
            self._current_row = []
        elif tag_l in {"th", "td"} and self._in_table:
            self._in_cell = True
            self._cell_buf = []
        elif tag_l == "form":
            form_id = f"@f{len(self.forms) + 1}"
            action = (attrs.get("action") or "").strip()
            action_url = urllib.parse.urljoin(self.base_url, action) if action else self.base_url
            method = (attrs.get("method") or "GET").strip().upper()
            if method not in {"GET", "POST"}:
                method = "GET"
            label = sanitize_inline_label(
                attrs.get("aria-label")
                or attrs.get("name")
                or attrs.get("id")
                or f"Form {len(self.forms) + 1}"
            )
            enctype = attrs.get("enctype") or "application/x-www-form-urlencoded"
            self._current_form = FormAction(
                id=form_id,
                label=label,
                action_url=action_url,
                method=method,
                enctype=enctype,
            )
            self.forms.append(self._current_form)
        elif tag_l == "label":
            self._in_label = True
            self._label_for = attrs.get("for")
            self._label_buf = []
        elif tag_l == "input" and self._current_form is not None:
            input_type = (attrs.get("type") or "text").strip().lower()
            name = (attrs.get("name") or "").strip()
            if input_type in {"submit", "button", "reset", "image"}:
                btn_val = sanitize_inline_label(attrs.get("value") or "")
                if btn_val and self._current_form.label.startswith("Form "):
                    self._current_form.label = btn_val
                return
            if not name:
                return
            field_id = attrs.get("id") or ""
            label = (
                self._labels_by_id.get(field_id)
                or attrs.get("aria-label")
                or attrs.get("placeholder")
                or name
            )
            self._current_form.fields.append(
                FormField(
                    name=name,
                    field_type=input_type,
                    label=sanitize_inline_label(label),
                    required="required" in attrs,
                    default=attrs.get("value") or "",
                    placeholder=attrs.get("placeholder") or "",
                )
            )
        elif tag_l == "select" and self._current_form is not None:
            name = (attrs.get("name") or "").strip()
            if name:
                field_id = attrs.get("id") or ""
                label = (
                    self._labels_by_id.get(field_id)
                    or attrs.get("aria-label")
                    or name
                )
                self._current_select = FormField(
                    name=name,
                    field_type="select",
                    label=sanitize_inline_label(label),
                    required="required" in attrs,
                )
                self._current_form.fields.append(self._current_select)
        elif tag_l == "option" and self._current_select is not None:
            self._in_option = True
            self._option_value = attrs.get("value")
            self._option_selected = "selected" in attrs
            self._option_text = []
        elif tag_l == "textarea" and self._current_form is not None:
            name = (attrs.get("name") or "").strip()
            if name:
                field_id = attrs.get("id") or ""
                label = (
                    self._labels_by_id.get(field_id)
                    or attrs.get("aria-label")
                    or attrs.get("placeholder")
                    or name
                )
                self._in_textarea = True
                self._textarea_buf = []
                self._current_textarea = FormField(
                    name=name,
                    field_type="textarea",
                    label=sanitize_inline_label(label),
                    required="required" in attrs,
                    placeholder=attrs.get("placeholder") or "",
                )
                self._current_form.fields.append(self._current_textarea)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()

        if self._skip_depth > 0:
            if tag_l not in _VOID_TAGS:
                self._skip_depth = max(0, self._skip_depth - 1)
            return

        if tag_l == "title":
            self._in_title = False
            return

        if tag_l in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._emit("\n\n")
        elif tag_l == "p":
            self._emit("\n\n")
        elif tag_l in {"strong", "b"}:
            self._emit("**")
        elif tag_l in {"em", "i"}:
            self._emit("*")
        elif tag_l == "code" and not self._in_pre and self._in_code:
            self._in_code = False
            self._emit("`")
        elif tag_l == "pre" and self._in_pre:
            self._in_pre = False
            code_content = "".join(self._pre_buf).strip("\n")
            fence = f"```{self._pre_lang}\n{code_content}\n```\n\n"
            self._pre_buf = []
            self._pre_lang = ""
            self._emit(fence)
        elif tag_l == "blockquote":
            self._blockquote_depth = max(0, self._blockquote_depth - 1)
            self._ensure_blank_line()
        elif tag_l in {"ul", "ol"}:
            if self._list_stack:
                self._list_stack.pop()
            if not self._list_stack:
                self._ensure_blank_line()
        elif tag_l == "li":
            self._ensure_newline()
        elif tag_l == "a" and self._link_stack:
            frame = self._link_stack.pop()
            href = str(frame["href"])
            attrs = frame["attrs"]
            assert isinstance(attrs, dict)
            buf = frame["buf"]
            assert isinstance(buf, list)
            label = sanitize_inline_label("".join(buf))
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                if label:
                    self._emit(label)
            else:
                resolved = urllib.parse.urljoin(self.base_url, href)
                pagination = _detect_pagination_kind(label, attrs)
                action_id = self._register_action(resolved, label or resolved, pagination)
                display = label or resolved
                self._emit(f"[{display}]({action_id})")
        elif tag_l in {"th", "td"} and self._in_table and self._in_cell:
            self._in_cell = False
            cell_text = sanitize_inline_label("".join(self._cell_buf)).replace("|", "\\|")
            if self._current_row is not None:
                self._current_row.append(cell_text)
            self._cell_buf = []
        elif tag_l == "tr" and self._in_table:
            if self._current_row:
                self._table_rows.append(self._current_row)
            self._current_row = None
        elif tag_l == "table" and self._in_table:
            self._in_table = False
            if self._table_rows:
                col_count = max(len(r) for r in self._table_rows)
                normalized = [r + [""] * (col_count - len(r)) for r in self._table_rows]
                header = normalized[0]
                lines = [
                    "| " + " | ".join(header) + " |",
                    "| " + " | ".join(["---"] * col_count) + " |",
                ]
                for row in normalized[1:]:
                    lines.append("| " + " | ".join(row) + " |")
                self._emit("\n".join(lines) + "\n\n")
            self._table_rows = []
        elif tag_l == "label" and self._in_label:
            self._in_label = False
            label_text = sanitize_inline_label("".join(self._label_buf))
            if self._label_for and label_text:
                self._labels_by_id[self._label_for] = label_text
            self._label_for = None
            self._label_buf = []
        elif tag_l == "option" and self._in_option:
            self._in_option = False
            opt_text = sanitize_inline_label("".join(self._option_text))
            val = self._option_value if self._option_value is not None else opt_text
            if self._current_select is not None and val != "":
                self._current_select.options.append(val)
                if self._option_selected:
                    self._current_select.default = val
            self._option_text = []
            self._option_value = None
            self._option_selected = False
        elif tag_l == "select":
            self._current_select = None
        elif tag_l == "textarea" and self._in_textarea:
            self._in_textarea = False
            if self._current_textarea is not None:
                self._current_textarea.default = "".join(self._textarea_buf).strip()
            self._current_textarea = None
            self._textarea_buf = []
        elif tag_l == "form" and self._current_form is not None:
            form = self._current_form
            self._current_form = None
            self._ensure_blank_line()
            self._emit(f"[Form: {form.label} ({form.id})]\n\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._in_option:
            self._option_text.append(data)
            return
        if self._in_textarea:
            self._textarea_buf.append(data)
            return
        if self._in_label:
            self._label_buf.append(data)
            return
        if self._in_pre:
            self._pre_buf.append(data)
            return

        if not data:
            return
        # Collapse whitespace outside <pre>
        collapsed = re.sub(r"[ \t\r\n]+", " ", data)
        if not collapsed.strip():
            # Preserve single space between inline elements
            if self._out and not self._out[-1].endswith((" ", "\n")):
                self._emit(" ")
            return
        self._emit(collapsed)

    def get_markdown(self) -> str:
        raw = "".join(self._out)
        # Clean up trailing spaces on lines and excessive blank lines
        lines = [line.rstrip() for line in raw.splitlines()]
        cleaned = "\n".join(lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        return cleaned

    def get_title(self) -> str:
        return sanitize_inline_label(html.unescape("".join(self.title_parts)))


def html_to_imdf(
    html_text: str,
    url: str,
    *,
    status: int = 200,
    warnings: Optional[List[str]] = None,
) -> IMDFDocument:
    """Convert raw HTML text into an ``IMDFDocument`` (Tier 3 generic)."""
    raw_html = html_text or ""
    strip_chrome = bool(_HAS_MAIN_CONTENT_RE.search(raw_html))
    parser = _HTMLToIMDFParser(base_url=url, strip_chrome=strip_chrome)
    parser.feed(raw_html)
    parser.close()

    title = parser.get_title() or url
    body = parser.get_markdown()
    return IMDFDocument(
        url=url,
        title=title,
        tier=ResolutionTier.GENERIC.value,
        harness=None,
        status=status,
        body=body,
        actions=parser.actions,
        forms=parser.forms,
        warnings=list(warnings or []),
    )


class GenericHTMLResolver:
    """Tier 3 resolver converting arbitrary HTML pages into IMDF v1.0."""

    def __init__(self, http_client: HttpClient) -> None:
        self.http_client = http_client

    def resolve(
        self,
        url: str,
        *,
        response: Optional[HttpResponse] = None,
        render_js: bool = False,
        warnings: Optional[List[str]] = None,
    ) -> IMDFDocument:
        resp = response
        if resp is None:
            resp = self.http_client.get(
                url,
                headers={"Accept": DEFAULT_ACCEPT_HEADER},
                render_js=render_js,
            )
        return html_to_imdf(
            resp.text,
            resp.url or url,
            status=resp.status,
            warnings=warnings,
        )
