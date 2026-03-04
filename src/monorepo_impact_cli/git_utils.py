"""Git helpers for reading diffs, changed file stats, and revision contents."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


class GitError(RuntimeError):
    """Raised when a git command fails or a path is not a valid git repo."""


@dataclass
class RawFileDiff:
    """Raw file status and line counts from git diff."""

    status: str
    path: str
    old_path: Optional[str] = None
    additions: int = 0
    deletions: int = 0


def _run_git(repo_root: Path, args: List[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("git executable not found on PATH") from exc

    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise GitError(f"git {' '.join(args)} failed: {detail}")
    return result


def resolve_repo_root(repo_path: Path) -> Path:
    """Resolve and validate the root directory of a git repository."""
    if not repo_path.exists():
        raise GitError(f"Repository path does not exist: {repo_path}")
    result = _run_git(repo_path, ["rev-parse", "--show-toplevel"])
    return Path(result.stdout.strip()).resolve()


def verify_ref(repo_root: Path, ref: str) -> str:
    """Verify a git ref exists and return its normalized label."""
    _run_git(repo_root, ["rev-parse", "--verify", f"{ref}^{{commit}}"])
    return ref


def read_file_at_ref(repo_root: Path, ref: str, rel_path: str) -> Optional[str]:
    """Read file content at a git ref, or from working tree when ref == 'WORKTREE'."""
    if ref == "WORKTREE":
        target = repo_root / rel_path
        if not target.is_file():
            return None
        try:
            return target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    result = _run_git(repo_root, ["show", f"{ref}:{rel_path}"], check=False)
    if result.returncode != 0:
        return None
    return result.stdout


def get_diff_files(
    repo_root: Path,
    base_ref: Optional[str] = None,
    head_ref: Optional[str] = None,
) -> Tuple[str, str, List[RawFileDiff]]:
    """Return `(resolved_base, resolved_head, files)` for a git diff."""
    if head_ref and not base_ref:
        raise GitError("--head requires --base")

    if base_ref:
        verify_ref(repo_root, base_ref)
        resolved_base = base_ref
    else:
        verify_ref(repo_root, "HEAD")
        resolved_base = "HEAD"

    if head_ref:
        verify_ref(repo_root, head_ref)
        resolved_head = head_ref
        diff_range = [resolved_base, resolved_head]
    else:
        resolved_head = "WORKTREE"
        diff_range = [resolved_base]

    status_result = _run_git(
        repo_root,
        ["diff", "--name-status", "-M", *diff_range],
    )
    numstat_result = _run_git(
        repo_root,
        ["diff", "--numstat", "-M", *diff_range],
    )

    stats: Dict[str, Tuple[int, int]] = {}
    for line in numstat_result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add_s, del_s, file_part = parts[0], parts[1], parts[-1]
        additions = 0 if add_s == "-" else int(add_s)
        deletions = 0 if del_s == "-" else int(del_s)
        stats[file_part] = (additions, deletions)

    files: List[RawFileDiff] = []
    for line in status_result.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        raw_status = parts[0]
        status = raw_status[0]
        if status in ("R", "C") and len(parts) >= 3:
            old_path, new_path = parts[1], parts[2]
            additions, deletions = stats.get(new_path, (0, 0))
            files.append(
                RawFileDiff(
                    status=status,
                    path=new_path,
                    old_path=old_path,
                    additions=additions,
                    deletions=deletions,
                )
            )
        elif len(parts) >= 2:
            path = parts[1]
            additions, deletions = stats.get(path, (0, 0))
            files.append(
                RawFileDiff(
                    status=status,
                    path=path,
                    additions=additions,
                    deletions=deletions,
                )
            )

    return resolved_base, resolved_head, files


def get_file_patch(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    rel_path: str,
) -> str:
    """Return unified diff patch for a single file."""
    args = ["diff", "-U3", base_ref]
    if head_ref != "WORKTREE":
        args.append(head_ref)
    args.extend(["--", rel_path])
    result = _run_git(repo_root, args, check=False)
    return result.stdout
