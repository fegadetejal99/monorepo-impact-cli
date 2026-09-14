"""Impact analyzer tying git diffs, contract extractors, and dependency graphs together."""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from monorepo_impact_cli.discovery import (
    attribute_file_to_service,
    build_dependency_graph,
)
from monorepo_impact_cli.extractors import (
    extract_api_routes,
    extract_config_keys,
    extract_event_channels,
    is_config_file,
    is_doc_file,
    normalize_route_path,
)
from monorepo_impact_cli.git_utils import (
    RawFileDiff,
    get_diff_files,
    read_file_at_ref,
    resolve_repo_root,
)
from monorepo_impact_cli.models import (
    ChangeItem,
    ChangedFile,
    DependencyGraph,
    ImpactedService,
    ImpactReport,
    ServiceChanges,
)

_MAX_IMPACT_HOPS = 2
_EDGE_ROUTE_RE = re.compile(r"calls/routes '([^']+)'")


def _route_matches_edge(route_path: str, edge_path: str) -> bool:
    norm_route = normalize_route_path(route_path)
    norm_edge = normalize_route_path(edge_path)
    if norm_route == norm_edge:
        return True
    # Gateway prefix match (e.g. '/api/tasks' covers '/api/tasks/{param}')
    if norm_edge.count("/") == 2 and norm_route.startswith(norm_edge + "/"):
        return True
    return False


def _diff_routes(
    rel_path: str,
    base_content: str,
    head_content: str,
) -> List[ChangeItem]:
    base_routes = {r.signature: r for r in extract_api_routes(rel_path, base_content)}
    head_routes = {r.signature: r for r in extract_api_routes(rel_path, head_content)}
    items: List[ChangeItem] = []

    for sig in sorted(base_routes.keys() - head_routes.keys()):
        items.append(
            ChangeItem(
                kind="api",
                action="removed",
                name=sig,
                file=rel_path,
                detail="API route removed",
                breaking=True,
            )
        )
    for sig in sorted(head_routes.keys() - base_routes.keys()):
        items.append(
            ChangeItem(
                kind="api",
                action="added",
                name=sig,
                file=rel_path,
                detail="API route added",
                breaking=False,
            )
        )
    return items


def _diff_events(
    rel_path: str,
    base_content: str,
    head_content: str,
) -> List[ChangeItem]:
    def _collapse(content: str) -> Dict[str, Set[str]]:
        grouped: Dict[str, Set[str]] = {}
        for ev in extract_event_channels(rel_path, content):
            grouped.setdefault(ev.name, set()).add(ev.role)
        return grouped

    base_events = _collapse(base_content)
    head_events = _collapse(head_content)
    items: List[ChangeItem] = []

    for name in sorted(base_events.keys() - head_events.keys()):
        roles = "/".join(sorted(base_events[name]))
        items.append(
            ChangeItem(
                kind="event",
                action="removed",
                name=name,
                file=rel_path,
                detail=f"Event channel removed ({roles})",
                breaking=True,
            )
        )
    for name in sorted(head_events.keys() - base_events.keys()):
        roles = "/".join(sorted(head_events[name]))
        items.append(
            ChangeItem(
                kind="event",
                action="added",
                name=name,
                file=rel_path,
                detail=f"Event channel added ({roles})",
                breaking=False,
            )
        )
    return items


def _diff_config(
    rel_path: str,
    base_content: str,
    head_content: str,
) -> List[ChangeItem]:
    base_cfg = {c.key: c for c in extract_config_keys(rel_path, base_content)}
    head_cfg = {c.key: c for c in extract_config_keys(rel_path, head_content)}
    items: List[ChangeItem] = []

    for key in sorted(base_cfg.keys() - head_cfg.keys()):
        items.append(
            ChangeItem(
                kind="config",
                action="removed",
                name=key,
                file=rel_path,
                old_value=base_cfg[key].value,
                detail="Config/env key removed",
                breaking=True,
            )
        )
    for key in sorted(head_cfg.keys() - base_cfg.keys()):
        items.append(
            ChangeItem(
                kind="config",
                action="added",
                name=key,
                file=rel_path,
                new_value=head_cfg[key].value,
                detail="Config/env key added",
                breaking=False,
            )
        )
    for key in sorted(base_cfg.keys() & head_cfg.keys()):
        old_val = base_cfg[key].value
        new_val = head_cfg[key].value
        if old_val != new_val:
            items.append(
                ChangeItem(
                    kind="config",
                    action="modified",
                    name=key,
                    file=rel_path,
                    old_value=old_val,
                    new_value=new_val,
                    detail="Config/env value updated",
                    breaking=False,
                )
            )
    return items


def _build_change_reasons_for_edge(
    changed_svc: ServiceChanges,
    consumer: str,
    edge_kind: str,
    edge_detail: str,
) -> List[str]:
    reasons: List[str] = []

    # Exact API route matches
    if changed_svc.api_changes and edge_kind == "route":
        edge_match = _EDGE_ROUTE_RE.search(edge_detail)
        edge_path = edge_match.group(1) if edge_match else ""
        for item in changed_svc.api_changes:
            parts = item.name.split(" ", 1)
            route_path = parts[1] if len(parts) == 2 else item.name
            if edge_path and _route_matches_edge(route_path, edge_path):
                label = f"{item.action} route '{item.name}'"
                if item.breaking:
                    label += " [BREAKING]"
                reasons.append(f"{changed_svc.service}: {label} ({edge_detail})")

    # Exact event channel matches
    if changed_svc.event_changes:
        for item in changed_svc.event_changes:
            if item.name in edge_detail:
                label = f"{item.action} event channel '{item.name}'"
                if item.breaking:
                    label += " [BREAKING]"
                reasons.append(f"{changed_svc.service}: {label} ({edge_detail})")

    # Exact config file matches (e.g., config-service/config-repo/gateway-service.yml)
    if changed_svc.config_changes and edge_kind == "config":
        for item in changed_svc.config_changes:
            if item.file in edge_detail or item.name in edge_detail:
                label = f"{item.action} config key '{item.name}'"
                if item.breaking:
                    label += " [BREAKING]"
                reasons.append(f"{changed_svc.service}: {label} ({edge_detail})")

    if not reasons:
        summary_bits: List[str] = []
        if changed_svc.api_changes:
            summary_bits.append(f"{len(changed_svc.api_changes)} API change(s)")
        if changed_svc.event_changes:
            summary_bits.append(f"{len(changed_svc.event_changes)} event change(s)")
        if changed_svc.config_changes:
            summary_bits.append(f"{len(changed_svc.config_changes)} config change(s)")
        if not summary_bits and changed_svc.code_files:
            summary_bits.append(f"{len(changed_svc.code_files)} code file(s) changed")
        if summary_bits:
            reasons.append(
                f"{changed_svc.service}: {', '.join(summary_bits)} ({edge_detail})"
            )
    return reasons


def _compute_impacted_services(
    graph: DependencyGraph,
    changed_by_service: Dict[str, ServiceChanges],
    other_changes: List[ServiceChanges],
) -> List[ImpactedService]:
    directly_changed = {
        name for name, sc in changed_by_service.items() if sc.is_service
    }
    impacted_map: Dict[str, ImpactedService] = {}

    def _record(service: str, hop: int, via: List[str], reason: str) -> None:
        if service in directly_changed or service not in graph.services:
            return
        existing = impacted_map.get(service)
        if existing is None:
            impacted_map[service] = ImpactedService(
                service=service,
                hop=hop,
                via=list(via),
                reasons=[reason],
            )
        else:
            if hop < existing.hop:
                existing.hop = hop
                existing.via = list(via)
            if reason not in existing.reasons:
                existing.reasons.append(reason)

    # 1. Check root/docker-compose config changes targeting specific services
    for group in other_changes:
        for item in group.config_changes:
            if "." in item.name:
                target_svc = item.name.split(".", 1)[0]
                if target_svc in graph.services and target_svc not in directly_changed:
                    tag = " [BREAKING]" if item.breaking else ""
                    _record(
                        service=target_svc,
                        hop=1,
                        via=[group.service],
                        reason=f"{item.file}: {item.action} config key '{item.name}'{tag}",
                    )
        # Shared infra manifests (deployment/, k8s) are noted only when tied to a service name
        for f in group.files:
            if is_doc_file(f.path):
                continue

    # 2. Direct and transitive downstream propagation from changed services
    queue: deque[Tuple[str, int, List[str]]] = deque()
    for svc_name in sorted(directly_changed):
        queue.append((svc_name, 0, [svc_name]))

    # Track which (origin, consumer) pairs have already been enqueued for further hops
    enqueued_targets: Set[Tuple[str, str]] = set()
    while queue:
        current, hop, path = queue.popleft()
        if hop >= _MAX_IMPACT_HOPS:
            continue
        origin = path[0]
        origin_changes = changed_by_service.get(origin)
        if origin_changes is None:
            continue
        # Do not propagate downstream impact for doc-only changes
        if (
            not origin_changes.api_changes
            and not origin_changes.event_changes
            and not origin_changes.config_changes
            and not origin_changes.code_files
        ):
            continue

        # Collect reasons from ALL edges between `current` and each consumer
        for edge in graph.consumers_of(current):
            consumer = edge.source
            if consumer in path or consumer in directly_changed:
                continue

            if hop == 0:
                reasons = _build_change_reasons_for_edge(
                    origin_changes,
                    consumer,
                    edge.kind,
                    edge.detail,
                )
                for r in reasons:
                    _record(consumer, hop + 1, path, r)
            else:
                chain = " -> ".join(path)
                _record(
                    consumer,
                    hop + 1,
                    path,
                    f"downstream of {chain} ({edge.detail})",
                )

            enq_key = (origin, consumer)
            if enq_key not in enqueued_targets:
                enqueued_targets.add(enq_key)
                queue.append((consumer, hop + 1, [*path, consumer]))

    # 3. Also flag services sharing a changed event channel directly (if not already explained)
    for svc_name, sc in sorted(changed_by_service.items()):
        if not sc.is_service or not sc.event_changes:
            continue
        for item in sc.event_changes:
            for other_name, other_node in sorted(graph.services.items()):
                if other_name == svc_name or other_name in directly_changed:
                    continue
                if any(ev.name == item.name for ev in other_node.events):
                    existing = impacted_map.get(other_name)
                    if existing and any(
                        svc_name in r and item.name in r for r in existing.reasons
                    ):
                        continue
                    tag = " [BREAKING]" if item.breaking else ""
                    _record(
                        other_name,
                        1,
                        [svc_name],
                        f"{svc_name}: {item.action} event channel '{item.name}'{tag} (referenced by {other_name})",
                    )

    return sorted(impacted_map.values(), key=lambda x: (x.hop, x.service))


def _analyze_file(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    raw: RawFileDiff,
    known_services: Set[str],
) -> Tuple[ChangedFile, List[ChangeItem], List[ChangeItem], List[ChangeItem]]:
    service, _is_service = attribute_file_to_service(raw.path, known_services)
    base_path = raw.old_path if raw.old_path else raw.path
    base_content = "" if raw.status == "A" else (read_file_at_ref(repo_root, base_ref, base_path) or "")
    head_content = "" if raw.status == "D" else (read_file_at_ref(repo_root, head_ref, raw.path) or "")

    api_items: List[ChangeItem] = []
    event_items: List[ChangeItem] = []
    config_items: List[ChangeItem] = []

    if is_doc_file(raw.path):
        category = "docs"
    else:
        api_items = _diff_routes(raw.path, base_content, head_content)
        event_items = _diff_events(raw.path, base_content, head_content)
        config_items = _diff_config(raw.path, base_content, head_content)

        if api_items:
            category = "api"
        elif event_items:
            category = "event"
        elif config_items or is_config_file(raw.path):
            category = "config"
        else:
            category = "code"

    changed_file = ChangedFile(
        path=raw.path,
        status=raw.status,
        service=service,
        old_path=raw.old_path,
        additions=raw.additions,
        deletions=raw.deletions,
        category=category,
    )
    return changed_file, api_items, event_items, config_items


def analyze_repository(
    repo_path: Path,
    base_ref: Optional[str] = None,
    head_ref: Optional[str] = None,
) -> ImpactReport:
    """Analyze a git diff across a microservices monorepo."""
    repo_root = resolve_repo_root(repo_path)
    resolved_base, resolved_head, raw_files = get_diff_files(repo_root, base_ref, head_ref)
    graph = build_dependency_graph(repo_root)
    known_services = set(graph.services.keys())

    grouped: Dict[str, ServiceChanges] = {}
    for raw in raw_files:
        svc_name, is_svc = attribute_file_to_service(raw.path, known_services)
        bucket = grouped.get(svc_name)
        if bucket is None:
            bucket = ServiceChanges(service=svc_name, is_service=is_svc)
            grouped[svc_name] = bucket

        changed_file, api_items, event_items, config_items = _analyze_file(
            repo_root,
            resolved_base,
            resolved_head,
            raw,
            known_services,
        )
        bucket.files.append(changed_file)
        bucket.api_changes.extend(api_items)
        bucket.event_changes.extend(event_items)
        bucket.config_changes.extend(config_items)

        if changed_file.category == "docs":
            bucket.doc_files.append(changed_file.path)
        elif changed_file.category == "code":
            bucket.code_files.append(changed_file.path)

    changed_services = sorted(
        (sc for sc in grouped.values() if sc.is_service),
        key=lambda sc: sc.service,
    )
    other_changes = sorted(
        (sc for sc in grouped.values() if not sc.is_service),
        key=lambda sc: sc.service,
    )

    impacted_services = _compute_impacted_services(graph, grouped, other_changes)

    breaking_changes: List[Dict[str, object]] = []
    for sc in [*changed_services, *other_changes]:
        for item in sc.breaking_changes:
            entry = item.to_dict()
            entry["service"] = sc.service
            breaking_changes.append(entry)

    return ImpactReport(
        repo_root=str(repo_root),
        base_ref=resolved_base,
        head_ref=resolved_head,
        changed_services=changed_services,
        other_changes=other_changes,
        impacted_services=impacted_services,
        breaking_changes=breaking_changes,
        total_files=len(raw_files),
    )
