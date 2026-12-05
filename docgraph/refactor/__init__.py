"""DocGraph V2 automated topic split and merge refactoring package."""

from __future__ import annotations

from docgraph.placement.models import ApprovalRequiredError
from docgraph.refactor.merge import load_merge_plan, merge_topics
from docgraph.refactor.models import (
    ConrefUpdate,
    FlaggedXref,
    InvalidSplitPlanError,
    KeydefRewrite,
    MergeBlockedError,
    MergePlan,
    MergeResult,
    SplitPlan,
    SplitResult,
    SplitTargetSpec,
    SplitTopicInfo,
    XrefRewrite,
)
from docgraph.refactor.split import load_split_plan, split_topic

__all__ = [
    "ApprovalRequiredError",
    "ConrefUpdate",
    "FlaggedXref",
    "InvalidSplitPlanError",
    "KeydefRewrite",
    "MergeBlockedError",
    "MergePlan",
    "MergeResult",
    "SplitPlan",
    "SplitResult",
    "SplitTargetSpec",
    "SplitTopicInfo",
    "XrefRewrite",
    "load_merge_plan",
    "load_split_plan",
    "merge_topics",
    "split_topic",
]
