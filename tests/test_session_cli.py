"""Unit tests for stateful BrowserSession and md-anything CLI."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from markdown_anything import cli
from markdown_anything.engine import ResolutionEngine
from markdown_anything.http_client import HttpResponse
from markdown_anything.session import BrowserSession, SessionError
from tests.fakes import FakeHttpClient


class TestBrowserSessionAndCLI(unittest.TestCase):
    def _build_engine(self) -> tuple[ResolutionEngine, FakeHttpClient]:
        client = FakeHttpClient()
        client.add_html(
            "https://shop.example.com/",
            """
            <html><head><title>Shop Home</title></head><body>
              <h1>Welcome</h1>
              <a href="/catalog">Catalog</a>
              <form action="/search" method="GET" aria-label="Product Search">
                <input name="q" type="search" required>
                <input type="hidden" name="ref" value="home">
              </form>
              <form action="/feedback" method="POST" aria-label="Feedback">
                <input name="email" type="email" required>
                <textarea name="msg" required></textarea>
              </form>
            </body></html>
            """,
        )
        client.add_html(
            "https://shop.example.com/catalog",
            "<html><head><title>Catalog</title></head><body><h1>Catalog</h1></body></html>",
        )
        client.add_html(
            "https://shop.example.com/search?q=keyboard&ref=home",
            "<html><head><title>Search: keyboard</title></head><body><h1>Results for keyboard</h1></body></html>",
        )
        client.routes["https://shop.example.com/feedback"] = lambda url, method, _h, data: HttpResponse(
            url=url,
            status=200,
            headers={"content-type": "text/html"},
            text=f"<html><head><title>Thanks</title></head><body><h1>Received from {data['email']}</h1></body></html>",
        )
        return ResolutionEngine(http_client=client), client

    def test_session_persistence_history_and_forms(self) -> None:
        engine, _ = self._build_engine()
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "session.json"
            sess = BrowserSession(engine=engine, state_path=state_file)

            doc1 = sess.open("https://shop.example.com/")
            self.assertEqual(doc1.title, "Shop Home")
            self.assertTrue(state_file.exists())

            doc2 = sess.click("@a1")
            self.assertEqual(doc2.title, "Catalog")

            # Reload from disk into a fresh session instance
            reloaded = BrowserSession(engine=engine, state_path=state_file)
            self.assertEqual(reloaded.current.title, "Catalog")

            back_doc = reloaded.back()
            self.assertEqual(back_doc.title, "Shop Home")

            fwd_doc = reloaded.forward()
            self.assertEqual(fwd_doc.title, "Catalog")

            reloaded.back()

            # Required-field validation
            with self.assertRaises(SessionError) as ctx:
                reloaded.submit("@f1", {})
            self.assertIn("q", str(ctx.exception))

            # GET form submission merges hidden fields
            search_doc = reloaded.submit("@f1", {"q": "keyboard"})
            self.assertIn("Results for keyboard", search_doc.body)

            reloaded.back()
            # POST form submission
            post_doc = reloaded.submit("@f2", {"email": "a@b.com", "msg": "Great!"})
            self.assertIn("Received from a@b.com", post_doc.body)

    def test_cli_open_click_actions_back_forward_json(self) -> None:
        engine, _ = self._build_engine()
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = str(Path(tmpdir) / "cli-session.json")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(
                    ["--session", state_file, "open", "https://shop.example.com/", "--json"],
                    engine=engine,
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["format"], "imdf/1.0")
            self.assertEqual(payload["title"], "Shop Home")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["--session", state_file, "actions", "--json"], engine=engine)
            self.assertEqual(rc, 0)
            actions_payload = json.loads(buf.getvalue())
            self.assertEqual(len(actions_payload["actions"]), 1)
            self.assertEqual(len(actions_payload["forms"]), 2)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["--session", state_file, "click", "@a1", "--json"], engine=engine)
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["title"], "Catalog")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["--session", state_file, "back", "--json"], engine=engine)
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["title"], "Shop Home")


if __name__ == "__main__":
    unittest.main()
