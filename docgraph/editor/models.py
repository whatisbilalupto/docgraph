"""Data models for DocGraph safe DITA editing and PR batch results."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field


class FlaggedConref(BaseModel):
    """Conref reference flagged for human review (never auto-fixed)."""

    source_file: str
    target: str
    element_tag: str = ""
    line: int = 0
    reason: str = ""


class FixedXref(BaseModel):
    """Cross-reference updated from a deprecated topic to its replacement."""

    source_file: str
    old_href: str
    new_href: str
    line: int = 0


class FixedKeydef(BaseModel):
    """Key definition updated once in a DITA map for a command or terminology change."""

    map_file: str
    key_name: str
    old_value: str
    new_value: str
    line: int = 0


class FixedOccurrence(BaseModel):
    """Safe text replacement applied to a non-error, non-variable XML element."""

    file_path: str
    element_tag: str
    old_text: str
    new_text: str
    line: int = 0


class PRBatch(BaseModel):
    """Metadata for a single git branch / PR batch (<= max_files per batch)."""

    part: int
    total_parts: int
    branch_name: str
    base_branch: str
    title: str
    files: list[str] = Field(default_factory=list)
    commit_sha: str | None = None
    body: str = ""


class ApplyResult(BaseModel):
    """Structured result of applying a documentation change to a DITA repository."""

    change_id: str
    change_type: str
    dry_run: bool = False
    deprecated_files: list[str] = Field(default_factory=list)
    fixed_xrefs: list[FixedXref] = Field(default_factory=list)
    fixed_keydefs: list[FixedKeydef] = Field(default_factory=list)
    fixed_occurrences: list[FixedOccurrence] = Field(default_factory=list)
    fixed_conref_sources: list[str] = Field(default_factory=list)
    flagged_conrefs: list[FlaggedConref] = Field(default_factory=list)
    cleaned_maps: list[str] = Field(default_factory=list)
    archive_map: str | None = None
    report_path: str | None = None
    modified_files: list[str] = Field(default_factory=list)
    created_files: list[str] = Field(default_factory=list)
    prs: list[PRBatch] = Field(default_factory=list)
    counts: dict[str, int] = Field(
        default_factory=lambda: {
            "deprecated": 0,
            "xrefs_fixed": 0,
            "conrefs_flagged": 0,
            "maps_cleaned": 0,
            "kept_as_is": 0,
            "needs_screenshot": 0,
            "total_files_changed": 0,
        }
    )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this result."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize this apply result to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)
