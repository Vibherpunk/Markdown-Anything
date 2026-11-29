"""Markdown-Hub CLI (``md-hub``): discover, inspect, and scaffold site harnesses."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

from .generator import scaffold_harness
from .harnesses import HarnessRegistry, create_default_registry


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2))


def _print_entries_table(entries: List[dict]) -> None:
    if not entries:
        print("No harnesses found.")
        return
    print("| Name | Version | Domains | Description |")
    print("| --- | --- | --- | --- |")
    for e in entries:
        domains = ", ".join(e.get("domains", []))
        print(
            f"| `{e.get('name')}` | {e.get('version', '1.0.0')} | {domains} | {e.get('description', '')} |"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="md-hub",
        description="Markdown-Hub: browse, search, inspect, and scaffold Tier 2 site harnesses.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List available site harnesses.")
    p_list.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    p_search = sub.add_parser("search", help="Search harnesses by name, domain, or capability.")
    p_search.add_argument("query", help="Search keyword.")
    p_search.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    p_info = sub.add_parser("info", help="Show detailed metadata for a harness.")
    p_info.add_argument("name", help="Harness name (e.g. github, hackernews, wikipedia, search).")
    p_info.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    p_scaffold = sub.add_parser(
        "scaffold",
        help="Scaffold a new <site>/site-harness/ directory for a domain.",
    )
    p_scaffold.add_argument("domain", help="Target domain (e.g. docs.python.org).")
    p_scaffold.add_argument(
        "--out",
        default=".",
        help="Output base directory (default: current directory).",
    )
    p_scaffold.add_argument("--name", default=None, help="Optional custom harness slug.")
    p_scaffold.add_argument("--overwrite", action="store_true", help="Overwrite existing files.")
    p_scaffold.add_argument("--json", action="store_true", dest="cmd_json", help="JSON output.")

    return parser


def main(
    argv: Optional[List[str]] = None,
    *,
    registry: Optional[HarnessRegistry] = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(args.json or getattr(args, "cmd_json", False))
    reg = registry or create_default_registry()

    if args.command == "list":
        entries = reg.list_entries()
        if as_json:
            _print_json({"harnesses": entries})
        else:
            _print_entries_table(entries)
        return 0

    if args.command == "search":
        entries = reg.search(args.query)
        if as_json:
            _print_json({"query": args.query, "harnesses": entries})
        else:
            _print_entries_table(entries)
        return 0

    if args.command == "info":
        info = reg.info(args.name)
        if info is None:
            err = {"error": f"Harness '{args.name}' not found."}
            if as_json:
                _print_json(err)
            else:
                print(err["error"], file=sys.stderr)
            return 1
        if as_json:
            _print_json(info)
        else:
            print(f"# Harness: `{info['name']}` (v{info.get('version', '1.0.0')})")
            print()
            print(info.get("description", ""))
            print()
            print(f"- **Domains:** {', '.join(info.get('domains', []))}")
            print(f"- **Capabilities:** {', '.join(info.get('capabilities', []))}")
            if info.get("skill_path"):
                print(f"- **Skill:** `{info['skill_path']}`")
            if info.get("module"):
                print(f"- **Module:** `{info['module']}`")
            print(f"- **Installed:** {'Yes' if info.get('installed') else 'No'}")
        return 0

    if args.command == "scaffold":
        try:
            result = scaffold_harness(
                args.domain,
                output_dir=Path(args.out),
                name=args.name,
                overwrite=args.overwrite,
            )
        except Exception as exc:
            if as_json:
                _print_json({"error": str(exc)})
            else:
                print(f"Error: {exc}", file=sys.stderr)
            return 1
        if as_json:
            _print_json(result)
        else:
            print(f"Scaffolded harness '{result['name']}' in {result['directory']}:")
            for fname, fpath in result["files"].items():
                print(f"  - {fname}: {fpath}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
