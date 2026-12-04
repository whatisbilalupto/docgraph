"""Dataclass models for the DocGraph workspace indexer."""

from __future__ import annotations

from dataclasses import dataclass, field

from docgraph.parser.models import ParseErrorInfo


@dataclass
class IndexResult:
    """Summary of a full or incremental repository indexing run."""

    mode: str
    repo_path: str
    db_path: str
    files_scanned: int
    files_parsed: list[str] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)
    neighbor_files: list[str] = field(default_factory=list)
    deleted_files: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    errors: list[ParseErrorInfo] = field(default_factory=list)
    topics_count: int = 0
    maps_count: int = 0
    edges_count: int = 0
    duration_ms: float = 0.0
