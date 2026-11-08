"""CLI end-to-end tests."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from monorepo_impact_cli.cli import main
from tests.test_analyzer import _init_sample_monorepo, _write


def test_cli_analyze_formats_and_fail_on_breaking(tmp_path: Path, capsys) -> None:
    _init_sample_monorepo(tmp_path)

    # Non-breaking change: add route only
    main_py = tmp_path / "task-service" / "main.py"
    original = main_py.read_text(encoding="utf-8")
    _write(
        main_py,
        original + '\n@app.get("/api/tasks/stats")\ndef stats():\n    return {}\n',
    )

    rc = main(["analyze", str(tmp_path), "--format", "json", "--fail-on-breaking"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["changed_services"] == 1
    assert payload["summary"]["breaking_changes"] == 0

    rc = main(["analyze", str(tmp_path), "--format", "markdown"])
    assert rc == 0
    md_out = capsys.readouterr().out
    assert "## Impact Analysis:" in md_out
    assert "GET /api/tasks/stats" in md_out

    rc = main(["analyze", str(tmp_path), "--release-notes"])
    assert rc == 0
    notes_out = capsys.readouterr().out
    assert "# Release Notes:" in notes_out

    # Breaking change: remove DELETE route
    updated = main_py.read_text(encoding="utf-8").replace(
        '@app.delete("/api/tasks/{task_id}")\ndef delete_task(task_id: str):\n    return {"deleted": task_id}\n',
        "",
    )
    _write(main_py, updated)

    rc = main(["analyze", str(tmp_path), "--format", "text", "--fail-on-breaking"])
    assert rc == 1
    txt_out = capsys.readouterr().out
    assert "[BREAKING]" in txt_out
    assert "DELETE /api/tasks/{task_id}" in txt_out


def test_cli_map_text_and_json(tmp_path: Path, capsys) -> None:
    _init_sample_monorepo(tmp_path)

    rc = main(["map", str(tmp_path), "--format", "text"])
    assert rc == 0
    text_out = capsys.readouterr().out
    assert "Service Dependency Map:" in text_out
    assert "gateway-service -> task-service" in text_out

    rc = main(["map", str(tmp_path), "--format", "json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert "task-service" in data["services"]
    assert len(data["dependencies"]) >= 4


def test_cli_error_exit_codes(tmp_path: Path, capsys) -> None:
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    rc = main(["analyze", str(not_a_repo)])
    assert rc == 2
    assert "error:" in capsys.readouterr().err

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    _init_sample_monorepo(repo_dir)
    rc = main(["analyze", str(repo_dir), "--head", "HEAD"])
    assert rc == 2
    assert "--head requires --base" in capsys.readouterr().err


def test_cli_version_flag(capsys) -> None:
    try:
        main(["--version"])
    except SystemExit as exc:
        assert exc.code == 0
    assert "monorepo-impact-cli 0.1.0" in capsys.readouterr().out


def test_cli_analyze_two_refs(tmp_path: Path, capsys) -> None:
    _init_sample_monorepo(tmp_path)
    _write(
        tmp_path / "task-service" / "main.py",
        (tmp_path / "task-service" / "main.py").read_text(encoding="utf-8")
        + '\n@app.get("/api/tasks/health")\ndef health():\n    return {"ok": True}\n',
    )
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "feat: add health"], check=True)

    rc = main(["analyze", str(tmp_path), "--base", "HEAD~1", "--head", "HEAD", "--format", "text"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "HEAD~1..HEAD" in out
    assert "GET /api/tasks/health" in out
