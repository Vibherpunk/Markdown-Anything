"""Native LLM tool schemas (MCP, OpenAI, Anthropic) and stateful tool dispatcher."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .engine import ResolutionEngine
from .models import IMDFDocument
from .session import BrowserSession

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "open_url",
        "description": (
            "Open a web URL and return prompt-injection-safe IMDF v1.0 Markdown "
            "with deterministic clickable actions (@a1..@aN, @next) and forms (@f1..@fM)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Target URL to open (e.g. https://news.ycombinator.com).",
                },
                "tier": {
                    "type": "string",
                    "enum": ["auto", "native", "harness", "generic"],
                    "description": "Resolution tier (default: auto).",
                },
                "render_js": {
                    "type": "boolean",
                    "description": "Render page via headless Playwright before extraction.",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "description": "Output format: markdown (default) or json.",
                },
            },
            "required": ["url"],
        },
    },
    {
        "name": "click_action",
        "description": (
            "Follow a clickable link or pagination affordance (e.g. @a1, @next, @prev) "
            "from the current page in the active session."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action_id": {
                    "type": "string",
                    "description": "Action ID on the current page (e.g. @a1 or @next).",
                },
                "render_js": {
                    "type": "boolean",
                    "description": "Render destination page via Playwright.",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "description": "Output format: markdown (default) or json.",
                },
            },
            "required": ["action_id"],
        },
    },
    {
        "name": "submit_form",
        "description": (
            "Validate required fields and submit an interactive form affordance "
            "(e.g. @f1) on the current page via GET or POST."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "form_id": {
                    "type": "string",
                    "description": "Form ID on the current page (e.g. @f1).",
                },
                "values": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Key-value mapping of form field names to values.",
                },
                "render_js": {
                    "type": "boolean",
                    "description": "Render result page via Playwright.",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "description": "Output format: markdown (default) or json.",
                },
            },
            "required": ["form_id"],
        },
    },
    {
        "name": "list_actions",
        "description": "List all clickable actions (@aN, @next) and forms (@fN) on the current page.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "go_back",
        "description": "Navigate back one step in browser session history.",
        "parameters": {
            "type": "object",
            "properties": {
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "description": "Output format: markdown (default) or json.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "go_forward",
        "description": "Navigate forward one step in browser session history.",
        "parameters": {
            "type": "object",
            "properties": {
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "description": "Output format: markdown (default) or json.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "search_web",
        "description": (
            "Search the web (DuckDuckGo), GitHub repositories, or Wikipedia articles "
            "and return numbered IMDF results with clickable @aN handles."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query string.",
                },
                "site": {
                    "type": "string",
                    "enum": ["duckduckgo", "github", "wikipedia"],
                    "description": "Search provider (default: duckduckgo).",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "description": "Output format: markdown (default) or json.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "discover_url",
        "description": (
            "Probe a URL for Accept: text/markdown, /llms.txt, /webagents.md, "
            "and matching Tier 2 site harnesses to produce an agent-readiness report."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Target URL to probe.",
                },
                "format": {
                    "type": "string",
                    "enum": ["json", "markdown"],
                    "description": "Output format: json (default) or markdown.",
                },
            },
            "required": ["url"],
        },
    },
]


def get_mcp_tools() -> List[Dict[str, Any]]:
    """Return tool definitions formatted for MCP ``tools/list``."""
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "inputSchema": tool["parameters"],
        }
        for tool in TOOL_DEFINITIONS
    ]


def get_openai_tools() -> List[Dict[str, Any]]:
    """Return tool definitions formatted for OpenAI / Chat Completions ``tools=[...]``."""
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["parameters"],
            },
        }
        for tool in TOOL_DEFINITIONS
    ]


def get_anthropic_tools() -> List[Dict[str, Any]]:
    """Return tool definitions formatted for Anthropic Messages API ``tools=[...]``."""
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "input_schema": tool["parameters"],
        }
        for tool in TOOL_DEFINITIONS
    ]


def _format_doc(doc: IMDFDocument, fmt: str = "markdown", *, compact: bool = True) -> str:
    if fmt.lower() == "json":
        return json.dumps(doc.to_dict(), indent=2)
    return doc.to_markdown(compact=compact)


class ToolDispatcher:
    """Executes native LLM / MCP tool calls against a stateful ``BrowserSession``."""

    def __init__(
        self,
        session: Optional[BrowserSession] = None,
        *,
        engine: Optional[ResolutionEngine] = None,
    ) -> None:
        if session is not None:
            self.session = session
        else:
            self.session = BrowserSession(
                engine=engine or ResolutionEngine(),
                state_path=None,
                auto_save=False,
            )

    def call(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        """Dispatch a tool call by *name* and return its string output."""
        args = dict(arguments or {})
        fmt = str(args.get("format", "markdown"))
        compact = bool(args.get("compact", True))

        if name == "open_url":
            url = str(args.get("url", "")).strip()
            if not url:
                raise ValueError("Missing required parameter: 'url'.")
            doc = self.session.open(
                url,
                tier=str(args.get("tier", "auto")),
                render_js=bool(args.get("render_js", False)),
            )
            return _format_doc(doc, fmt, compact=compact)

        if name == "click_action":
            action_id = str(args.get("action_id", "")).strip()
            if not action_id:
                raise ValueError("Missing required parameter: 'action_id'.")
            doc = self.session.click(
                action_id,
                render_js=bool(args.get("render_js", False)),
            )
            return _format_doc(doc, fmt, compact=compact)

        if name == "submit_form":
            form_id = str(args.get("form_id", "")).strip()
            if not form_id:
                raise ValueError("Missing required parameter: 'form_id'.")
            raw_vals = args.get("values") or {}
            values = {str(k): str(v) for k, v in raw_vals.items()}
            doc = self.session.submit(
                form_id,
                values,
                render_js=bool(args.get("render_js", False)),
            )
            return _format_doc(doc, fmt, compact=compact)

        if name == "list_actions":
            return json.dumps(self.session.list_actions(), indent=2)

        if name == "go_back":
            return _format_doc(self.session.back(), fmt, compact=compact)

        if name == "go_forward":
            return _format_doc(self.session.forward(), fmt, compact=compact)

        if name == "search_web":
            query = str(args.get("query", "")).strip()
            if not query:
                raise ValueError("Missing required parameter: 'query'.")
            doc = self.session.search(query, site=str(args.get("site", "duckduckgo")))
            return _format_doc(doc, fmt, compact=compact)

        if name == "discover_url":
            url = str(args.get("url", "")).strip()
            if not url:
                raise ValueError("Missing required parameter: 'url'.")
            report = self.session.engine.discover(url)
            disc_fmt = str(args.get("format", "json"))
            if disc_fmt.lower() == "markdown":
                return report.to_markdown()
            return json.dumps(report.to_dict(), indent=2)

        raise ValueError(f"Unknown tool: '{name}'.")


def dispatch_tool(
    name: str,
    arguments: Optional[Dict[str, Any]] = None,
    *,
    session: Optional[BrowserSession] = None,
) -> str:
    """Convenience wrapper to execute a single tool call."""
    return ToolDispatcher(session=session).call(name, arguments)
