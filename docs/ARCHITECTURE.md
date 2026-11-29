# Markdown-Anything Architecture

Markdown-Anything turns any website into navigable, interactive Markdown (`IMDF v1.0`) for AI agents using a **3-Tier Resolution Engine**, stateful session navigation, a site-harness hub (`md-hub`), and an optional HTTP gateway.

---

## High-Level Pipeline

```text
                    URL / Agent Action
                           │
                           ▼
              ┌─────────────────────────┐
              │   ResolutionEngine      │
              │  (engine.py)            │
              └────────────┬────────────┘
                           │
         ┌─────────────────┼─────────────────┐
         ▼                 ▼                 ▼
  ┌─────────────┐   ┌─────────────┐   ┌─────────────┐
  │   Tier 1    │   │   Tier 2    │   │   Tier 3    │
  │   Native    │──▶│    Site     │──▶│   Generic   │
  │ text/md     │   │  Harnesses  │   │ html.parser │
  │ /llms.txt   │   │  (REST/DOM) │   │ (+Playwright│
  │/webagents.md│   │  fallback   │   │  optional)  │
  └──────┬──────┘   └──────┬──────┘   └──────┬──────┘
         └─────────────────┼─────────────────┘
                           ▼
              ┌─────────────────────────┐
              │ Sanitizer & Trust Layer │
              │ (sanitize.py + models)  │
              └────────────┬────────────┘
                           ▼
                    IMDF v1.0 Output
              (Markdown or --json payload)
```

---

## Components

### 1. 3-Tier Resolution Engine (`src/markdown_anything/engine.py`)

- **Tier 1 — Native (`resolvers/native.py`):**
  - Sends `Accept: text/markdown, text/plain;q=0.8, text/html;q=0.7`.
  - Directly ingests `text/markdown`, `/llms.txt`, `/llms-full.txt`, and `/webagents.md` responses.
  - Extracts Markdown links as deterministic `@a1..@aN` affordances.
- **Tier 2 — Site Harnesses (`harnesses/` + `registry.json`):**
  - `SiteHarness` abstract base class + `HarnessRegistry` with wildcard domain matching (`*.wikipedia.org`).
  - Built-in harnesses:
    - `github`: Repositories, READMEs, issues, issue threads, pull requests, and repo search via the GitHub REST API.
    - `hackernews`: Top/new/best/ask/show/jobs feeds with pagination and nested comment threads via the HN Firebase API.
    - `wikipedia`: Articles with MediaWiki headings converted to Markdown (`==` → `##`) and full-text search via the MediaWiki API.
    - `search`: DuckDuckGo HTML search with numbered results and `/l/?uddg=` redirect unwrapping.
  - **Automatic Fallback:** If a Tier 2 harness encounters a rate limit (`403`/`429`), API failure, or unsupported route, `ResolutionEngine` records a warning and seamlessly falls back to Tier 1 / Tier 3.
- **Tier 3 — Generic HTML-to-IMDF (`resolvers/generic.py`):**
  - Zero-dependency pure-Python `html.parser` converter supporting headings, paragraphs, nested lists, fenced code blocks, blockquotes, GFM tables, images, links, pagination hints (`@next`/`@prev`), and typed forms (`input`, `select`/`option`, `textarea`).
  - Supports optional Playwright headless JS rendering (`--render-js`) via `http_client.py`.

### 2. Agent-Readiness Discovery (`discover <url>`)

`ResolutionEngine.discover(url)` probes four signals:

1. `Accept: text/markdown` content negotiation on the target URL.
2. `/llms.txt` at the origin root.
3. `/webagents.md` at the origin root.
4. Matching Tier 2 harness in `HarnessRegistry`.

It computes a 0–100 `agent_readiness_score` and `recommended_tier`.

### 3. Stateful Navigation & CLI (`session.py`, `cli.py`)

- `BrowserSession` maintains a persistent JSON session file (`.md-anything-session.json` by default) with full `back`/`forward` history.
- `click @aN` resolves and opens link/pagination affordances.
- `submit @fN key=value ...` merges default/hidden fields, validates required fields, and executes either `GET` query navigation or `POST` form submission.
- `md-anything repl` launches an interactive stateful REPL (`cmd.Cmd`).

### 4. Markdown-Hub & Scaffolder (`hub.py`, `generator.py`)

- `md-hub list | search | info | scaffold` enables discovery and creation of community Tier 2 site harnesses.
- `scaffold <domain>` creates `<site>/site-harness/` containing `harness.py`, `SKILL.md`, `test_harness.py`, and `registry_entry.json`.

### 5. Optional FastAPI HTTP Gateway (`server.py`)

- Exposes `GET /health`, `GET /harnesses`, `GET /md`, `GET /discover`, and stateful `POST /session/{open,click,submit}` endpoints.
- Lazily imports `fastapi` / `uvicorn` so the core package stays zero-dependency.
