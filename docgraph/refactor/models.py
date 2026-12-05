"""Data models and exceptions for DocGraph V2 topic split and merge operations."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from docgraph.editor.models import FixedXref, PRBatch


class InvalidSplitPlanError(ValueError):
    """Raised when a split plan is malformed or references missing element IDs."""


class MergeBlockedError(ValueError):
    """Raised when a topic merge is blocked by missing conref target element IDs."""

    def __init__(
        self,
        message: str,
        missing_conrefs: list[dict[str, Any]] | None = None,
    ) -> None:
        self.missing_conrefs: list[dict[str, Any]] = list(missing_conrefs or [])
        super().__init__(message)


class _DictAccessMixin:
    """Allow dict-style lookup on Pydantic sub-models for ergonomic caller access."""

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class SplitTargetSpec(BaseModel):
    """Specification for a single target topic produced by splitting a source topic."""

    title: str
    elements: list[str] = Field(default_factory=list)
    file_path: str | None = None
    topic_id: str | None = None
    shortdesc: str | None = None


class SplitPlan(BaseModel):
    """Validated split plan defining source topic and target topic specs."""

    source_topic: str
    targets: list[SplitTargetSpec] = Field(default_factory=list)
    delete_original: bool = False


class SplitTopicInfo(_DictAccessMixin, BaseModel):
    """Metadata for a new topic created (or proposed) by a topic split."""

    id: str
    title: str
    file_path: str
    elements: list[str] = Field(default_factory=list)


class XrefRewrite(_DictAccessMixin, FixedXref):
    """Rewritten <xref> attribute record with dict-style access."""


class FlaggedXref(_DictAccessMixin, BaseModel):
    """Ambiguous <xref> flagged for human review (never auto-fixed)."""

    source_file: str
    href: str
    line: int = 0
    reason: str = ""


class ConrefUpdate(_DictAccessMixin, BaseModel):
    """Updated @conref attribute pointing to a moved/canonical target."""

    source_file: str
    old_conref: str
    new_conref: str
    element_tag: str = ""
    line: int = 0


class KeydefRewrite(_DictAccessMixin, BaseModel):
    """Rewritten <keydef> @href pointing to a canonical merged topic."""

    map_file: str
    key_name: str = ""
    old_href: str
    new_href: str
    line: int = 0


class SplitResult(BaseModel):
    """Structured result of splitting a DITA topic into multiple smaller topics."""

    source_topic: str
    source_id: str = ""
    original_topic_status: str = ""
    new_topics: list[SplitTopicInfo] = Field(default_factory=list)
    xrefs_rewritten: list[XrefRewrite] = Field(default_factory=list)
    xrefs_flagged: list[FlaggedXref] = Field(default_factory=list)
    conrefs_updated: list[ConrefUpdate] = Field(default_factory=list)
    conref_warnings: list[str] = Field(default_factory=list)
    maps_updated: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    created_files: list[str] = Field(default_factory=list)
    deleted_files: list[str] = Field(default_factory=list)
    report_path: str | None = None
    prs: list[PRBatch] = Field(default_factory=list)
    dry_run: bool = False
    preview: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this result."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize this split result to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)


class MergePlan(BaseModel):
    """Validated merge plan defining canonical and deprecated DITA topics."""

    canonical_topic: str
    deprecated_topics: list[str] = Field(default_factory=list)
    redirect: bool = True
    archive_map: str | None = None


class MergeResult(BaseModel):
    """Structured result of merging deprecated topics into a canonical topic."""

    canonical_topic: str
    canonical_id: str = ""
    deprecated_topics: list[str] = Field(default_factory=list)
    archive_map: str | None = None
    xrefs_rewritten: list[XrefRewrite] = Field(default_factory=list)
    conrefs_rewritten: list[ConrefUpdate] = Field(default_factory=list)
    keydefs_rewritten: list[KeydefRewrite] = Field(default_factory=list)
    maps_updated: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    created_files: list[str] = Field(default_factory=list)
    report_path: str | None = None
    prs: list[PRBatch] = Field(default_factory=list)
    dry_run: bool = False
    preview: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this result."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize this merge result to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)
