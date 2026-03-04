"""Core data models for monorepo impact analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ApiRoute:
    """Represents an HTTP API route exposed by a service."""

    method: str
    path: str
    file: str = ""
    framework: str = ""

    @property
    def signature(self) -> str:
        return f"{self.method.upper()} {self.path}"

    def to_dict(self) -> Dict[str, str]:
        return {
            "method": self.method.upper(),
            "path": self.path,
            "file": self.file,
            "framework": self.framework,
        }


@dataclass(frozen=True)
class EventChannel:
    """Represents a Redis Pub/Sub, topic, or domain event channel."""

    name: str
    role: str = "reference"  # publish | subscribe | config | reference
    file: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {
            "name": self.name,
            "role": self.role,
            "file": self.file,
        }


@dataclass(frozen=True)
class ConfigKey:
    """Represents a configuration or environment key."""

    key: str
    value: Optional[str] = None
    source: str = ""  # yaml | env | compose
    file: str = ""

    def to_dict(self) -> Dict[str, Optional[str]]:
        return {
            "key": self.key,
            "value": self.value,
            "source": self.source,
            "file": self.file,
        }


@dataclass
class ChangeItem:
    """A single detected contract or config change."""

    kind: str  # api | event | config
    action: str  # added | removed | modified
    name: str
    file: str
    detail: str = ""
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    breaking: bool = False

    def to_dict(self) -> Dict[str, object]:
        payload: Dict[str, object] = {
            "kind": self.kind,
            "action": self.action,
            "name": self.name,
            "file": self.file,
            "breaking": self.breaking,
        }
        if self.detail:
            payload["detail"] = self.detail
        if self.old_value is not None:
            payload["old_value"] = self.old_value
        if self.new_value is not None:
            payload["new_value"] = self.new_value
        return payload


@dataclass
class ChangedFile:
    """A file changed in a git diff."""

    path: str
    status: str  # A | M | D | R | C | T
    service: str
    old_path: Optional[str] = None
    additions: int = 0
    deletions: int = 0
    category: str = "code"  # api | event | config | code | docs

    def to_dict(self) -> Dict[str, object]:
        data: Dict[str, object] = {
            "path": self.path,
            "status": self.status,
            "service": self.service,
            "additions": self.additions,
            "deletions": self.deletions,
            "category": self.category,
        }
        if self.old_path:
            data["old_path"] = self.old_path
        return data


@dataclass(frozen=True)
class DependencyEdge:
    """Directed edge `source -> target` meaning `source` depends on `target`."""

    source: str
    target: str
    kind: str  # compose | route | event | config | service-ref
    detail: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "source": self.source,
            "target": self.target,
            "kind": self.kind,
            "detail": self.detail,
        }


@dataclass
class ServiceNode:
    """Metadata and contract surface for a discovered service."""

    name: str
    path: str
    kind: str = "service"  # service | ui | gateway | config | worker
    routes: List[ApiRoute] = field(default_factory=list)
    events: List[EventChannel] = field(default_factory=list)
    config_keys: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "path": self.path,
            "kind": self.kind,
            "routes": [r.signature for r in self.routes],
            "events": [f"{e.role}:{e.name}" for e in self.events],
            "config_keys": sorted(set(self.config_keys)),
        }


@dataclass
class DependencyGraph:
    """Service dependency map for a monorepo."""

    repo_root: str
    services: Dict[str, ServiceNode] = field(default_factory=dict)
    edges: List[DependencyEdge] = field(default_factory=list)

    def consumers_of(self, target: str) -> List[DependencyEdge]:
        return [edge for edge in self.edges if edge.target == target]

    def dependencies_of(self, source: str) -> List[DependencyEdge]:
        return [edge for edge in self.edges if edge.source == source]

    def to_dict(self) -> Dict[str, object]:
        return {
            "repo": self.repo_root,
            "services": {
                name: node.to_dict()
                for name, node in sorted(self.services.items())
            },
            "dependencies": [
                e.to_dict()
                for e in sorted(
                    self.edges,
                    key=lambda x: (x.source, x.target, x.kind, x.detail),
                )
            ],
        }


@dataclass
class ServiceChanges:
    """Aggregated changes for a single service or repository group."""

    service: str
    is_service: bool
    files: List[ChangedFile] = field(default_factory=list)
    api_changes: List[ChangeItem] = field(default_factory=list)
    event_changes: List[ChangeItem] = field(default_factory=list)
    config_changes: List[ChangeItem] = field(default_factory=list)
    code_files: List[str] = field(default_factory=list)
    doc_files: List[str] = field(default_factory=list)

    @property
    def breaking_changes(self) -> List[ChangeItem]:
        return [
            item
            for item in (*self.api_changes, *self.event_changes, *self.config_changes)
            if item.breaking
        ]

    def to_dict(self) -> Dict[str, object]:
        return {
            "service": self.service,
            "is_service": self.is_service,
            "files": [f.to_dict() for f in self.files],
            "api_changes": [c.to_dict() for c in self.api_changes],
            "event_changes": [c.to_dict() for c in self.event_changes],
            "config_changes": [c.to_dict() for c in self.config_changes],
            "code_files": sorted(set(self.code_files)),
            "doc_files": sorted(set(self.doc_files)),
            "breaking_count": len(self.breaking_changes),
        }


@dataclass
class ImpactedService:
    """A downstream service potentially impacted by changes elsewhere."""

    service: str
    hop: int
    reasons: List[str] = field(default_factory=list)
    via: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "service": self.service,
            "hop": self.hop,
            "via": self.via,
            "reasons": sorted(set(self.reasons)),
        }


@dataclass
class ImpactReport:
    """Full result of running impact analysis on a git diff."""

    repo_root: str
    base_ref: str
    head_ref: str
    changed_services: List[ServiceChanges] = field(default_factory=list)
    other_changes: List[ServiceChanges] = field(default_factory=list)
    impacted_services: List[ImpactedService] = field(default_factory=list)
    breaking_changes: List[Dict[str, object]] = field(default_factory=list)
    total_files: int = 0

    @property
    def has_breaking_changes(self) -> bool:
        return bool(self.breaking_changes)

    def to_dict(self) -> Dict[str, object]:
        return {
            "repo": self.repo_root,
            "base": self.base_ref,
            "head": self.head_ref,
            "summary": {
                "total_files": self.total_files,
                "changed_services": len(self.changed_services),
                "impacted_services": len(self.impacted_services),
                "breaking_changes": len(self.breaking_changes),
            },
            "changed_services": [s.to_dict() for s in self.changed_services],
            "other_changes": [s.to_dict() for s in self.other_changes],
            "impacted_services": [i.to_dict() for i in self.impacted_services],
            "breaking_changes": self.breaking_changes,
        }
