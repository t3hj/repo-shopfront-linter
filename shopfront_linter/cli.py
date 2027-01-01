"""Command line entry point: shopfront-linter check [path]."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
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
    parser.add_argument("--version", action="version",
                        version=f"shopfront-linter {__version__}")
    return parser


def _load_json(path, label):
    def _no_duplicates(pairs):
        # Duplicate keys: the parser kept the last disable
        # list and the reader saw the first.
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(
                    f"{label} {path} has a duplicate key {key!r}")
            obj[key] = value
        return obj

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"),
                          object_pairs_hook=_no_duplicates)
    except OSError as exc:
        raise ValueError(f"cannot read {label} {path}: {exc.strerror}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} {path} is not valid JSON: {exc.msg}")
    if not isinstance(data, dict):
        raise ValueError(f"{label} {path} must contain a JSON object")
    return data


def _main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if not 0 <= args.min_score <= 100:
        print("--min-score must be between 0 and 100", file=sys.stderr)
        return 2
    root = Path(args.path)
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        return 2

    metadata = {}
    if args.metadata:
        metadata.update(_load_json(args.metadata, "metadata file"))
    for key in ("description", "topics", "homepage", "repo"):
        value = getattr(args, key)
        if value:
            metadata[key] = value

    config_path = Path(args.config) if args.config else root / ".shopfront.json"
    disabled = []
    if args.config and not config_path.is_file():
        # An explicitly named config that does not exist was
        # silently ignored: a typo ran every check the user
        # believed they had disabled, or vice versa.
        print(f"config file not found: {config_path}", file=sys.stderr)
        return 2
    if not args.config and (config_path.exists()
                            or config_path.is_symlink()) \
            and not config_path.is_file():
        # The default config present but not a regular file
        # (a directory, a FIFO, a broken symlink) was
        # silently ignored the same way: the run reported
        # checks the config was meant to disable, with no
        # sign the config never loaded.
        print(f"config file is not a regular file: {config_path}",
              file=sys.stderr)
        return 2
    if config_path.is_file():
        config = _load_json(config_path, "config file")
        unknown = sorted(set(config) - {"disable", "metadata"})
        if unknown:
            print("unknown config key(s): " + ", ".join(unknown)
                  + " (expected 'disable' and 'metadata')", file=sys.stderr)
            return 2
        disabled = config.get("disable", [])
        if not isinstance(disabled, list) or not all(
                isinstance(item, str) for item in disabled):
            print("config 'disable' must be a list of check names",
                  file=sys.stderr)
            return 2
        if not isinstance(config.get("metadata", {}), dict):
            print("config 'metadata' must be a JSON object", file=sys.stderr)
            return 2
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


def main(argv=None) -> int:
    try:
        return _main(argv)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
