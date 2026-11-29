# Contributing to Markdown-Anything

Thank you for contributing to **Markdown-Anything**!

## Development Setup

```bash
git clone https://github.com/Vibherpunk/Markdown-Anything.git
cd Markdown-Anything
pip install -e ".[dev]"
```

## Running Tests

All unit tests run completely offline without network access:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Contributing a Tier 2 Site Harness

1. Scaffold a new site harness with `md-hub`:
   ```bash
   md-hub scaffold example.com --out ./my-harnesses
   ```
2. Implement `resolve(self, url, http_client)` in `harness.py`, raising `HarnessError(..., rate_limited=True)` on `403`/`429` so `ResolutionEngine` automatically falls back to Tier 3.
3. Add deterministic offline unit tests in `test_harness.py`.
4. Document agent usage in `SKILL.md` and register metadata in `src/markdown_anything/harnesses/registry.json`.
5. Keep the core package zero-dependency (Python 3.10+ standard library only).

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
