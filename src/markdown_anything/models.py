"""Core IMDF v1.0 data models and serialization."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from .sanitize import (
    compute_content_hash,
    sanitize_inline_label,
    sanitize_untrusted_text,
)


class ResolutionTier(str, Enum):
    """Resolution tier used to produce an IMDF document."""

    NATIVE = "native"
    HARNESS = "harness"
    GENERIC = "generic"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _yaml_quote(value: Optional[str]) -> str:
    if value is None:
        return "null"
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
        .replace("\r", " ")
    )
    return f'"{escaped}"'


def _md_table_cell(value: str) -> str:
    return sanitize_inline_label(value, max_len=120).replace("|", "\\|")


@dataclass
class Action:
    """A clickable navigation or pagination affordance (e.g. ``@a1``, ``@next``)."""

    id: str
    label: str
    url: str
    kind: str = "link"
    method: str = "GET"
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "url": self.url,
            "kind": self.kind,
            "method": self.method,
            "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Action":
        return cls(
            id=str(data["id"]),
            label=str(data.get("label", "")),
            url=str(data["url"]),
            kind=str(data.get("kind", "link")),
            method=str(data.get("method", "GET")),
            meta=dict(data.get("meta") or {}),
        )


@dataclass
class FormField:
    """A typed input field belonging to a ``FormAction``."""

    name: str
    field_type: str = "text"
    label: str = ""
    required: bool = False
    default: str = ""
    options: List[str] = field(default_factory=list)
    placeholder: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "field_type": self.field_type,
            "label": self.label,
            "required": self.required,
            "default": self.default,
            "options": list(self.options),
            "placeholder": self.placeholder,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FormField":
        return cls(
            name=str(data["name"]),
            field_type=str(data.get("field_type", "text")),
            label=str(data.get("label", "")),
            required=bool(data.get("required", False)),
            default=str(data.get("default", "")),
            options=[str(o) for o in (data.get("options") or [])],
            placeholder=str(data.get("placeholder", "")),
        )


@dataclass
class FormAction:
    """An interactive form affordance (e.g. ``@f1``)."""

    id: str
    label: str
    action_url: str
    method: str = "GET"
    fields: List[FormField] = field(default_factory=list)
    enctype: str = "application/x-www-form-urlencoded"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "action_url": self.action_url,
            "method": self.method.upper(),
            "fields": [f.to_dict() for f in self.fields],
            "enctype": self.enctype,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FormAction":
        return cls(
            id=str(data["id"]),
            label=str(data.get("label", "")),
            action_url=str(data["action_url"]),
            method=str(data.get("method", "GET")).upper(),
            fields=[FormField.from_dict(f) for f in (data.get("fields") or [])],
            enctype=str(data.get("enctype", "application/x-www-form-urlencoded")),
        )


@dataclass
class IMDFDocument:
    """Interactive Markdown Document Format (IMDF v1.0) representation."""

    url: str
    title: str
    tier: str
    body: str
    status: int = 200
    harness: Optional[str] = None
    actions: List[Action] = field(default_factory=list)
    forms: List[FormAction] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    fetched_at: str = field(default_factory=_utc_now_iso)
    content_hash: str = ""
    format: str = "imdf/1.0"

    def __post_init__(self) -> None:
        self.title = sanitize_inline_label(self.title or self.url, max_len=200)
        if isinstance(self.tier, ResolutionTier):
            self.tier = self.tier.value
        sanitized_body, sanitize_warnings = sanitize_untrusted_text(self.body)
        self.body = sanitized_body
        for warning in sanitize_warnings:
            if warning not in self.warnings:
                self.warnings.append(warning)
        self.content_hash = compute_content_hash(self.body)

    @property
    def action_count(self) -> int:
        return len(self.actions) + len(self.forms)

    def get_action(self, action_id: str) -> Optional[Action]:
        normalized = action_id if action_id.startswith("@") else f"@{action_id}"
        for action in self.actions:
            if action.id == normalized:
                return action
        return None

    def get_form(self, form_id: str) -> Optional[FormAction]:
        normalized = form_id if form_id.startswith("@") else f"@{form_id}"
        for form in self.forms:
            if form.id == normalized:
                return form
        return None

    def render_frontmatter(self) -> str:
        lines = [
            "---",
            f"format: {_yaml_quote(self.format)}",
            f"url: {_yaml_quote(self.url)}",
            f"title: {_yaml_quote(self.title)}",
            f"tier: {_yaml_quote(self.tier)}",
            f"harness: {_yaml_quote(self.harness)}",
            f"status: {int(self.status)}",
            f"fetched_at: {_yaml_quote(self.fetched_at)}",
            f"content_hash: {_yaml_quote(f'sha256:{self.content_hash}')}",
            f"action_count: {self.action_count}",
        ]
        if self.warnings:
            lines.append("warnings:")
            for w in self.warnings:
                lines.append(f"  - {_yaml_quote(w)}")
        else:
            lines.append("warnings: []")
        lines.append("---")
        return "\n".join(lines)

    def render_actions_section(self, *, include_links: bool = True) -> str:
        parts: List[str] = []
        if include_links and self.actions:
            parts.append("## Actions")
            parts.append("")
            parts.append("| ID | Kind | Label | Target |")
            parts.append("| --- | --- | --- | --- |")
            for action in self.actions:
                parts.append(
                    f"| `{action.id}` | {action.kind} | "
                    f"{_md_table_cell(action.label)} | {action.url} |"
                )
        if self.forms:
            if parts:
                parts.append("")
            parts.append("## Forms")
            parts.append("")
            parts.append("| ID | Method | Label | Fields | Target |")
            parts.append("| --- | --- | --- | --- | --- |")
            for form in self.forms:
                field_specs: List[str] = []
                for f in form.fields:
                    if f.field_type == "hidden":
                        continue
                    req = "*" if f.required else ""
                    if f.options:
                        opts = "/".join(f.options[:5])
                        field_specs.append(f"{f.name}{req}:{f.field_type}({opts})")
                    else:
                        field_specs.append(f"{f.name}{req}:{f.field_type}")
                fields_str = ", ".join(field_specs) if field_specs else "(no visible fields)"
                parts.append(
                    f"| `{form.id}` | `{form.method}` | "
                    f"{_md_table_cell(form.label)} | {_md_table_cell(fields_str)} | "
                    f"{form.action_url} |"
                )
        return "\n".join(parts)

    def to_markdown(self, *, compact: bool = False) -> str:
        begin = f"<!-- BEGIN UNTRUSTED WEB CONTENT (sha256:{self.content_hash}) -->"
        end = f"<!-- END UNTRUSTED WEB CONTENT (sha256:{self.content_hash}) -->"
        sections = [
            self.render_frontmatter(),
            "",
            begin,
            self.body,
            end,
        ]
        actions_md = self.render_actions_section(include_links=not compact)
        if actions_md:
            sections.extend(["", actions_md])
        return "\n".join(sections).rstrip() + "\n"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "format": self.format,
            "url": self.url,
            "title": self.title,
            "tier": self.tier,
            "harness": self.harness,
            "status": self.status,
            "fetched_at": self.fetched_at,
            "content_hash": f"sha256:{self.content_hash}",
            "action_count": self.action_count,
            "warnings": list(self.warnings),
            "body": self.body,
            "actions": [a.to_dict() for a in self.actions],
            "forms": [f.to_dict() for f in self.forms],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "IMDFDocument":
        raw_hash = str(data.get("content_hash", ""))
        if raw_hash.startswith("sha256:"):
            raw_hash = raw_hash[len("sha256:") :]
        return cls(
            url=str(data["url"]),
            title=str(data.get("title", "")),
            tier=str(data.get("tier", ResolutionTier.GENERIC.value)),
            harness=data.get("harness"),
            status=int(data.get("status", 200)),
            body=str(data.get("body", "")),
            actions=[Action.from_dict(a) for a in (data.get("actions") or [])],
            forms=[FormAction.from_dict(f) for f in (data.get("forms") or [])],
            warnings=[str(w) for w in (data.get("warnings") or [])],
            fetched_at=str(data.get("fetched_at") or _utc_now_iso()),
            content_hash=raw_hash,
            format=str(data.get("format", "imdf/1.0")),
        )


@dataclass
class DiscoverReport:
    """Agent-readiness discovery report for a target URL."""

    url: str
    supports_markdown: bool = False
    markdown_content_type: Optional[str] = None
    has_llms_txt: bool = False
    llms_txt_url: Optional[str] = None
    has_webagents_md: bool = False
    webagents_md_url: Optional[str] = None
    matched_harness: Optional[str] = None
    recommended_tier: str = ResolutionTier.GENERIC.value
    agent_readiness_score: int = 20
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "supports_markdown": self.supports_markdown,
            "markdown_content_type": self.markdown_content_type,
            "has_llms_txt": self.has_llms_txt,
            "llms_txt_url": self.llms_txt_url,
            "has_webagents_md": self.has_webagents_md,
            "webagents_md_url": self.webagents_md_url,
            "matched_harness": self.matched_harness,
            "recommended_tier": self.recommended_tier,
            "agent_readiness_score": self.agent_readiness_score,
            "notes": list(self.notes),
        }

    def to_markdown(self) -> str:
        lines = [
            f"# Agent-Readiness Report: {self.url}",
            "",
            "| Signal | Status | Details |",
            "| --- | --- | --- |",
            f"| Native `Accept: text/markdown` | {'Yes' if self.supports_markdown else 'No'} | {self.markdown_content_type or '-'} |",
            f"| `/llms.txt` | {'Yes' if self.has_llms_txt else 'No'} | {self.llms_txt_url or '-'} |",
            f"| `/webagents.md` | {'Yes' if self.has_webagents_md else 'No'} | {self.webagents_md_url or '-'} |",
            f"| Site Harness (Tier 2) | {'Yes' if self.matched_harness else 'No'} | {self.matched_harness or '-'} |",
            "",
            f"- **Recommended Tier:** `{self.recommended_tier}`",
            f"- **Agent-Readiness Score:** `{self.agent_readiness_score}/100`",
        ]
        if self.notes:
            lines.append("")
            lines.append("## Notes")
            for note in self.notes:
                lines.append(f"- {note}")
        return "\n".join(lines) + "\n"
