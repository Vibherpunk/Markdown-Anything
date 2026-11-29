"""Unit tests for Markdown-Hub (md-hub) and site harness scaffolder."""

from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from markdown_anything import hub
from markdown_anything.generator import scaffold_harness
from tests.fakes import FakeHttpClient


class TestHubAndGenerator(unittest.TestCase):
    def test_hub_list_search_info_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = hub.main(["list", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        names = {h["name"] for h in data["harnesses"]}
        self.assertEqual(names, {"github", "hackernews", "wikipedia", "search"})

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = hub.main(["search", "wiki", "--json"])
        self.assertEqual(rc, 0)
        sdata = json.loads(buf.getvalue())
        self.assertEqual([h["name"] for h in sdata["harnesses"]], ["wikipedia"])

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = hub.main(["info", "github", "--json"])
        self.assertEqual(rc, 0)
        idata = json.loads(buf.getvalue())
        self.assertEqual(idata["name"], "github")
        self.assertTrue(idata["installed"])

    def test_scaffold_creates_valid_site_harness_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            result = scaffold_harness("docs.example.org", output_dir=Path(tmpdir))
            base = Path(result["directory"])
            self.assertTrue(base.is_dir())
            self.assertEqual(base.name, "site-harness")
            self.assertEqual(base.parent.name, "docs")

            expected_files = {"harness.py", "SKILL.md", "test_harness.py", "registry_entry.json"}
            self.assertEqual(set(result["files"].keys()), expected_files)
            for fname in expected_files:
                self.assertTrue((base / fname).is_file())

            # Validate registry_entry.json
            reg_entry = json.loads((base / "registry_entry.json").read_text(encoding="utf-8"))
            self.assertEqual(reg_entry["domains"], ["docs.example.org"])

            # Dynamically load and execute the generated SiteHarness!
            spec = importlib.util.spec_from_file_location("generated_harness", base / "harness.py")
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            harness_cls = getattr(mod, result["class_name"])
            self.assertTrue(harness_cls.matches("https://docs.example.org/getting-started"))

            client = FakeHttpClient()
            client.add_html(
                "https://docs.example.org/getting-started",
                "<html><head><title>Getting Started</title></head><body><h1>Start</h1></body></html>",
            )
            doc = harness_cls().resolve("https://docs.example.org/getting-started", client)
            self.assertEqual(doc.tier, "harness")
            self.assertEqual(doc.harness, result["name"])
            self.assertIn("# Start", doc.body)


if __name__ == "__main__":
    unittest.main()
