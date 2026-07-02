"""Service discovery and lightweight dependency map builder."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple

from monorepo_impact_cli.extractors import (
    extract_api_routes,
    extract_config_keys,
    extract_event_channels,
    extract_route_references,
    normalize_route_path,
    parse_yaml_safe,
)
from monorepo_impact_cli.models import DependencyEdge, DependencyGraph, ServiceNode

_IGNORED_DIRS: Set[str] = {
    ".git",
    ".github",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".next",
    "docs",
    "doc",
    "tests",
    "test",
    "scripts",
    "examples",
    "deployment",
    "deploy",
    "monitoring",
    "infra",
    "terraform",
    "helm",
    "k8s",
}

_SERVICE_MARKERS: Set[str] = {
    "Dockerfile",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "go.mod",
    "Cargo.toml",
}

_SERVICE_SUFFIXES: Tuple[str, ...] = (
    "-service",
    "-svc",
    "-ui",
    "-web",
    "-frontend",
    "-worker",
    "-gateway",
    "-api",
    "-server",
)

_SCANNABLE_EXTENSIONS: Set[str] = {
    ".py",
    ".java",
    ".kt",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".yml",
    ".yaml",
    ".env",
    ".properties",
}

# Env keys too generic to imply a direct service-to-service dependency
_GENERIC_ENV_KEYS: Set[str] = {
    "PORT",
    "HOST",
    "DEBUG",
    "LOG_LEVEL",
    "ENV",
    "ENVIRONMENT",
    "HTTP_PORT",
    "HEALTH_PORT",
    "REDIS_URL",
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_ENABLED",
    "DATABASE_URL",
    "DB_URL",
    "MAX_HISTORY",
    "ALLOWED_ORIGIN",
    "AUTH_ENABLED",
    "RATE_LIMIT_ENABLED",
    "RATE_LIMIT_MAX_REQUESTS",
    "WORK_DELAY_SECONDS",
    "DEMO_USERNAME",
    "DEMO_PASSWORD",
    "JWT_SECRET",
}

_SERVICE_URL_RE = re.compile(r"""(?:https?|wss?|lb)://([a-zA-Z0-9][a-zA-Z0-9_-]*)""")


def _classify_service_kind(name: str) -> str:
    lower = name.lower()
    if lower.endswith(("-ui", "-web", "-frontend", "-dashboard")) or lower in ("ui", "web", "frontend", "dashboard"):
        return "ui"
    if "gateway" in lower:
        return "gateway"
    if "config" in lower:
        return "config"
    if "worker" in lower or "consumer" in lower:
        return "worker"
    return "service"


def _is_service_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    name = path.name
    if name.startswith(".") or name.lower() in _IGNORED_DIRS:
        return False
    if any(name.lower().endswith(suffix) for suffix in _SERVICE_SUFFIXES):
        return True
    try:
        entries = {entry.name for entry in path.iterdir()}
    except OSError:
        return False
    return bool(entries & _SERVICE_MARKERS)


def discover_services(repo_root: Path) -> Dict[str, ServiceNode]:
    """Discover top-level services and UIs inside a monorepo."""
    services: Dict[str, ServiceNode] = {}
    for entry in sorted(repo_root.iterdir(), key=lambda p: p.name):
        if _is_service_dir(entry):
            services[entry.name] = ServiceNode(
                name=entry.name,
                path=entry.name,
                kind=_classify_service_kind(entry.name),
            )
    return services


def attribute_file_to_service(rel_path: str, known_services: Set[str]) -> Tuple[str, bool]:
    """Map a relative file path to `(group_name, is_service)`."""
    parts = Path(rel_path).parts
    if not parts:
        return ("root", False)
    top = parts[0]
    if top in known_services:
        return (top, True)
    if len(parts) == 1:
        return ("root", False)
    return (top, False)


def _iter_service_files(service_dir: Path, repo_root: Path) -> List[Tuple[str, Path]]:
    results: List[Tuple[str, Path]] = []
    for root, dirs, files in os.walk(service_dir):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d not in ("node_modules", "__pycache__", "target", "dist", "build", ".next", "venv", ".venv")
        )
        root_path = Path(root)
        for fname in sorted(files):
            file_path = root_path / fname
            lower = fname.lower()
            suffix = file_path.suffix.lower()
            if suffix in _SCANNABLE_EXTENSIONS or lower == ".env" or lower.startswith(".env."):
                # Skip test files when discovering production routes/events
                rel = file_path.relative_to(repo_root).as_posix()
                if "/src/test/" in rel or "/tests/" in rel:
                    continue
                results.append((rel, file_path))
    return results


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _route_matches_ref(exposed_route: str, ref: str) -> bool:
    norm_route = normalize_route_path(exposed_route)
    norm_ref = normalize_route_path(ref)
    if norm_route == norm_ref:
        return True
    # Match prefix references like gateway Path=/api/tasks/** -> /api/tasks
    if norm_ref.count("/") >= 2 and norm_route.startswith(norm_ref + "/"):
        return True
    # Match parameterized route like /api/tasks/{param}/status against /api/tasks/{param}/status
    route_parts = norm_route.split("/")
    ref_parts = norm_ref.split("/")
    if len(route_parts) == len(ref_parts) and len(route_parts) >= 3:
        return all(
            a == b or a == "{param}" or b == "{param}"
            for a, b in zip(route_parts, ref_parts)
        )
    return False


def _parse_compose_dependencies(
    repo_root: Path,
    service_names: Set[str],
) -> List[DependencyEdge]:
    edges: List[DependencyEdge] = []
    for candidate in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        compose_path = repo_root / candidate
        if not compose_path.is_file():
            continue
        data = parse_yaml_safe(_read_text(compose_path))
        if not isinstance(data, dict) or not isinstance(data.get("services"), dict):
            continue
        for svc_name, svc_cfg in data["services"].items():
            if svc_name not in service_names or not isinstance(svc_cfg, dict):
                continue
            depends_on = svc_cfg.get("depends_on")
            dep_list: List[str] = []
            if isinstance(depends_on, list):
                dep_list = [str(item) for item in depends_on]
            elif isinstance(depends_on, dict):
                dep_list = [str(k) for k in depends_on.keys()]
            for dep in dep_list:
                if dep in service_names and dep != svc_name:
                    edges.append(
                        DependencyEdge(
                            source=svc_name,
                            target=dep,
                            kind="compose",
                            detail=f"depends_on '{dep}' in {candidate}",
                        )
                    )

            env = svc_cfg.get("environment")
            env_pairs: List[Tuple[str, str]] = []
            if isinstance(env, dict):
                env_pairs = [(str(k), "" if v is None else str(v)) for k, v in env.items()]
            elif isinstance(env, list):
                for item in env:
                    if isinstance(item, str) and "=" in item:
                        k, v = item.split("=", 1)
                        env_pairs.append((k.strip(), v.strip()))
            for env_k, env_v in env_pairs:
                for match in _SERVICE_URL_RE.finditer(env_v):
                    target = match.group(1)
                    if target in service_names and target != svc_name:
                        edges.append(
                            DependencyEdge(
                                source=svc_name,
                                target=target,
                                kind="config",
                                detail=f"env {env_k} points to {target}",
                            )
                        )
    return edges


def build_dependency_graph(repo_root: Path) -> DependencyGraph:
    """Scan a monorepo and build its lightweight service dependency map."""
    services = discover_services(repo_root)
    service_names = set(services.keys())
    graph = DependencyGraph(repo_root=str(repo_root), services=services)

    route_refs_by_service: Dict[str, Set[str]] = {name: set() for name in service_names}
    config_key_providers: Dict[str, Set[str]] = {}
    event_publishers: Dict[str, Set[str]] = {}
    event_subscribers: Dict[str, Set[str]] = {}
    event_any_refs: Dict[str, Set[str]] = {}
    edge_keys: Set[Tuple[str, str, str, str]] = set()

    def _add_edge(source: str, target: str, kind: str, detail: str) -> None:
        if source == target or source not in service_names or target not in service_names:
            return
        key = (source, target, kind, detail)
        if key not in edge_keys:
            edge_keys.add(key)
            graph.edges.append(DependencyEdge(source=source, target=target, kind=kind, detail=detail))

    # 1. Scan each service's source & config files
    for svc_name, node in sorted(services.items()):
        svc_dir = repo_root / node.path
        seen_routes: Set[Tuple[str, str]] = set()
        seen_events: Set[Tuple[str, str]] = set()
        seen_config_keys: Set[str] = set()

        for rel_path, file_path in _iter_service_files(svc_dir, repo_root):
            content = _read_text(file_path)
            if not content:
                continue

            # API routes
            for route in extract_api_routes(rel_path, content):
                rkey = (route.method, route.path)
                if rkey not in seen_routes:
                    seen_routes.add(rkey)
                    node.routes.append(route)

            # Outbound route references
            refs = extract_route_references(rel_path, content)
            # Ignore references to routes this service itself defines unless gateway/ui
            route_refs_by_service[svc_name].update(refs)

            # Events / Redis channels
            for ev in extract_event_channels(rel_path, content):
                ekey = (ev.name, ev.role)
                if ekey not in seen_events:
                    seen_events.add(ekey)
                    node.events.append(ev)
                event_any_refs.setdefault(ev.name, set()).add(svc_name)
                if ev.role == "publish":
                    event_publishers.setdefault(ev.name, set()).add(svc_name)
                elif ev.role == "subscribe":
                    event_subscribers.setdefault(ev.name, set()).add(svc_name)

            # Config / env keys
            for cfg in extract_config_keys(rel_path, content):
                if cfg.source == "env" and cfg.key not in seen_config_keys:
                    seen_config_keys.add(cfg.key)
                    node.config_keys.append(cfg.key)
                    if cfg.key not in _GENERIC_ENV_KEYS:
                        config_key_providers.setdefault(cfg.key, set()).add(svc_name)

            # Config repo files like config-service/config-repo/gateway-service.yml
            if rel_path.lower().endswith((".yml", ".yaml")):
                stem = file_path.stem
                if stem in service_names and stem != svc_name:
                    _add_edge(
                        source=stem,
                        target=svc_name,
                        kind="config",
                        detail=f"config file '{rel_path}'",
                    )

            # Explicit URL references to another service
            for match in _SERVICE_URL_RE.finditer(content):
                target = match.group(1)
                if target in service_names and target != svc_name:
                    _add_edge(
                        source=svc_name,
                        target=target,
                        kind="service-ref",
                        detail=f"URL reference to '{target}' in {rel_path}",
                    )

    # 2. docker-compose edges
    for edge in _parse_compose_dependencies(repo_root, service_names):
        _add_edge(edge.source, edge.target, edge.kind, edge.detail)

    # 3. Route edges (consumer references provider's API path)
    for provider_name, provider_node in sorted(services.items()):
        if not provider_node.routes:
            continue
        for consumer_name in sorted(service_names):
            if consumer_name == provider_name:
                continue
            matched_routes: Set[str] = set()
            for route in provider_node.routes:
                for ref in route_refs_by_service[consumer_name]:
                    if _route_matches_ref(route.path, ref):
                        matched_routes.add(normalize_route_path(ref))
            for matched in sorted(matched_routes):
                _add_edge(
                    source=consumer_name,
                    target=provider_name,
                    kind="route",
                    detail=f"calls/routes '{matched}'",
                )

    # 4. Event channel edges (subscriber -> publisher, or shared config/reference)
    for channel_name in sorted(event_any_refs.keys()):
        pubs = event_publishers.get(channel_name, set())
        subs = event_subscribers.get(channel_name, set())
        all_svcs = event_any_refs[channel_name]

        if pubs and subs:
            for sub in sorted(subs):
                for pub in sorted(pubs):
                    if sub != pub:
                        _add_edge(
                            source=sub,
                            target=pub,
                            kind="event",
                            detail=f"subscribes to event channel '{channel_name}' published by {pub}",
                        )
        elif pubs and len(all_svcs) > len(pubs):
            for other in sorted(all_svcs - pubs):
                for pub in sorted(pubs):
                    _add_edge(
                        source=other,
                        target=pub,
                        kind="event",
                        detail=f"event channel '{channel_name}'",
                    )
        elif subs and len(all_svcs) > len(subs):
            for sub in sorted(subs):
                for other in sorted(all_svcs - subs):
                    _add_edge(
                        source=sub,
                        target=other,
                        kind="event",
                        detail=f"subscribes to event channel '{channel_name}'",
                    )
        elif len(all_svcs) >= 2:
            ordered = sorted(all_svcs)
            for idx, svc_a in enumerate(ordered):
                for svc_b in ordered[idx + 1 :]:
                    _add_edge(
                        source=svc_a,
                        target=svc_b,
                        kind="event",
                        detail=f"shares event channel '{channel_name}'",
                    )

    # 5. Shared non-generic env keys (only when not already linked by compose/route/event)
    for env_key, svcs in sorted(config_key_providers.items()):
        if len(svcs) < 2 or env_key.endswith("_CHANNEL"):
            continue
        # Only infer config edge from *_SERVICE_URL pointing to a service
        if env_key.endswith("_URL"):
            prefix = env_key[: -len("_URL")].lower().replace("_", "-")
            for target in service_names:
                if target == prefix or target.startswith(prefix):
                    for consumer in sorted(svcs):
                        if consumer != target:
                            _add_edge(
                                source=consumer,
                                target=target,
                                kind="config",
                                detail=f"env '{env_key}'",
                            )

    return graph
