"""Integration tests for impact analysis using temporary git repositories."""

from __future__ import annotations

import subprocess
from pathlib import Path

from monorepo_impact_cli.analyzer import analyze_repository
from monorepo_impact_cli.formatters import format_release_notes


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_sample_monorepo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")

    _write(
        repo / "docker-compose.yml",
        '''services:
  task-service:
    build: ./task-service
    environment:
      REDIS_ENABLED: "true"
  worker-service:
    build: ./worker-service
    depends_on:
      - task-service
    environment:
      TASK_SERVICE_URL: http://task-service:8000
      WORK_DELAY_SECONDS: "2.0"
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
    _write(repo / "task-service" / "requirements.txt", "fastapi\nredis\n")
    _write(
        repo / "task-service" / "main.py",
        '''import os
from fastapi import FastAPI

app = FastAPI()
TASK_CREATED_CHANNEL = os.getenv("TASK_CREATED_CHANNEL", "task.created")

@app.get("/api/tasks")
def list_tasks():
    return []

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    return {"deleted": task_id}

def publish_created(client):
    client.publish(TASK_CREATED_CHANNEL, "{}")
''',
    )
    _write(repo / "task-service" / "README.md", "# task-service\n")
    _write(repo / "worker-service" / "requirements.txt", "redis\n")
    _write(
        repo / "worker-service" / "worker.py",
        '''import os
TASK_CREATED_CHANNEL = os.getenv("TASK_CREATED_CHANNEL", "task.created")

def run(pubsub):
    pubsub.subscribe(TASK_CREATED_CHANNEL)
''',
    )
    _write(repo / "gateway-service" / "pom.xml", "<project/>")
    _write(
        repo / "gateway-service" / "application.yml",
        '''spring:
  cloud:
    gateway:
      routes:
        - id: tasks
          uri: http://task-service:8000
          predicates:
            - Path=/api/tasks/**
''',
    )
    _write(repo / "config-service" / "pom.xml", "<project/>")
    _write(
        repo / "config-service" / "config-repo" / "gateway-service.yml",
        '''gateway:
  rate-limit:
    max-requests: 60
''',
    )
    _write(repo / "platform-ui" / "package.json", '{"name": "platform-ui"}')
    _write(
        repo / "platform-ui" / "src" / "page.tsx",
        "export async function load() { return fetch('/api/tasks'); }\n",
    )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: initial monorepo")


def test_analyze_removed_route_changed_channel_and_ui_impact(tmp_path: Path) -> None:
    _init_sample_monorepo(tmp_path)
    base_sha = _git(tmp_path, "rev-parse", "HEAD")

    # Change task-service: remove DELETE route, rename Redis channel, add POST route, update README
    _write(
        tmp_path / "task-service" / "main.py",
        '''import os
from fastapi import FastAPI

app = FastAPI()
TASK_CREATED_CHANNEL = os.getenv("TASK_CREATED_CHANNEL", "task.v2.created")

@app.get("/api/tasks")
def list_tasks():
    return []

@app.post("/api/tasks")
def create_task():
    return {}

def publish_created(client):
    client.publish(TASK_CREATED_CHANNEL, "{}")
''',
    )
    _write(tmp_path / "task-service" / "README.md", "# task-service v2\n")
    # Update config-service override for gateway-service
    _write(
        tmp_path / "config-service" / "config-repo" / "gateway-service.yml",
        '''gateway:
  rate-limit:
    max-requests: 120
''',
    )
    # Update worker env in docker-compose.yml
    _write(
        tmp_path / "docker-compose.yml",
        '''services:
  task-service:
    build: ./task-service
    environment:
      REDIS_ENABLED: "true"
  worker-service:
    build: ./worker-service
    depends_on:
      - task-service
    environment:
      TASK_SERVICE_URL: http://task-service:8000
      WORK_DELAY_SECONDS: "5.0"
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
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "feat: evolve task-service API and config")
    head_sha = _git(tmp_path, "rev-parse", "HEAD")

    report = analyze_repository(tmp_path, base_ref=base_sha, head_ref=head_sha)

    assert report.has_breaking_changes is True
    changed_names = [s.service for s in report.changed_services]
    assert changed_names == ["config-service", "task-service"]

    task_changes = next(s for s in report.changed_services if s.service == "task-service")
    api_sigs = {(c.action, c.name, c.breaking) for c in task_changes.api_changes}
    assert ("removed", "DELETE /api/tasks/{task_id}", True) in api_sigs
    assert ("added", "POST /api/tasks", False) in api_sigs

    event_sigs = {(c.action, c.name, c.breaking) for c in task_changes.event_changes}
    assert ("removed", "task.created", True) in event_sigs
    assert ("added", "task.v2.created", False) in event_sigs
    assert task_changes.doc_files == ["task-service/README.md"]

    impacted_map = {i.service: i for i in report.impacted_services}
    assert "worker-service" in impacted_map
    assert "gateway-service" in impacted_map
    assert "platform-ui" in impacted_map
    assert any("task.created" in r for r in impacted_map["worker-service"].reasons)
    assert any("WORK_DELAY_SECONDS" in r for r in impacted_map["worker-service"].reasons)
    assert any("gateway-service.yml" in r for r in impacted_map["gateway-service"].reasons)
    assert any("DELETE /api/tasks/{task_id}" in r for r in impacted_map["gateway-service"].reasons)

    notes = format_release_notes(report)
    assert "## Breaking Changes" in notes
    assert "#### `task-service`" in notes
    assert "- **API**" in notes
    assert "- **Events**" in notes
    assert "- **Docs**" in notes
    assert "## Potentially Impacted Downstream Services" in notes
    assert "`platform-ui`" in notes


def test_analyze_working_tree_config_removal_and_doc_only_no_downstream(tmp_path: Path) -> None:
    _init_sample_monorepo(tmp_path)

    # Doc-only change on task-service should not flag downstream impact
    _write(tmp_path / "task-service" / "README.md", "# updated docs\n")
    doc_report = analyze_repository(tmp_path)
    assert [s.service for s in doc_report.changed_services] == ["task-service"]
    assert doc_report.impacted_services == []
    assert doc_report.has_breaking_changes is False

    # Removed config key in config-service triggers breaking change
    _write(tmp_path / "config-service" / "config-repo" / "gateway-service.yml", "gateway: {}\n")
    cfg_report = analyze_repository(tmp_path)
    assert cfg_report.has_breaking_changes is True
    assert any(
        bc["kind"] == "config" and bc["name"] == "gateway.rate-limit.max-requests"
        for bc in cfg_report.breaking_changes
    )
    assert any(i.service == "gateway-service" for i in cfg_report.impacted_services)
