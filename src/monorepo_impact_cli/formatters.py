"""Output formatters for impact reports, release notes, and dependency graphs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from monorepo_impact_cli.models import (
    ChangeItem,
    DependencyGraph,
    ImpactReport,
    ServiceChanges,
)


def _format_change_item(item: ChangeItem, markdown: bool = False) -> str:
    verb = item.action.capitalize()
    if item.action == "modified" and item.old_value is not None and item.new_value is not None:
        core = f"{verb} `{item.name}` (`{item.old_value}` -> `{item.new_value}`)" if markdown else f"{verb} {item.name} ({item.old_value} -> {item.new_value})"
    else:
        core = f"{verb} `{item.name}`" if markdown else f"{verb} {item.name}"

    if item.breaking:
        prefix = "**[BREAKING]** " if markdown else "[BREAKING] "
        core = prefix + core
    return f"{core} ({item.file})"


def _repo_label(repo_root: str) -> str:
    return Path(repo_root).name or repo_root


def format_report_text(report: ImpactReport) -> str:
    lines: List[str] = [
        f"Monorepo Impact Analysis: {_repo_label(report.repo_root)}",
        f"Diff: {report.base_ref}..{report.head_ref}",
        (
            f"Summary: {report.total_files} file(s), "
            f"{len(report.changed_services)} changed service(s), "
            f"{len(report.impacted_services)} impacted downstream, "
            f"{len(report.breaking_changes)} breaking change(s)"
        ),
        "",
    ]

    if report.total_files == 0:
        lines.append("No changes detected.")
        return "\n".join(lines)

    lines.append("Directly Changed Services:")
    if not report.changed_services:
        lines.append("  (none)")
    for svc in report.changed_services:
        lines.append(f"  - {svc.service} ({len(svc.files)} file(s))")
        for item in svc.api_changes:
            lines.append(f"      [API] {_format_change_item(item)}")
        for item in svc.event_changes:
            lines.append(f"      [Event] {_format_change_item(item)}")
        for item in svc.config_changes:
            lines.append(f"      [Config] {_format_change_item(item)}")
        for path in sorted(set(svc.code_files)):
            lines.append(f"      [Code] {path}")
        for path in sorted(set(svc.doc_files)):
            lines.append(f"      [Docs] {path}")

    if report.other_changes:
        lines.append("")
        lines.append("Other Repository Changes:")
        for group in report.other_changes:
            lines.append(f"  - {group.service} ({len(group.files)} file(s))")
            for item in group.config_changes:
                lines.append(f"      [Config] {_format_change_item(item)}")
            for path in sorted(set(group.code_files)):
                lines.append(f"      [Code] {path}")
            for path in sorted(set(group.doc_files)):
                lines.append(f"      [Docs] {path}")

    lines.append("")
    lines.append("Potentially Impacted Downstream Services:")
    if not report.impacted_services:
        lines.append("  (none)")
    for impacted in report.impacted_services:
        hop_label = "direct" if impacted.hop == 1 else f"hop {impacted.hop}"
        lines.append(f"  - {impacted.service} ({hop_label})")
        for reason in impacted.reasons:
            lines.append(f"      why: {reason}")

    return "\n".join(lines)


def format_report_json(report: ImpactReport) -> str:
    return json.dumps(report.to_dict(), indent=2)


def format_report_markdown(report: ImpactReport) -> str:
    lines: List[str] = [
        f"## Impact Analysis: `{_repo_label(report.repo_root)}`",
        "",
        f"- **Diff:** `{report.base_ref}..{report.head_ref}`",
        f"- **Files changed:** {report.total_files}",
        f"- **Changed services:** {len(report.changed_services)}",
        f"- **Impacted downstream:** {len(report.impacted_services)}",
        f"- **Breaking changes:** {len(report.breaking_changes)}",
        "",
    ]

    if report.total_files == 0:
        lines.append("No changes detected.")
        return "\n".join(lines)

    lines.append("### Directly Changed Services")
    lines.append("")
    if not report.changed_services:
        lines.append("_None._")
        lines.append("")
    for svc in report.changed_services:
        lines.extend(_render_service_markdown(svc))

    if report.other_changes:
        lines.append("### Other Repository Changes")
        lines.append("")
        for group in report.other_changes:
            lines.extend(_render_service_markdown(group))

    lines.append("### Potentially Impacted Downstream Services")
    lines.append("")
    if not report.impacted_services:
        lines.append("_None._")
    else:
        for impacted in report.impacted_services:
            hop_label = "direct" if impacted.hop == 1 else f"hop {impacted.hop}"
            lines.append(f"- **`{impacted.service}`** ({hop_label})")
            for reason in impacted.reasons:
                lines.append(f"  - Why: {reason}")

    return "\n".join(lines).rstrip()


def _render_service_markdown(svc: ServiceChanges) -> List[str]:
    lines = [f"#### `{svc.service}` ({len(svc.files)} file(s))", ""]
    if svc.api_changes:
        lines.append("- **API**")
        for item in svc.api_changes:
            lines.append(f"  - {_format_change_item(item, markdown=True)}")
    if svc.event_changes:
        lines.append("- **Events**")
        for item in svc.event_changes:
            lines.append(f"  - {_format_change_item(item, markdown=True)}")
    if svc.config_changes:
        lines.append("- **Config**")
        for item in svc.config_changes:
            lines.append(f"  - {_format_change_item(item, markdown=True)}")
    if svc.code_files:
        lines.append("- **Code**")
        for path in sorted(set(svc.code_files)):
            lines.append(f"  - `{path}`")
    if svc.doc_files:
        lines.append("- **Docs**")
        for path in sorted(set(svc.doc_files)):
            lines.append(f"  - `{path}`")
    lines.append("")
    return lines


def format_release_notes(report: ImpactReport) -> str:
    """Render clean Markdown release notes grouped by service and category."""
    lines: List[str] = [
        f"# Release Notes: `{_repo_label(report.repo_root)}` (`{report.base_ref}..{report.head_ref}`)",
        "",
    ]

    if report.total_files == 0:
        lines.append("No changes in this diff.")
        return "\n".join(lines)

    if report.breaking_changes:
        lines.append("## Breaking Changes")
        lines.append("")
        for bc in report.breaking_changes:
            lines.append(
                f"- **`{bc['service']}`** ({bc['kind']}): removed `{bc['name']}` (`{bc['file']}`)"
            )
        lines.append("")

    if report.changed_services:
        lines.append("## Changes by Service")
        lines.append("")
        for svc in report.changed_services:
            lines.extend(_render_service_markdown(svc))

    if report.other_changes:
        lines.append("## Infrastructure & Shared Changes")
        lines.append("")
        for group in report.other_changes:
            lines.extend(_render_service_markdown(group))

    lines.append("## Potentially Impacted Downstream Services")
    lines.append("")
    if not report.impacted_services:
        lines.append("_No additional downstream services flagged._")
    else:
        for impacted in report.impacted_services:
            hop_label = "direct" if impacted.hop == 1 else f"hop {impacted.hop}"
            lines.append(f"- **`{impacted.service}`** ({hop_label})")
            for reason in impacted.reasons:
                lines.append(f"  - {reason}")

    return "\n".join(lines).rstrip()


def format_graph_text(graph: DependencyGraph) -> str:
    lines: List[str] = [
        f"Service Dependency Map: {_repo_label(graph.repo_root)}",
        f"Services ({len(graph.services)}):",
    ]
    for name in sorted(graph.services.keys()):
        node = graph.services[name]
        parts: List[str] = [node.kind]
        if node.routes:
            parts.append(f"{len(node.routes)} route(s)")
        if node.events:
            parts.append(f"{len(node.events)} event(s)")
        lines.append(f"  - {name} ({', '.join(parts)})")

    lines.append("")
    lines.append(f"Dependencies ({len(graph.edges)}):")
    if not graph.edges:
        lines.append("  (none)")
    for edge in sorted(graph.edges, key=lambda e: (e.source, e.target, e.kind, e.detail)):
        lines.append(f"  - {edge.source} -> {edge.target} [{edge.kind}]: {edge.detail}")

    return "\n".join(lines)


def format_graph_json(graph: DependencyGraph) -> str:
    return json.dumps(graph.to_dict(), indent=2)
