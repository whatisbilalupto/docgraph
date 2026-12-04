"""Git repository inspection and changed-file detection helpers."""

from __future__ import annotations

from pathlib import Path
import subprocess

from docgraph.graph.models import normalize_path


def _run_git(repo_path: Path, args: list[str]) -> subprocess.CompletedProcess[str] | None:
    """Execute a git command inside repo_path, returning None if git or cwd is unavailable."""
    if not repo_path.exists() or not repo_path.is_dir():
        return None
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None


def _parse_lines(proc: subprocess.CompletedProcess[str] | None) -> set[str]:
    """Parse non-empty stdout lines from a successful git command into normalized POSIX paths."""
    if proc is None or proc.returncode != 0:
        return set()
    paths: set[str] = set()
    for line in proc.stdout.splitlines():
        cleaned = normalize_path(line)
        if cleaned and cleaned != ".":
            paths.add(cleaned)
    return paths


def is_git_repo(repo_path: Path) -> bool:
    """Return True if repo_path is inside a git working tree."""
    proc = _run_git(Path(repo_path), ["rev-parse", "--is-inside-work-tree"])
    return bool(proc is not None and proc.returncode == 0 and proc.stdout.strip().lower() == "true")


def get_head_commit(repo_path: Path) -> str | None:
    """Return the current HEAD commit SHA, or None if not a git repo or HEAD is unborn."""
    proc = _run_git(Path(repo_path), ["rev-parse", "--verify", "HEAD"])
    if proc is None or proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha or None


def commit_exists(repo_path: Path, commit_ref: str) -> bool:
    """Return True if commit_ref resolves to a valid commit object in repo_path."""
    ref = commit_ref.strip()
    if not ref:
        return False
    proc = _run_git(Path(repo_path), ["rev-parse", "--verify", f"{ref}^{{commit}}"])
    return bool(proc is not None and proc.returncode == 0)


def get_changed_files_git(
    repo_path: Path,
    since_commit: str | None = None,
) -> tuple[set[str], set[str]]:
    """Return (changed_or_added_rel_paths, deleted_rel_paths) relative to repo_path.

    Combines committed changes since ``since_commit`` (when valid and HEAD exists),
    staged index changes, unstaged working tree changes, and untracked non-ignored files.
    """
    repo = Path(repo_path)
    changed: set[str] = set()
    deleted: set[str] = set()

    head_sha = get_head_commit(repo)
    if since_commit and head_sha and commit_exists(repo, since_commit):
        committed_changed = _parse_lines(
            _run_git(
                repo,
                [
                    "diff",
                    "--name-only",
                    "--relative",
                    "--no-renames",
                    "--diff-filter=ACMT",
                    since_commit,
                    "HEAD",
                ],
            )
        )
        committed_deleted = _parse_lines(
            _run_git(
                repo,
                [
                    "diff",
                    "--name-only",
                    "--relative",
                    "--no-renames",
                    "--diff-filter=D",
                    since_commit,
                    "HEAD",
                ],
            )
        )
        changed.update(committed_changed)
        deleted.update(committed_deleted)
        deleted -= committed_changed

    # Staged changes (index vs HEAD/empty)
    staged_changed = _parse_lines(
        _run_git(
            repo,
            [
                "diff",
                "--cached",
                "--name-only",
                "--relative",
                "--no-renames",
                "--diff-filter=ACMT",
            ],
        )
    )
    staged_deleted = _parse_lines(
        _run_git(
            repo,
            [
                "diff",
                "--cached",
                "--name-only",
                "--relative",
                "--no-renames",
                "--diff-filter=D",
            ],
        )
    )
    changed.update(staged_changed)
    deleted -= staged_changed
    deleted.update(staged_deleted)
    changed -= staged_deleted

    # Unstaged working tree changes (working tree vs index)
    unstaged_changed = _parse_lines(
        _run_git(
            repo,
            [
                "diff",
                "--name-only",
                "--relative",
                "--no-renames",
                "--diff-filter=ACMT",
            ],
        )
    )
    unstaged_deleted = _parse_lines(
        _run_git(
            repo,
            [
                "diff",
                "--name-only",
                "--relative",
                "--no-renames",
                "--diff-filter=D",
            ],
        )
    )
    changed.update(unstaged_changed)
    deleted -= unstaged_changed
    deleted.update(unstaged_deleted)
    changed -= unstaged_deleted

    # Untracked files not excluded by .gitignore
    untracked = _parse_lines(
        _run_git(repo, ["ls-files", "--others", "--exclude-standard"])
    )
    changed.update(untracked)
    deleted -= untracked

    return (changed, deleted)
