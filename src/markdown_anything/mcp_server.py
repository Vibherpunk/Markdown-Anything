"""Zero-dependency Model Context Protocol (MCP) stdio server for Markdown-Anything."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional, TextIO

from . import __version__
from .engine import ResolutionEngine
from .session import BrowserSession
from .tools import ToolDispatcher, get_mcp_tools

SUPPORTED_PROTOCOL_VERSION = "2024-11-05"


class MCPServer:
    """JSON-RPC 2.0 MCP server exposing Markdown-Anything tools over stdio."""

    def __init__(
        self,
        dispatcher: Optional[ToolDispatcher] = None,
        *,
        session: Optional[BrowserSession] = None,
        engine: Optional[ResolutionEngine] = None,
    ) -> None:
        if dispatcher is not None:
            self.dispatcher = dispatcher
        else:
            self.dispatcher = ToolDispatcher(session=session, engine=engine)

    def handle_message(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process a single parsed JSON-RPC 2.0 request/notification.

        Returns a JSON-RPC response dict, or ``None`` for notifications.
        """
        method = message.get("method")
        msg_id = message.get("id")
        params = message.get("params") or {}

        # Notifications carry no "id" and expect no response
        if msg_id is None and isinstance(method, str) and method.startswith("notifications/"):
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion") or SUPPORTED_PROTOCOL_VERSION
            return self._result(
                msg_id,
                {
                    "protocolVersion": str(client_version),
                    "capabilities": {"tools": {}},
                    "serverInfo": {
                        "name": "markdown-anything",
                        "version": __version__,
                    },
                },
            )

        if method == "ping":
            return self._result(msg_id, {})

        if method == "tools/list":
            return self._result(msg_id, {"tools": get_mcp_tools()})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(tool_name, str) or not tool_name:
                return self._error(msg_id, -32602, "Invalid params: missing tool 'name'.")
            try:
                text = self.dispatcher.call(tool_name, arguments)
                return self._result(
                    msg_id,
                    {
                        "content": [{"type": "text", "text": text}],
                        "isError": False,
                    },
                )
            except Exception as exc:
                return self._result(
                    msg_id,
                    {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                )

        if msg_id is None:
            return None

        return self._error(msg_id, -32601, f"Method not found: {method}")

    def serve_stdio(
        self,
        stdin: Optional[TextIO] = None,
        stdout: Optional[TextIO] = None,
    ) -> None:
        """Read newline-delimited JSON-RPC messages from *stdin* and write responses to *stdout*."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout

        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = self._error(None, -32700, f"Parse error: {exc}")
                out_stream.write(json.dumps(resp) + "\n")
                out_stream.flush()
                continue

            if not isinstance(message, dict):
                resp = self._error(None, -32600, "Invalid Request: expected JSON object.")
                out_stream.write(json.dumps(resp) + "\n")
                out_stream.flush()
                continue

            response = self.handle_message(message)
            if response is not None:
                out_stream.write(json.dumps(response) + "\n")
                out_stream.flush()

    @staticmethod
    def _result(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": code, "message": message},
        }


def run_mcp_server(
    *,
    session: Optional[BrowserSession] = None,
    engine: Optional[ResolutionEngine] = None,
) -> None:
    """Start the stdio MCP server."""
    MCPServer(session=session, engine=engine).serve_stdio()
