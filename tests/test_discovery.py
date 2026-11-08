"""Tests for service discovery and dependency graph construction."""

from __future__ import annotations

from pathlib import Path

from monorepo_impact_cli.discovery import build_dependency_graph


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_build_dependency_graph(tmp_path: Path) -> None:
    _write(
        tmp_path / "docker-compose.yml",
        '''
services:
  task-service:
    build: ./task-service
  worker-service:
    build: ./worker-service
    depends_on:
      - task-service
    environment:
      TASK_SERVICE_URL: http://task-service:8000
  gateway-service:
    build: ./gateway-service
    depends_on:
      - task-service
  platform-ui:
    build: ./platform-ui
    depends_on:
      - gateway-service
''',
    )
    _write(
        tmp_path / "task-service" / "app.py",
        '''
from fastapi import FastAPI
app = FastAPI()
TASK_CREATED_CHANNEL = os.getenv("TASK_CREATED_CHANNEL", "task.created")

@app.get("/api/tasks")
def list_tasks():
    return []

def emit(client):
    client.publish(TASK_CREATED_CHANNEL, "{}")
''',
    )
    _write(tmp_path / "task-service" / "requirements.txt", "fastapi\n")
    _write(
        tmp_path / "worker-service" / "worker.py",
        '''
TASK_CREATED_CHANNEL = os.getenv("TASK_CREATED_CHANNEL", "task.created")
def run(pubsub):
    pubsub.subscribe(TASK_CREATED_CHANNEL)
''',
    )
    _write(tmp_path / "worker-service" / "requirements.txt", "redis\n")
    _write(
        tmp_path / "gateway-service" / "application.yml",
        '''
spring:
  cloud:
    gateway:
      routes:
        - id: tasks
          predicates:
            - Path=/api/tasks/**
''',
    )
    _write(tmp_path / "gateway-service" / "pom.xml", "<project/>")
    _write(
        tmp_path / "config-service" / "config-repo" / "gateway-service.yml",
        "gateway:\n  rate-limit: 60\n",
    )
    _write(tmp_path / "config-service" / "pom.xml", "<project/>")
    _write(
        tmp_path / "platform-ui" / "package.json",
        '{"name": "platform-ui"}',
    )
    _write(
        tmp_path / "platform-ui" / "src" / "page.tsx",
        "fetch('/api/tasks');\n",
    )
    # Non-service dirs should be excluded
    _write(tmp_path / "docs" / "architecture.md", "# Arch\n")
    _write(tmp_path / "tests" / "smoke.sh", "#!/bin/sh\n")

    graph = build_dependency_graph(tmp_path)

    assert set(graph.services.keys()) == {
        "task-service",
        "worker-service",
        "gateway-service",
        "config-service",
        "platform-ui",
    }
    edge_pairs = {(e.source, e.target, e.kind) for e in graph.edges}
    assert ("worker-service", "task-service", "compose") in edge_pairs
    assert ("worker-service", "task-service", "event") in edge_pairs
    assert ("gateway-service", "task-service", "route") in edge_pairs
    assert ("platform-ui", "gateway-service", "compose") in edge_pairs
    assert ("platform-ui", "task-service", "route") in edge_pairs
    assert ("gateway-service", "config-service", "config") in edge_pairs
