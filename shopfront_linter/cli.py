"""Command line entry point: shopfront-linter check [path]."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import format_markdown, format_text, lint


def build_parser():
    parser = argparse.ArgumentParser(
        prog="shopfront-linter",
        description="Lint how a repository presents itself: README, "
                    "description, topics, licence, social preview, stale claims.")
    parser.add_argument("path", nargs="?", default=".",
                        help="Repository root to check (default: .)")
    parser.add_argument("--description", default="",
                        help="GitHub repository description, if known")
    parser.add_argument("--topics", default="",
                        help="Comma-separated GitHub topics, if known")
    parser.add_argument("--homepage", default="",
                        help="Homepage URL from the repo sidebar, if known")
    parser.add_argument("--repo", default="",
                        help="owner/name, used to check badge targets")
    parser.add_argument("--metadata", default="",
                        help="JSON file with description/topics/homepage/repo")
    parser.add_argument("--config", default="",
                        help="JSON config file (default: .shopfront.json if present)")
    parser.add_argument("--format", choices=("text", "json", "markdown"),
                        default="text")
    parser.add_argument("--fail-on", choices=("error", "warning", "never"),
                        default="error",
                        help="Lowest severity that fails the run (default: error)")
    parser.add_argument("--min-score", type=int, default=0,
                        help="Fail if the score is below this (default: 0)")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.path)
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        return 2

    metadata = {}
    if args.metadata:
        metadata.update(json.loads(Path(args.metadata).read_text(encoding="utf-8")))
    for key in ("description", "topics", "homepage", "repo"):
        value = getattr(args, key)
        if value:
            metadata[key] = value

    config_path = Path(args.config) if args.config else root / ".shopfront.json"
    disabled = []
    if config_path.is_file():
        config = json.loads(config_path.read_text(encoding="utf-8"))
        disabled = config.get("disable", [])
        for key, value in config.get("metadata", {}).items():
            metadata.setdefault(key, value)

    report = lint(root, metadata=metadata, disabled=disabled)

    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    elif args.format == "markdown":
        print(format_markdown(report))
    else:
        print(format_text(report))

    if report.score < args.min_score:
        return 1
    if args.fail_on == "error" and report.errors:
        return 1
    if args.fail_on == "warning" and (report.errors or report.warnings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
