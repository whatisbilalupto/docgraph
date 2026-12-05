"""Safe DITA XML patch proposal, deprecation editing, and PR batch package."""

from __future__ import annotations

from pathlib import Path

from docgraph.editor.command_terminology import apply_command_terminology_change
from docgraph.editor.deprecation import apply_deprecation_mode_b
from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.editor.hardening import (
    TopicReferencedError,
    V2StubProposal,
    apply_product_rename,
    apply_version_bump,
    delete_topic,
    merge_topics_stub,
    rename_or_move_topic,
    split_topic_stub,
)
from docgraph.editor.models import (
    ApplyResult,
    FixedKeydef,
    FixedOccurrence,
    FixedXref,
    FlaggedConref,
    PRBatch,
)
from docgraph.impact.models import ImpactReport
from docgraph.intent.models import ChangeIntent, ChangeType

__all__ = [
    "ApplyResult",
    "FixedKeydef",
    "FixedOccurrence",
    "FixedXref",
    "FlaggedConref",
    "PRBatch",
    "TopicReferencedError",
    "V2StubProposal",
    "apply_change",
    "apply_command_terminology_change",
    "apply_deprecation_mode_b",
    "apply_product_rename",
    "apply_version_bump",
    "create_pr_batches",
    "delete_topic",
    "merge_topics_stub",
    "plan_pr_batches",
    "rename_or_move_topic",
    "split_topic_stub",
]


def apply_change(
    repo_path: Path | str,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool = False,
    create_pr: bool = True,
    approve_conref_sources: bool = False,
    max_pr_files: int = 50,
    report_path: Path | str | None = None,
    base_branch: str | None = None,
    expected_hashes: dict[str, str] | None = None,
    approved_files: list[str] | None = None,
    rejected_files: list[str] | None = None,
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
            expected_hashes=expected_hashes,
            approved_files=approved_files,
            rejected_files=rejected_files,
        )

    if intent.type in (ChangeType.COMMAND_CHANGE, ChangeType.TERMINOLOGY_CHANGE):
        return apply_command_terminology_change(
            repo_path=repo_path,
            intent=intent,
            report=report,
            dry_run=dry_run,
            create_pr=create_pr,
            approve_conref_sources=approve_conref_sources,
            max_pr_files=max_pr_files,
            report_path=report_path,
            base_branch=base_branch,
            expected_hashes=expected_hashes,
            approved_files=approved_files,
            rejected_files=rejected_files,
        )

    if intent.type == ChangeType.PRODUCT_RENAME:
        return apply_product_rename(
            repo_path=repo_path,
            intent=intent,
            report=report,
            dry_run=dry_run,
            create_pr=create_pr,
            approved_files=approved_files,
            rejected_files=rejected_files,
            max_pr_files=max_pr_files,
            report_path=report_path,
            base_branch=base_branch,
            expected_hashes=expected_hashes,
        )

    if intent.type == ChangeType.VERSION_BUMP:
        return apply_version_bump(
            repo_path=repo_path,
            intent=intent,
            report=report,
            dry_run=dry_run,
            create_pr=create_pr,
            approved_files=approved_files,
            rejected_files=rejected_files,
            max_pr_files=max_pr_files,
            report_path=report_path,
            base_branch=base_branch,
            expected_hashes=expected_hashes,
        )

    raise NotImplementedError(
        f"Editing for change type '{intent.type.value}' is not implemented yet."
    )
