"""Site harness scaffolder generating <site>/site-harness/ bundles."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional


def _slugify_site(domain: str, explicit_name: Optional[str] = None) -> str:
    raw = (explicit_name or domain).strip().lower()
    raw = re.sub(r"^https?://", "", raw)
    raw = raw.split("/", 1)[0]
    raw = re.sub(r"^www\.", "", raw)
    if not explicit_name and "." in raw:
        raw = raw.split(".", 1)[0]
    slug = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    return slug or "custom_site"


def _clean_domain(domain: str) -> str:
    d = domain.strip().lower()
    d = re.sub(r"^https?://", "", d)
    return d.split("/", 1)[0]


def _class_name(slug: str) -> str:
    parts = [p.capitalize() for p in slug.split("_") if p]
    return "".join(parts) + "Harness"


def scaffold_harness(
    domain: str,
    *,
    output_dir: Path | str = ".",
    name: Optional[str] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Generate a ``<site>/site-harness/`` scaffold for *domain*.

    Creates:
    - ``harness.py``
    - ``SKILL.md``
    - ``test_harness.py``
    - ``registry_entry.json``
    """
    clean_dom = _clean_domain(domain)
    if not clean_dom:
        raise ValueError("Domain must not be empty.")
    site_slug = _slugify_site(clean_dom, explicit_name=name)
    cls_name = _class_name(site_slug)

    base_dir = Path(output_dir) / site_slug / "site-harness"
    if base_dir.exists() and not overwrite:
        raise FileExistsError(
            f"Scaffold directory already exists: {base_dir} (pass --overwrite to replace)"
        )
    base_dir.mkdir(parents=True, exist_ok=True)

    harness_py = f'''"""Tier 2 Site Harness for {clean_dom}."""

from __future__ import annotations

import urllib.parse

from markdown_anything.harnesses.base import HarnessError, SiteHarness
from markdown_anything.http_client import HttpClient
from markdown_anything.models import Action, IMDFDocument, ResolutionTier
from markdown_anything.resolvers.generic import html_to_imdf


class {cls_name}(SiteHarness):
    """Structured IMDF site harness for ``{clean_dom}``."""

    name = "{site_slug}"
    version = "0.1.0"
    description = "Structured IMDF harness for {clean_dom}."
    domains = ("{clean_dom}",)
    capabilities = ("page",)

    def resolve(self, url: str, http_client: HttpClient) -> IMDFDocument:
        resp = http_client.get(url)
        if resp.status in {{403, 429}}:
            raise HarnessError(
                f"{clean_dom} rate-limited (HTTP {{resp.status}}).",
                status=resp.status,
                rate_limited=True,
            )
        if resp.status >= 400:
            raise HarnessError(
                f"{clean_dom} returned HTTP {{resp.status}}.",
                status=resp.status,
            )

        # TODO: Replace with site-specific API or DOM extraction logic.
        fallback = html_to_imdf(resp.text, resp.url or url, status=resp.status)
        return IMDFDocument(
            url=fallback.url,
            title=fallback.title,
            tier=ResolutionTier.HARNESS.value,
            harness=self.name,
            status=resp.status,
            body=fallback.body,
            actions=fallback.actions,
            forms=fallback.forms,
        )
'''

    skill_md = f"""---
name: {site_slug}
description: Navigate and interact with {clean_dom} using Markdown-Anything's Tier 2 site harness.
---

# {cls_name} (`{clean_dom}`)

Use `md-anything` to browse `{clean_dom}` as clean, navigable IMDF v1.0 Markdown.

## Quick Commands

```bash
md-anything open https://{clean_dom}
md-anything actions
md-anything click @a1
```

## Capabilities

- Domain: `{clean_dom}`
- Tier: `harness` (`{site_slug}`)
- Output: IMDF v1.0 with YAML frontmatter, hash-tagged trust boundaries, and `@aN` / `@fN` affordances.
"""

    test_harness_py = f'''"""Offline unit tests for {cls_name}."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

from markdown_anything.http_client import HttpResponse


class _StubHttpClient:
    def __init__(self, html: str) -> None:
        self._html = html

    def get(self, url: str, **_kwargs) -> HttpResponse:
        return HttpResponse(
            url=url,
            status=200,
            headers={{"content-type": "text/html; charset=utf-8"}},
            text=self._html,
        )


def _load_harness_class():
    harness_path = Path(__file__).parent / "harness.py"
    spec = importlib.util.spec_from_file_location("{site_slug}_harness", harness_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "{cls_name}")


class Test{cls_name}(unittest.TestCase):
    def test_matches_domain(self) -> None:
        cls = _load_harness_class()
        self.assertTrue(cls.matches("https://{clean_dom}/"))
        self.assertFalse(cls.matches("https://unrelated.example.org/"))

    def test_resolve_basic(self) -> None:
        cls = _load_harness_class()
        harness = cls()
        client = _StubHttpClient("<html><head><title>Demo</title></head><body><h1>Hello</h1></body></html>")
        doc = harness.resolve("https://{clean_dom}/", client)
        self.assertEqual(doc.tier, "harness")
        self.assertEqual(doc.harness, "{site_slug}")
        self.assertIn("# Hello", doc.body)


if __name__ == "__main__":
    unittest.main()
'''

    registry_entry = {
        "name": site_slug,
        "version": "0.1.0",
        "description": f"Structured IMDF harness for {clean_dom}.",
        "domains": [clean_dom],
        "capabilities": ["page"],
        "skill_path": f"{site_slug}/site-harness/SKILL.md",
        "module": f"{site_slug}.site_harness.harness:{cls_name}",
    }

    files = {
        "harness.py": harness_py,
        "SKILL.md": skill_md,
        "test_harness.py": test_harness_py,
        "registry_entry.json": json.dumps(registry_entry, indent=2) + "\n",
    }

    created_paths: Dict[str, str] = {}
    for fname, content in files.items():
        fpath = base_dir / fname
        fpath.write_text(content, encoding="utf-8")
        created_paths[fname] = str(fpath)

    return {
        "name": site_slug,
        "class_name": cls_name,
        "domain": clean_dom,
        "directory": str(base_dir),
        "files": created_paths,
    }
