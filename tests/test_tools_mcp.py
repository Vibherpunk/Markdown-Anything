"""Offline unit tests for native LLM tool schemas, ToolDispatcher, and MCP stdio server."""

from __future__ import annotations

import io
import json
import unittest

from markdown_anything.engine import ResolutionEngine
from markdown_anything.mcp_server import MCPServer
from markdown_anything.tools import (
    ToolDispatcher,
    get_anthropic_tools,
    get_mcp_tools,
    get_openai_tools,
)
from tests.fakes import FakeHttpClient


def _build_demo_engine() -> ResolutionEngine:
    client = FakeHttpClient()
    client.add_html(
        "https://agent-demo.example.com/",
        """
        <html><head><title>Agent Demo</title></head><body>
          <h1>Agent Demo</h1>
          <a href="/docs">Read Docs</a>
          <form action="/search" method="GET" aria-label="Docs Search">
            <input name="q" type="search" required>
          </form>
        </body></html>
        """,
    )
    client.add_html(
        "https://agent-demo.example.com/docs",
        "<html><head><title>Docs</title></head><body><h1>Documentation</h1></body></html>",
    )
    client.add_html(
        "https://agent-demo.example.com/search?q=mcp",
        "<html><head><title>Search MCP</title></head><body><h1>MCP Results</h1></body></html>",
    )
    return ResolutionEngine(http_client=client)


class TestNativeTools(unittest.TestCase):
    def test_schema_formats_for_openai_anthropic_and_mcp(self) -> None:
        openai_tools = get_openai_tools()
        anthropic_tools = get_anthropic_tools()
        mcp_tools = get_mcp_tools()

        self.assertEqual(len(openai_tools), 8)
        self.assertEqual(len(anthropic_tools), 8)
        self.assertEqual(len(mcp_tools), 8)

        for t in openai_tools:
            self.assertEqual(t["type"], "function")
            self.assertIn("name", t["function"])
            self.assertIn("parameters", t["function"])

        for t in anthropic_tools:
            self.assertIn("name", t)
            self.assertIn("input_schema", t)

        for t in mcp_tools:
            self.assertIn("name", t)
            self.assertIn("inputSchema", t)

    def test_tool_dispatcher_stateful_flow(self) -> None:
        dispatcher = ToolDispatcher(engine=_build_demo_engine())

        md = dispatcher.call("open_url", {"url": "https://agent-demo.example.com/"})
        self.assertIn('format: "imdf/1.0"', md)
        self.assertIn("# Agent Demo", md)

        actions_json = json.loads(dispatcher.call("list_actions"))
        self.assertEqual(len(actions_json["actions"]), 1)
        self.assertEqual(len(actions_json["forms"]), 1)

        docs_md = dispatcher.call("click_action", {"action_id": "@a1"})
        self.assertIn("# Documentation", docs_md)

        back_md = dispatcher.call("go_back")
        self.assertIn("# Agent Demo", back_md)

        fwd_md = dispatcher.call("go_forward")
        self.assertIn("# Documentation", fwd_md)

        dispatcher.call("go_back")
        search_json = json.loads(
            dispatcher.call(
                "submit_form",
                {"form_id": "@f1", "values": {"q": "mcp"}, "format": "json"},
            )
        )
        self.assertIn("MCP Results", search_json["body"])

        disc = json.loads(
            dispatcher.call("discover_url", {"url": "https://agent-demo.example.com/"})
        )
        self.assertEqual(disc["recommended_tier"], "generic")


class TestMCPServer(unittest.TestCase):
    def test_stdio_jsonrpc_lifecycle_and_tool_calls(self) -> None:
        server = MCPServer(engine=_build_demo_engine())
        requests = [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "open_url",
                        "arguments": {"url": "https://agent-demo.example.com/"},
                    },
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "click_action",
                        "arguments": {"action_id": "@a99"},
                    },
                }
            ),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "unknown/method"}),
            "{not-valid-json",
        ]

        stdin = io.StringIO("\n".join(requests) + "\n")
        stdout = io.StringIO()
        server.serve_stdio(stdin=stdin, stdout=stdout)

        responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        # 7 responses (notifications/initialized produces no response)
        self.assertEqual(len(responses), 7)

        # 1: initialize
        self.assertEqual(responses[0]["id"], 1)
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "markdown-anything")

        # 2: ping
        self.assertEqual(responses[1]["id"], 2)
        self.assertEqual(responses[1]["result"], {})

        # 3: tools/list
        self.assertEqual(responses[2]["id"], 3)
        tool_names = {t["name"] for t in responses[2]["result"]["tools"]}
        self.assertIn("open_url", tool_names)
        self.assertIn("submit_form", tool_names)

        # 4: tools/call success
        self.assertEqual(responses[3]["id"], 4)
        self.assertFalse(responses[3]["result"]["isError"])
        self.assertIn("# Agent Demo", responses[3]["result"]["content"][0]["text"])

        # 5: tools/call missing action returns isError=True cleanly
        self.assertEqual(responses[4]["id"], 5)
        self.assertTrue(responses[4]["result"]["isError"])
        self.assertIn("@a99", responses[4]["result"]["content"][0]["text"])

        # 6: unknown method -> -32601
        self.assertEqual(responses[5]["id"], 6)
        self.assertEqual(responses[5]["error"]["code"], -32601)

        # 7: malformed JSON -> -32700
        self.assertEqual(responses[6]["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main()
