"""Data models for DocGraph impact analysis reports."""

from __future__ import annotations

from enum import Enum
import json
from typing import Any

from pydantic import BaseModel, Field


class ImpactClassification(str, Enum):
    """Classification buckets for topics impacted by a documentation change."""

    AUTO_FIXABLE = "auto-fixable"
    NEEDS_REVIEW = "needs-review"
    KEEP_AS_IS = "keep-as-is"
    NEEDS_SCREENSHOT = "needs-screenshot"


class ImpactedTopic(BaseModel):
    """Structured impact record for a single DITA topic node."""

    node_key: str
    file_path: str
    id: str = ""
    title: str = ""
    product: str = ""
    version: str = ""
    status: str = ""
    classification: ImpactClassification
    action: str = ""
    reason: str = ""
    hop_distance: int = 0
    via: str = "seed"
    edge_chain: list[str] = Field(default_factory=list)
    is_shared: bool = False
    shared_versions: list[str] = Field(default_factory=list)
    deprecate: bool = False
    conref_flagged: bool = False
    expanded_keys: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class ImpactedKeydef(BaseModel):
    """Structured impact record for a DITA <keydef> matching a command or terminology change."""

    key_name: str
    map_file_path: str
    map_node_key: str
    old_value: str
    new_value: str
    classification: ImpactClassification = ImpactClassification.AUTO_FIXABLE
    action: str = "update-keydef"
    line: int = 0


class ImpactReport(BaseModel):
    """Complete impact analysis report produced by ImpactEngine."""

    change_id: str
    change_type: str
    product: str
    version: str
    replacement_version: str | None = None
    replacement_topic: str | None = None
    total_impacted: int = 0
    summary: dict[str, int] = Field(
        default_factory=lambda: {
            ImpactClassification.AUTO_FIXABLE.value: 0,
            ImpactClassification.NEEDS_REVIEW.value: 0,
            ImpactClassification.KEEP_AS_IS.value: 0,
            ImpactClassification.NEEDS_SCREENSHOT.value: 0,
        }
    )
    impacted_topics: list[ImpactedTopic] = Field(default_factory=list)
    impacted_keydefs: list[ImpactedKeydef] = Field(default_factory=list)
    excluded_topics: list[dict[str, Any]] = Field(default_factory=list)
    key_expansions: list[dict[str, Any]] = Field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this report."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize this impact report to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)
