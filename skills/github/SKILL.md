---
name: github
description: Browse GitHub repositories, READMEs, issues, issue threads, pull requests, and repository search via Markdown-Anything's Tier 2 GitHub harness.
---

# GitHub Site Harness Skill

`md-anything` automatically activates the Tier 2 `github` harness for `github.com` URLs.

## Supported Routes

- **Repository + README:** `md-anything open https://github.com/owner/repo`
- **Issues list:** `md-anything open https://github.com/owner/repo/issues`
- **Issue thread + comments:** `md-anything open https://github.com/owner/repo/issues/42`
- **Pull requests:** `md-anything open https://github.com/owner/repo/pulls`
- **PR detail:** `md-anything open https://github.com/owner/repo/pull/7`
- **Repository search:** `md-anything search "imdf markdown" --site github`

## Tips

- Set `GITHUB_TOKEN` (or `GH_TOKEN`) to raise GitHub API rate limits.
- If the GitHub API rate-limits a request (`403`/`429`), `md-anything` automatically falls back to Tier 3 HTML-to-IMDF and logs a warning in YAML frontmatter.
