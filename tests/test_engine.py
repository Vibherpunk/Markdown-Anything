"""Unit tests for the 3-Tier Resolution Engine, fallback, and discover()."""

from __future__ import annotations

import unittest

from markdown_anything.engine import ResolutionEngine
from tests.fakes import FakeHttpClient


class TestResolutionEngine(unittest.TestCase):
    def test_tier1_native_resolution(self) -> None:
        client = FakeHttpClient()
        client.add_markdown(
            "https://native.example.com/docs",
            "# Native Docs\n\nWelcome to [Home](/).\n",
        )
        engine = ResolutionEngine(http_client=client)
        doc = engine.resolve("https://native.example.com/docs")
        self.assertEqual(doc.tier, "native")
        self.assertIsNone(doc.harness)
        self.assertEqual(doc.title, "Native Docs")

    def test_tier2_fallback_to_tier3_on_rate_limit(self) -> None:
        client = FakeHttpClient()
        # GitHub API rate-limits with 429
        client.add_json(
            "https://api.github.com/repos/org/demo",
            {"message": "rate limit exceeded"},
            status=429,
        )
        # Fallback HTML page succeeds
        client.add_html(
            "https://github.com/org/demo",
            "<html><head><title>org/demo</title></head><body><h1>org/demo</h1><p>Fallback HTML</p></body></html>",
        )
        engine = ResolutionEngine(http_client=client)
        doc = engine.resolve("https://github.com/org/demo")

        self.assertEqual(doc.tier, "generic")
        self.assertIsNone(doc.harness)
        self.assertIn("Fallback HTML", doc.body)
        self.assertTrue(any("rate-limited" in w for w in doc.warnings))

    def test_tier3_generic_html_resolution(self) -> None:
        client = FakeHttpClient()
        client.add_html(
            "https://plain.example.com/post",
            "<html><head><title>Plain Post</title></head><body><h1>Hello</h1><a href='/next'>Next</a></body></html>",
        )
        engine = ResolutionEngine(http_client=client)
        doc = engine.resolve("plain.example.com/post")
        self.assertEqual(doc.tier, "generic")
        self.assertEqual(doc.url, "https://plain.example.com/post")
        self.assertEqual(doc.get_action("@next").url, "https://plain.example.com/next")

    def test_discover_agent_readiness_report(self) -> None:
        client = FakeHttpClient()
        client.add_markdown("https://agent.example.com/page", "# Hello")
        client.add_markdown(
            "https://agent.example.com/llms.txt",
            "# llms.txt\n- /docs\n",
            content_type="text/plain",
        )
        client.add_markdown(
            "https://agent.example.com/webagents.md",
            "# WebAgents\n",
            content_type="text/markdown",
        )
        engine = ResolutionEngine(http_client=client)
        report = engine.discover("https://agent.example.com/page")

        self.assertTrue(report.supports_markdown)
        self.assertTrue(report.has_llms_txt)
        self.assertTrue(report.has_webagents_md)
        self.assertIsNone(report.matched_harness)
        self.assertEqual(report.recommended_tier, "native")
        self.assertEqual(report.agent_readiness_score, 100)
        self.assertIn("Agent-Readiness Report", report.to_markdown())

    def test_discover_detects_tier2_harness(self) -> None:
        client = FakeHttpClient()
        client.add_html("https://github.com/Vibherpunk/Markdown-Anything", "<html><body>GH</body></html>")
        engine = ResolutionEngine(http_client=client)
        report = engine.discover("https://github.com/Vibherpunk/Markdown-Anything")
        self.assertFalse(report.supports_markdown)
        self.assertEqual(report.matched_harness, "github")
        self.assertEqual(report.recommended_tier, "harness")


if __name__ == "__main__":
    unittest.main()
