"""Stateful agent browser session with persistent JSON history and form submission."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from .engine import ResolutionEngine
from .http_client import DEFAULT_ACCEPT_HEADER
from .models import Action, FormAction, IMDFDocument
from .resolvers import is_native_markdown_response


class SessionError(RuntimeError):
    """Raised on invalid navigation, missing actions, or failed form validation."""


class BrowserSession:
    """Stateful navigation session for AI agents over IMDF documents."""

    def __init__(
        self,
        engine: Optional[ResolutionEngine] = None,
        *,
        state_path: Optional[Path] = None,
        auto_save: bool = True,
    ) -> None:
        self.engine = engine or ResolutionEngine()
        self.state_path = Path(state_path) if state_path is not None else None
        self.auto_save = auto_save
        self.history: List[IMDFDocument] = []
        self.cursor: int = -1

        if self.state_path is not None and self.state_path.exists():
            self.load()

    @property
    def current(self) -> Optional[IMDFDocument]:
        if 0 <= self.cursor < len(self.history):
            return self.history[self.cursor]
        return None

    def _record(self, doc: IMDFDocument) -> IMDFDocument:
        if self.cursor < len(self.history) - 1:
            self.history = self.history[: self.cursor + 1]
        self.history.append(doc)
        self.cursor = len(self.history) - 1
        if self.auto_save and self.state_path is not None:
            self.save()
        return doc

    def save(self, path: Optional[Path] = None) -> None:
        target = Path(path) if path is not None else self.state_path
        if target is None:
            return
        payload = {
            "version": 1,
            "cursor": self.cursor,
            "history": [doc.to_dict() for doc in self.history],
        }
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def load(self, path: Optional[Path] = None) -> None:
        target = Path(path) if path is not None else self.state_path
        if target is None or not target.exists():
            return
        data = json.loads(target.read_text(encoding="utf-8"))
        self.history = [IMDFDocument.from_dict(item) for item in data.get("history", [])]
        raw_cursor = int(data.get("cursor", len(self.history) - 1))
        if not self.history:
            self.cursor = -1
        else:
            self.cursor = max(0, min(raw_cursor, len(self.history) - 1))

    def open(
        self,
        url: str,
        *,
        tier: str = "auto",
        render_js: bool = False,
    ) -> IMDFDocument:
        """Open *url*, resolve to IMDF, and push onto history."""
        doc = self.engine.resolve(url, tier=tier, render_js=render_js)
        return self._record(doc)

    def click(
        self,
        action_id: str,
        *,
        tier: str = "auto",
        render_js: bool = False,
    ) -> IMDFDocument:
        """Follow an action affordance (e.g. ``@a1`` or ``@next``) on the current page."""
        doc = self.current
        if doc is None:
            raise SessionError("No active page in session. Run 'open <url>' first.")
        action = doc.get_action(action_id)
        if action is None:
            available = ", ".join(a.id for a in doc.actions[:10]) or "(none)"
            raise SessionError(
                f"Action '{action_id}' not found on {doc.url}. Available: {available}"
            )
        return self.open(action.url, tier=tier, render_js=render_js)

    def submit(
        self,
        form_id: str,
        values: Optional[Dict[str, str]] = None,
        *,
        render_js: bool = False,
    ) -> IMDFDocument:
        """Validate and submit a form affordance (e.g. ``@f1``) via GET or POST."""
        doc = self.current
        if doc is None:
            raise SessionError("No active page in session. Run 'open <url>' first.")
        form = doc.get_form(form_id)
        if form is None:
            available = ", ".join(f.id for f in doc.forms) or "(none)"
            raise SessionError(
                f"Form '{form_id}' not found on {doc.url}. Available: {available}"
            )

        provided = dict(values or {})
        payload: Dict[str, str] = {}
        missing_required: List[str] = []

        for fld in form.fields:
            if fld.name in provided:
                val = str(provided[fld.name])
            else:
                val = fld.default
            if fld.required and not val.strip():
                missing_required.append(fld.name)
            if val != "" or fld.name in provided:
                payload[fld.name] = val

        # Include any extra caller-provided fields
        for k, v in provided.items():
            if k not in payload:
                payload[k] = str(v)

        if missing_required:
            raise SessionError(
                f"Missing required field(s) for form {form.id}: {', '.join(missing_required)}"
            )

        if form.method.upper() == "POST":
            resp = self.engine.http_client.post(
                form.action_url,
                data=payload,
                headers={"Accept": DEFAULT_ACCEPT_HEADER},
            )
            if resp.status < 400 and is_native_markdown_response(resp):
                result_doc = self.engine.native_resolver.from_response(resp)
            else:
                result_doc = self.engine.generic_resolver.resolve(
                    resp.url or form.action_url,
                    response=resp,
                )
            return self._record(result_doc)

        # GET form submission
        parsed = urllib.parse.urlparse(form.action_url)
        existing_qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        merged_params = dict(existing_qs)
        merged_params.update(payload)
        new_query = urllib.parse.urlencode(merged_params)
        target_url = urllib.parse.urlunparse(parsed._replace(query=new_query))
        return self.open(target_url, render_js=render_js)

    def back(self) -> IMDFDocument:
        """Navigate back one step in session history."""
        if self.cursor <= 0:
            raise SessionError("Already at the beginning of session history.")
        self.cursor -= 1
        if self.auto_save and self.state_path is not None:
            self.save()
        return self.history[self.cursor]

    def forward(self) -> IMDFDocument:
        """Navigate forward one step in session history."""
        if self.cursor >= len(self.history) - 1:
            raise SessionError("Already at the end of session history.")
        self.cursor += 1
        if self.auto_save and self.state_path is not None:
            self.save()
        return self.history[self.cursor]

    def search(self, query: str, *, site: str = "duckduckgo") -> IMDFDocument:
        """Run a web, GitHub, or Wikipedia search and record the results page."""
        q = query.strip()
        if not q:
            raise SessionError("Search query must not be empty.")
        site_l = site.lower().strip()
        encoded = urllib.parse.quote_plus(q)
        if site_l in {"ddg", "duckduckgo", "web"}:
            url = f"https://html.duckduckgo.com/html/?q={encoded}"
        elif site_l in {"github", "gh"}:
            url = f"https://github.com/search?q={encoded}"
        elif site_l in {"wikipedia", "wiki"}:
            url = f"https://en.wikipedia.org/w/index.php?search={encoded}"
        else:
            raise SessionError(
                f"Unknown search provider '{site}'. Choose from: duckduckgo, github, wikipedia."
            )
        return self.open(url)

    def list_actions(self) -> Dict[str, Any]:
        """Return structured actions and forms for the current page."""
        doc = self.current
        if doc is None:
            raise SessionError("No active page in session. Run 'open <url>' first.")
        return {
            "url": doc.url,
            "title": doc.title,
            "actions": [a.to_dict() for a in doc.actions],
            "forms": [f.to_dict() for f in doc.forms],
        }
