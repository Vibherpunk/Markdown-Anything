"""Command-line interface (``md-anything``) and stateful interactive REPL."""

from __future__ import annotations

import argparse
import cmd
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .engine import ResolutionEngine
from .generator import scaffold_harness
from .models import IMDFDocument
from .session import BrowserSession, SessionError

DEFAULT_SESSION_FILE = ".md-anything-session.json"


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2))


def _emit_doc(doc: IMDFDocument, *, as_json: bool, compact: bool = False) -> None:
    if as_json:
        _emit_json(doc.to_dict())
    else:
        print(doc.to_markdown(compact=compact), end="")


def _parse_kv_pairs(pairs: List[str]) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"Expected key=value pair, got: {item!r}")
        key, val = item.split("=", 1)
        values[key.strip()] = val
    return values


class MarkdownAnythingREPL(cmd.Cmd):
    """Stateful interactive REPL for agent and developer browsing."""

    intro = (
        f"Markdown-Anything REPL v{__version__} — type 'help' for commands, 'quit' to exit."
    )
    prompt = "md> "

    def __init__(self, session: BrowserSession, *, as_json: bool = False) -> None:
        super().__init__()
        self.session = session
        self.as_json = as_json

    def _run_safely(self, fn: Any) -> None:
        try:
            fn()
        except Exception as exc:
            if self.as_json:
                _emit_json({"error": str(exc)})
            else:
                print(f"Error: {exc}", file=sys.stderr)

    def do_open(self, arg: str) -> None:
        """Open a URL: open <url> [--tier auto|native|harness|generic] [--render-js]"""
        parts = shlex.split(arg)
        if not parts:
            print("Usage: open <url> [--tier auto|native|harness|generic] [--render-js]")
            return
        url = parts[0]
        tier = "auto"
        render_js = "--render-js" in parts
        if "--tier" in parts:
            idx = parts.index("--tier")
            if idx + 1 < len(parts):
                tier = parts[idx + 1]
        self._run_safely(
            lambda: _emit_doc(
                self.session.open(url, tier=tier, render_js=render_js),
                as_json=self.as_json,
            )
        )

    def do_click(self, arg: str) -> None:
        """Follow an action ID: click @a1"""
        parts = shlex.split(arg)
        if not parts:
            print("Usage: click <@aN|@next|@prev>")
            return
        self._run_safely(
            lambda: _emit_doc(self.session.click(parts[0]), as_json=self.as_json)
        )

    def do_submit(self, arg: str) -> None:
        """Submit a form: submit @f1 key=value ..."""
        parts = shlex.split(arg)
        if not parts:
            print("Usage: submit <@fN> key=value ...")
            return
        form_id = parts[0]
        self._run_safely(
            lambda: _emit_doc(
                self.session.submit(form_id, _parse_kv_pairs(parts[1:])),
                as_json=self.as_json,
            )
        )

    def do_actions(self, _arg: str) -> None:
        """List actions and forms on the current page."""

        def _show() -> None:
            info = self.session.list_actions()
            if self.as_json:
                _emit_json(info)
            else:
                doc = self.session.current
                assert doc is not None
                out = doc.render_actions_section()
                print(out if out else "(no actions or forms on current page)")

        self._run_safely(_show)

    def do_back(self, _arg: str) -> None:
        """Navigate back in history."""
        self._run_safely(lambda: _emit_doc(self.session.back(), as_json=self.as_json))

    def do_forward(self, _arg: str) -> None:
        """Navigate forward in history."""
        self._run_safely(
            lambda: _emit_doc(self.session.forward(), as_json=self.as_json)
        )

    def do_search(self, arg: str) -> None:
        """Search the web: search <query>"""
        query = arg.strip()
        if not query:
            print("Usage: search <query>")
            return
        self._run_safely(
            lambda: _emit_doc(self.session.search(query), as_json=self.as_json)
        )

    def do_discover(self, arg: str) -> None:
        """Probe agent readiness of a URL: discover <url>"""
        parts = shlex.split(arg)
        if not parts:
            print("Usage: discover <url>")
            return

        def _probe() -> None:
            report = self.session.engine.discover(parts[0])
            if self.as_json:
                _emit_json(report.to_dict())
            else:
                print(report.to_markdown(), end="")

        self._run_safely(_probe)

    def do_url(self, _arg: str) -> None:
        """Show the current page URL."""
        doc = self.session.current
        if doc is None:
            print("(no active page)")
        elif self.as_json:
            _emit_json({"url": doc.url, "title": doc.title})
        else:
            print(doc.url)

    def do_quit(self, _arg: str) -> bool:
        """Exit the REPL."""
        return True

    def do_exit(self, _arg: str) -> bool:
        """Exit the REPL."""
        return True

    def do_EOF(self, _arg: str) -> bool:
        """Exit on EOF (Ctrl-D)."""
        print()
        return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="md-anything",
        description="Making the entire web agent-native: navigable, interactive Markdown (IMDF v1.0) for AI agents.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Omit redundant bottom Actions link table (inline @aN handles remain).",
    )
    parser.add_argument(
        "--session",
        default=os.environ.get("MD_ANYTHING_SESSION", DEFAULT_SESSION_FILE),
        help=f"Path to persistent session state JSON file (default: {DEFAULT_SESSION_FILE}).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # open
    p_open = sub.add_parser("open", help="Open a URL and render IMDF v1.0.")
    p_open.add_argument("url", help="Target URL.")
    p_open.add_argument(
        "--tier",
        choices=["auto", "native", "harness", "generic"],
        default="auto",
        help="Resolution tier (default: auto).",
    )
    p_open.add_argument(
        "--render-js",
        action="store_true",
        help="Render page via Playwright before HTML-to-IMDF conversion.",
    )
    p_open.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # click
    p_click = sub.add_parser("click", help="Click an action affordance (e.g. @a1, @next).")
    p_click.add_argument("action_id", help="Action ID on the current page.")
    p_click.add_argument("--render-js", action="store_true", help="Render via Playwright.")
    p_click.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # submit
    p_submit = sub.add_parser("submit", help="Submit a form affordance (e.g. @f1 key=val).")
    p_submit.add_argument("form_id", help="Form ID on the current page.")
    p_submit.add_argument(
        "fields",
        nargs="*",
        help="Form fields as key=value pairs.",
    )
    p_submit.add_argument("--render-js", action="store_true", help="Render via Playwright.")
    p_submit.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # actions
    p_actions = sub.add_parser("actions", help="List actions and forms on the current page.")
    p_actions.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # back
    p_back = sub.add_parser("back", help="Go back in session history.")
    p_back.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # forward
    p_fwd = sub.add_parser("forward", help="Go forward in session history.")
    p_fwd.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # search
    p_search = sub.add_parser("search", help="Search the web, GitHub, or Wikipedia.")
    p_search.add_argument("query", nargs="+", help="Search query terms.")
    p_search.add_argument(
        "--site",
        choices=["duckduckgo", "github", "wikipedia"],
        default="duckduckgo",
        help="Search provider (default: duckduckgo).",
    )
    p_search.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # discover
    p_disc = sub.add_parser(
        "discover",
        help="Probe a URL for Accept: text/markdown, /llms.txt, /webagents.md, and Tier 2 harnesses.",
    )
    p_disc.add_argument("url", help="Target URL.")
    p_disc.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # scaffold
    p_scaf = sub.add_parser(
        "scaffold",
        help="Scaffold a new <site>/site-harness/ directory for a domain.",
    )
    p_scaf.add_argument("domain", help="Target domain (e.g. docs.python.org).")
    p_scaf.add_argument("--out", default=".", help="Output directory (default: .).")
    p_scaf.add_argument("--name", default=None, help="Optional custom harness slug.")
    p_scaf.add_argument("--overwrite", action="store_true", help="Overwrite existing scaffold.")
    p_scaf.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    # serve
    p_serve = sub.add_parser("serve", help="Start the optional FastAPI HTTP gateway.")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    p_serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000).")

    # mcp
    p_mcp = sub.add_parser(
        "mcp",
        help="Start the zero-dependency MCP stdio server for Claude Desktop, Cursor, Windsurf, etc.",
    )
    p_mcp.add_argument(
        "--persist-session",
        action="store_true",
        help="Persist MCP browser session history to the --session JSON file.",
    )

    # repl
    p_repl = sub.add_parser("repl", help="Start a stateful interactive REPL.")
    p_repl.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    return parser


def main(
    argv: Optional[List[str]] = None,
    *,
    engine: Optional[ResolutionEngine] = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(args.json or getattr(args, "cmd_json", False))

    if args.command == "scaffold":
        try:
            result = scaffold_harness(
                args.domain,
                output_dir=Path(args.out),
                name=args.name,
                overwrite=args.overwrite,
            )
        except Exception as exc:
            if as_json:
                _emit_json({"error": str(exc)})
            else:
                print(f"Error: {exc}", file=sys.stderr)
            return 1
        if as_json:
            _emit_json(result)
        else:
            print(f"Scaffolded harness '{result['name']}' in {result['directory']}:")
            for fname, fpath in result["files"].items():
                print(f"  - {fname}: {fpath}")
        return 0

    if args.command == "serve":
        from .server import run_server

        try:
            run_server(host=args.host, port=args.port)
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.command == "mcp":
        from .mcp_server import run_mcp_server

        resolved_engine = engine or ResolutionEngine()
        mcp_session = BrowserSession(
            engine=resolved_engine,
            state_path=Path(args.session) if args.persist_session and args.session else None,
            auto_save=bool(args.persist_session),
        )
        run_mcp_server(session=mcp_session, engine=resolved_engine)
        return 0

    resolved_engine = engine or ResolutionEngine()
    session_path = Path(args.session) if args.session else None
    session = BrowserSession(engine=resolved_engine, state_path=session_path)

    compact = bool(getattr(args, "compact", False))

    try:
        if args.command == "open":
            doc = session.open(args.url, tier=args.tier, render_js=args.render_js)
            _emit_doc(doc, as_json=as_json, compact=compact)
            return 0

        if args.command == "click":
            doc = session.click(args.action_id, render_js=args.render_js)
            _emit_doc(doc, as_json=as_json, compact=compact)
            return 0

        if args.command == "submit":
            values = _parse_kv_pairs(args.fields)
            doc = session.submit(args.form_id, values, render_js=args.render_js)
            _emit_doc(doc, as_json=as_json, compact=compact)
            return 0

        if args.command == "actions":
            info = session.list_actions()
            if as_json:
                _emit_json(info)
            else:
                doc = session.current
                assert doc is not None
                out = doc.render_actions_section()
                print(out if out else "(no actions or forms on current page)")
            return 0

        if args.command == "back":
            doc = session.back()
            _emit_doc(doc, as_json=as_json, compact=compact)
            return 0

        if args.command == "forward":
            doc = session.forward()
            _emit_doc(doc, as_json=as_json, compact=compact)
            return 0

        if args.command == "search":
            query = " ".join(args.query)
            doc = session.search(query, site=args.site)
            _emit_doc(doc, as_json=as_json, compact=compact)
            return 0

        if args.command == "discover":
            report = resolved_engine.discover(args.url)
            if as_json:
                _emit_json(report.to_dict())
            else:
                print(report.to_markdown(), end="")
            return 0

        if args.command == "repl":
            MarkdownAnythingREPL(session, as_json=as_json).cmdloop()
            return 0

    except (SessionError, ValueError, RuntimeError) as exc:
        if as_json:
            _emit_json({"error": str(exc)})
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
