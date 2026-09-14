"""Command-line interface for monorepo-impact-cli."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from monorepo_impact_cli import __version__
from monorepo_impact_cli.analyzer import analyze_repository
from monorepo_impact_cli.discovery import build_dependency_graph
from monorepo_impact_cli.formatters import (
    format_graph_json,
    format_graph_text,
    format_release_notes,
    format_report_json,
    format_report_markdown,
    format_report_text,
)
from monorepo_impact_cli.git_utils import GitError, resolve_repo_root


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="monorepo-impact-cli",
        description="Impact-aware git diff analyzer and release-notes generator for microservices monorepos.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze_parser = subparsers.add_parser(
        "analyze",
        help="Analyze a git diff and report changed services, downstream impact, and release notes.",
    )
    analyze_parser.add_argument(
        "repo",
        nargs="?",
        default=".",
        help="Path to the monorepo git repository (default: current directory).",
    )
    analyze_parser.add_argument(
        "--base",
        default=None,
        help="Base git ref (e.g. main, HEAD~1, commit SHA). Defaults to HEAD.",
    )
    analyze_parser.add_argument(
        "--head",
        default=None,
        help="Head git ref. Defaults to working tree when omitted.",
    )
    analyze_parser.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="Output format (default: text).",
    )
    analyze_parser.add_argument(
        "--release-notes",
        action="store_true",
        help="Output Markdown release notes grouped by service and category.",
    )
    analyze_parser.add_argument(
        "--fail-on-breaking",
        action="store_true",
        help="Exit with code 1 if any API route, event channel, or config/env key is removed.",
    )

    map_parser = subparsers.add_parser(
        "map",
        help="Print the detected service dependency graph.",
    )
    map_parser.add_argument(
        "repo",
        nargs="?",
        default=".",
        help="Path to the monorepo git repository (default: current directory).",
    )
    map_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "analyze":
            report = analyze_repository(
                Path(args.repo),
                base_ref=args.base,
                head_ref=args.head,
            )
            if args.release_notes:
                output = format_release_notes(report)
            elif args.format == "json":
                output = format_report_json(report)
            elif args.format == "markdown":
                output = format_report_markdown(report)
            else:
                output = format_report_text(report)
            print(output)
            if args.fail_on_breaking and report.has_breaking_changes:
                return 1
            return 0

        if args.command == "map":
            repo_root = resolve_repo_root(Path(args.repo))
            graph = build_dependency_graph(repo_root)
            if args.format == "json":
                print(format_graph_json(graph))
            else:
                print(format_graph_text(graph))
            return 0

    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    parser.error(f"Unknown command: {args.command}")
    return 2
