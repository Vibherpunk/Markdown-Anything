"""ASGI unit tests for the optional FastAPI HTTP gateway (no httpx required)."""

from __future__ import annotations

import asyncio
import json
import unittest
from typing import Any, Dict, Optional, Tuple

from markdown_anything.engine import ResolutionEngine
from tests.fakes import FakeHttpClient

try:
    import fastapi  # noqa: F401

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


async def _asgi_request(
    app: Any,
    method: str,
    path: str,
    *,
    query_string: str = "",
    json_body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    body_bytes = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    headers = []
    if json_body is not None:
        headers.append((b"content-type", b"application/json"))
        headers.append((b"content-length", str(len(body_bytes)).encode("ascii")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("ascii"),
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
    }

    sent_body = False

    async def receive() -> Dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    status_code = 500
    resp_headers: Dict[str, str] = {}
    chunks = []

    async def send(message: Dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


@unittest.skipUnless(HAS_FASTAPI, "fastapi is not installed")
class TestFastAPIGateway(unittest.TestCase):
    def setUp(self) -> None:
        from markdown_anything.server import create_app

        client = FakeHttpClient()
        client.add_html(
            "https://demo.example.com/",
            """
            <html><head><title>Demo Home</title></head><body>
              <h1>Demo Home</h1>
              <a href="/next-page">Next Page</a>
              <form action="/search" method="GET" aria-label="Search">
                <input name="q" type="search" required>
              </form>
            </body></html>
            """,
        )
        client.add_html(
            "https://demo.example.com/next-page",
            "<html><head><title>Next Page</title></head><body><h1>Arrived!</h1></body></html>",
        )
        client.add_html(
            "https://demo.example.com/search?q=imdf",
            "<html><head><title>Search IMDF</title></head><body><h1>Found IMDF</h1></body></html>",
        )
        self.app = create_app(engine=ResolutionEngine(http_client=client))

    def test_health_and_harnesses(self) -> None:
        status, _, body = asyncio.run(_asgi_request(self.app, "GET", "/health"))
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["format"], "imdf/1.0")

        status, _, body = asyncio.run(_asgi_request(self.app, "GET", "/harnesses"))
        self.assertEqual(status, 200)
        names = {h["name"] for h in json.loads(body)["harnesses"]}
        self.assertIn("github", names)
        self.assertIn("wikipedia", names)

    def test_md_and_discover_endpoints(self) -> None:
        status, headers, body = asyncio.run(
            _asgi_request(self.app, "GET", "/md", query_string="url=https://demo.example.com/")
        )
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", headers.get("content-type", ""))
        text = body.decode("utf-8")
        self.assertIn('format: "imdf/1.0"', text)
        self.assertIn("# Demo Home", text)

        status, _, body = asyncio.run(
            _asgi_request(
                self.app,
                "GET",
                "/discover",
                query_string="url=https://demo.example.com/",
            )
        )
        self.assertEqual(status, 200)
        report = json.loads(body)
        self.assertEqual(report["recommended_tier"], "generic")

    def test_stateful_session_open_click_submit(self) -> None:
        status, _, body = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/session/open",
                json_body={"session_id": "agent-1", "url": "https://demo.example.com/"},
            )
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["document"]["title"], "Demo Home")

        status, _, body = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/session/click",
                json_body={"session_id": "agent-1", "action_id": "@next"},
            )
        )
        self.assertEqual(status, 200)
        self.assertIn("Arrived!", json.loads(body)["document"]["body"])

        # Re-open home and submit form @f1
        asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/session/open",
                json_body={"session_id": "agent-1", "url": "https://demo.example.com/"},
            )
        )
        status, _, body = asyncio.run(
            _asgi_request(
                self.app,
                "POST",
                "/session/submit",
                json_body={"session_id": "agent-1", "form_id": "@f1", "values": {"q": "imdf"}},
            )
        )
        self.assertEqual(status, 200)
        self.assertIn("Found IMDF", json.loads(body)["document"]["body"])


if __name__ == "__main__":
    unittest.main()
