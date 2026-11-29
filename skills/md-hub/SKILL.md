---
name: md-hub
description: Discover, inspect, and scaffold Tier 2 site harnesses for Markdown-Anything using md-hub.
---

# Markdown-Hub (`md-hub`) Skill

Use `md-hub` to explore installed Tier 2 site harnesses or scaffold new site harnesses for any web domain.

## Commands

```bash
# List all registered site harnesses
md-hub list

# Search harnesses by keyword, domain, or capability
md-hub search wiki

# Inspect a specific harness
md-hub info github --json

# Scaffold a new <site>/site-harness/ directory
md-hub scaffold docs.python.org --out ./harnesses
```

## Scaffolded Files

Running `md-hub scaffold <domain>` creates `<site>/site-harness/` containing:

- `harness.py` — `SiteHarness` subclass ready for API/DOM extraction
- `SKILL.md` — Agent skill guide for the new domain
- `test_harness.py` — Offline `unittest` suite
- `registry_entry.json` — Registry metadata block
