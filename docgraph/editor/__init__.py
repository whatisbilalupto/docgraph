"""Safe DITA XML patch proposal, deprecation editing, and PR batch package."""

from __future__ import annotations

from pathlib import Path

from docgraph.editor.deprecation import apply_deprecation_mode_b
from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.editor.models import ApplyResult, FixedXref, FlaggedConref, PRBatch
from docgraph.impact.models import ImpactReport
from docgraph.intent.models import ChangeIntent, ChangeType

__all__ = [
    "ApplyResult",
    "FixedXref",
    "FlaggedConref",
    "PRBatch",
    "apply_change",
    "apply_deprecation_mode_b",
    "create_pr_batches",
    "plan_pr_batches",
]


def apply_change(
    repo_path: Path | str,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool = False,
    create_pr: bool = True,
    max_pr_files: int = 50,
    report_path: Path | str | None = None,
    base_branch: str | None = None,
) -> ApplyResult:
    """Dispatch a validated ChangeIntent and ImpactReport to the appropriate safe editor."""
    if intent.type == ChangeType.DEPRECATE:
        return apply_deprecation_mode_b(
            repo_path=repo_path,
            intent=intent,
            report=report,
            dry_run=dry_run,
            create_pr=create_pr,
            max_pr_files=max_pr_files,
            report_path=report_path,
            base_branch=base_branch,
        )

    raise NotImplementedError(
        f"Editing for change type '{intent.type.value}' is not implemented in Phase 5."
    )
