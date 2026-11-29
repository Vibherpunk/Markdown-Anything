---
name: wikipedia
description: Read Wikipedia articles with clean Markdown headings and run Wikipedia searches via Markdown-Anything's Tier 2 Wikipedia harness.
---

# Wikipedia Site Harness Skill

`md-anything` automatically activates the Tier 2 `wikipedia` harness for any `*.wikipedia.org` domain (e.g. `en.wikipedia.org`, `fr.wikipedia.org`).

## Supported Routes

- **Article:** `md-anything open https://en.wikipedia.org/wiki/Markdown`
- **Search:** `md-anything search "Markdown" --site wikipedia`
- **Refine search on page:** `md-anything submit @f1 search="YAML"`

## Output Structure

- MediaWiki section headings (`== History ==`) are converted to standard Markdown headings (`## History`).
- Related article links are emitted as deterministic `@a1..@aN` affordances.
