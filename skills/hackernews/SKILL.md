---
name: hackernews
description: Read Hacker News feeds (top, new, best, ask, show, jobs) and nested comment threads via Markdown-Anything's Tier 2 Hacker News harness.
---

# Hacker News Site Harness Skill

`md-anything` automatically activates the Tier 2 `hackernews` harness for `news.ycombinator.com`.

## Supported Routes

- **Top stories:** `md-anything open https://news.ycombinator.com/`
- **New / Best / Ask / Show / Jobs:** `md-anything open https://news.ycombinator.com/ask`
- **Pagination:** `md-anything click @next`
- **Nested comment thread:** `md-anything open https://news.ycombinator.com/item?id=123456`

## Output Structure

- Stories include numbered rankings, points, author, external article link (`@aN`), and comments link (`@aM`).
- Item threads render nested comments using indented Markdown blockquotes (`>`, `>>`, `>>>`).
