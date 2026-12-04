"""Git branch and PR batch creation helpers (enforcing <= max_files per PR)."""

from __future__ import annotations

import math
from pathlib import Path
import re

from docgraph.editor.models import PRBatch
from docgraph.graph.models import normalize_path
from docgraph.indexer.git_diff import _run_git, get_head_commit, is_git_repo

_DEFAULT_GIT_USER = "DocGraph"
_DEFAULT_GIT_EMAIL = "docgraph@local"


def _sanitize_branch_slug(change_id: str) -> str:
    """Sanitize a change_id into a safe git branch name segment."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", change_id.strip())
    cleaned = cleaned.strip("-.")
    return cleaned or "change"


def detect_base_branch(repo_path: Path | str, base_branch: str | None = None) -> str:
    """Determine the base branch name or commit ref for creating PR branches."""
    if base_branch is not None and base_branch.strip():
        return base_branch.strip()

    repo = Path(repo_path)
    if is_git_repo(repo):
        proc = _run_git(repo, ["symbolic-ref", "--short", "HEAD"])
        if proc is not None and proc.returncode == 0:
            name = proc.stdout.strip()
            if name:
                return name
        head = get_head_commit(repo)
        if head:
            return head
    return "main"


def _normalize_changed_files(changed_files: list[str]) -> list[str]:
    """Deduplicate and sort normalized relative file paths."""
    unique = {
        normalize_path(f)
        for f in changed_files
        if f and normalize_path(f) not in ("", ".")
    }
    return sorted(unique)


def plan_pr_batches(
    repo_path: Path | str,
    changed_files: list[str],
    change_id: str,
    title: str,
    body: str = "",
    max_files: int = 50,
    base_branch: str | None = None,
) -> list[PRBatch]:
    """Compute PR batch metadata without modifying git state (used for dry-run and execution)."""
    if max_files < 1:
        raise ValueError("max_files must be >= 1")

    ordered_files = _normalize_changed_files(changed_files)
    if not ordered_files:
        return []

    eff_base = detect_base_branch(repo_path, base_branch=base_branch)
    slug = _sanitize_branch_slug(change_id)
    total_parts = math.ceil(len(ordered_files) / max_files)

    batches: list[PRBatch] = []
    for idx in range(total_parts):
        part_num = idx + 1
        chunk = ordered_files[idx * max_files : (idx + 1) * max_files]
        if total_parts == 1:
            branch_name = f"docgraph/{slug}"
            batch_title = title
        else:
            branch_name = f"docgraph/{slug}-part-{part_num}"
            batch_title = f"{title} (Part {part_num}/{total_parts})"

        batch_body = body.strip()
        if total_parts > 1:
            part_header = f"Batch {part_num} of {total_parts} ({len(chunk)} files)."
            batch_body = f"{part_header}\n\n{batch_body}".strip()

        batches.append(
            PRBatch(
                part=part_num,
                total_parts=total_parts,
                branch_name=branch_name,
                base_branch=eff_base,
                title=batch_title,
                files=chunk,
                commit_sha=None,
                body=batch_body,
            )
        )

    return batches


def _git_identity_args(repo: Path) -> list[str]:
    """Return -c user.name/email flags only if git identity is missing in repo config."""
    name_proc = _run_git(repo, ["config", "--get", "user.name"])
    email_proc = _run_git(repo, ["config", "--get", "user.email"])
    args: list[str] = []
    if name_proc is None or name_proc.returncode != 0 or not name_proc.stdout.strip():
        args.extend(["-c", f"user.name={_DEFAULT_GIT_USER}"])
    if email_proc is None or email_proc.returncode != 0 or not email_proc.stdout.strip():
        args.extend(["-c", f"user.email={_DEFAULT_GIT_EMAIL}"])
    return args


def create_pr_batches(
    repo_path: Path | str,
    changed_files: list[str],
    change_id: str,
    title: str,
    body: str = "",
    max_files: int = 50,
    base_branch: str | None = None,
) -> list[PRBatch]:
    """Create feature branch(es) off base_branch and commit <= max_files files per batch.

    Never commits directly to ``main`` (or any base branch). Returns an empty list
    if ``repo_path`` is not a git repository, has no commits yet, or has no changed files.
    """
    if max_files < 1:
        raise ValueError("max_files must be >= 1")

    repo = Path(repo_path).resolve()
    if not is_git_repo(repo):
        return []

    head_sha = get_head_commit(repo)
    if not head_sha:
        # Repo has no commits yet; refuse to create an orphan commit on main.
        return []

    batches = plan_pr_batches(
        repo_path=repo,
        changed_files=changed_files,
        change_id=change_id,
        title=title,
        body=body,
        max_files=max_files,
        base_branch=base_branch,
    )
    if not batches:
        return []

    eff_base = batches[0].base_branch
    # Verify base_branch resolves to a valid commit; fall back to HEAD commit if needed.
    verify_proc = _run_git(repo, ["rev-parse", "--verify", f"{eff_base}^{{commit}}"])
    base_ref = eff_base if (verify_proc is not None and verify_proc.returncode == 0) else head_sha

    identity_args = _git_identity_args(repo)

    for batch in batches:
        # Guard against ever committing directly onto main/master.
        if batch.branch_name in ("main", "master"):
            raise RuntimeError(f"Refusing to commit directly to protected branch '{batch.branch_name}'.")

        checkout_proc = _run_git(repo, ["checkout", "-B", batch.branch_name, base_ref])
        if checkout_proc is None or checkout_proc.returncode != 0:
            err = checkout_proc.stderr.strip() if checkout_proc else "git unavailable"
            raise RuntimeError(
                f"Failed to create branch '{batch.branch_name}' from '{base_ref}': {err}"
            )

        # Ensure only this batch's files are staged.
        _run_git(repo, ["reset", "-q"])
        add_proc = _run_git(repo, ["add", "-A", "--", *batch.files])
        if add_proc is None or add_proc.returncode != 0:
            err = add_proc.stderr.strip() if add_proc else "git unavailable"
            raise RuntimeError(f"Failed to stage files on '{batch.branch_name}': {err}")

        diff_proc = _run_git(repo, ["diff", "--cached", "--quiet"])
        if diff_proc is not None and diff_proc.returncode != 0:
            commit_msg = batch.title if not batch.body else f"{batch.title}\n\n{batch.body}"
            commit_proc = _run_git(
                repo,
                [*identity_args, "commit", "-m", commit_msg],
            )
            if commit_proc is None or commit_proc.returncode != 0:
                err = commit_proc.stderr.strip() if commit_proc else "git unavailable"
                raise RuntimeError(f"Failed to commit batch on '{batch.branch_name}': {err}")

        batch.commit_sha = get_head_commit(repo)

    return batches
