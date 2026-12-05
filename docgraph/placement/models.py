"""Data models for DocGraph Phase 7 topic placement, duplicate detection, and orphan analysis."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field


class ApprovalRequiredError(PermissionError):
    """Raised when attempting to insert a topicref into a DITA map without human approval."""


class DuplicateMatch(BaseModel):
    """Existing indexed topic that closely matches a proposed new topic."""

    node_key: str
    file_path: str
    title: str = ""
    similarity: float
    suggested_xref: str = ""
    suggested_conref: str = ""


class MapSuggestion(BaseModel):
    """Ranked DITA map placement suggestion for a new topic."""

    map_file_path: str
    map_node_key: str
    map_title: str = ""
    score: float
    confidence: float
    insert_after_file: str = ""
    insert_after_title: str = ""
    insert_position_index: int = 0
    chapter_title: str = ""
    shared_entities: list[str] = Field(default_factory=list)
    reason: str = ""


class PlacementProposal(BaseModel):
    """Complete placement analysis result for a proposed new DITA topic."""

    new_topic_path: str
    status: str
    blocked: bool = False
    questions: list[str] = Field(default_factory=list)
    product: str = ""
    version: str = ""
    audience: str = ""
    duplicate_matches: list[DuplicateMatch] = Field(default_factory=list)
    suggestions: list[MapSuggestion] = Field(default_factory=list)
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this proposal."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize this placement proposal to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)


class OrphanTopic(BaseModel):
    """DITA topic present in the knowledge graph that is not included by any map."""

    node_key: str
    file_path: str
    id: str = ""
    title: str = ""
    product: str = ""
    version: str = ""
    audience: str = ""
    status: str = ""


class InsertResult(BaseModel):
    """Result of inserting a <topicref> for a new topic into a DITA map."""

    map_file_path: str
    topic_file_path: str
    insert_after_file: str = ""
    approved: bool = False
    inserted: bool = False
    message: str = ""
