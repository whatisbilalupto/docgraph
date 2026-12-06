"""Dataclass models for DocGraph DITAVAL conditional profiles and taxonomy validation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


VALID_DITAVAL_ACTIONS: frozenset[str] = frozenset(
    {"include", "exclude", "passthrough", "flag"}
)


@dataclass
class DitavalRule:
    """Single filtering rule parsed from a DITAVAL <prop> or <revprop> element."""

    att: str = ""
    val: str = ""
    action: str = "include"

    def to_dict(self) -> dict[str, Any]:
        """Serialize rule to a plain dictionary."""
        return {"att": self.att, "val": self.val, "action": self.action}


@dataclass
class DitavalProfile:
    """Parsed DITAVAL conditional processing profile."""

    name: str
    file_path: str = ""
    rules: list[DitavalRule] = field(default_factory=list)
    conditions: dict[str, Any] = field(default_factory=dict)
    id: int | None = None
    repo_id: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize profile to a JSON-friendly dictionary."""
        return {
            "id": self.id,
            "repo_id": self.repo_id,
            "name": self.name,
            "file_path": self.file_path,
            "conditions": self.conditions,
            "rules": [r.to_dict() for r in self.rules],
        }


@dataclass
class SubjectSchemeDefinition:
    """Allowed values enumerated for a DITA attribute inside a subjectScheme map."""

    attribute: str
    allowed_values: list[str] = field(default_factory=list)
    file_path: str = ""
    subject_defs: dict[str, list[str]] = field(default_factory=dict)
    id: int | None = None
    repo_id: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize scheme definition to a JSON-friendly dictionary."""
        return {
            "id": self.id,
            "repo_id": self.repo_id,
            "attribute": self.attribute,
            "allowed_values": list(self.allowed_values),
            "file_path": self.file_path,
        }


@dataclass
class TaxonomyViolation:
    """Taxonomy validation violation when an attribute value violates a subjectScheme."""

    topic_id: str
    attribute: str
    value: str
    error: str
    suggestion: str | None = None
    file_path: str = ""
    allowed_values: list[str] = field(default_factory=list)
    line: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize violation to a JSON-friendly dictionary."""
        return {
            "topic_id": self.topic_id,
            "file_path": self.file_path,
            "attribute": self.attribute,
            "value": self.value,
            "error": self.error,
            "suggestion": self.suggestion,
            "allowed_values": list(self.allowed_values),
            "line": self.line,
        }


@dataclass
class TaxonomyValidationReport:
    """Result of validating a repository against configured subjectScheme taxonomies."""

    valid: bool
    repo_id: int = 1
    schemes_checked: int = 0
    topics_checked: int = 0
    violations: list[TaxonomyViolation] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize validation report to a JSON-friendly dictionary."""
        return {
            "valid": self.valid,
            "repo_id": self.repo_id,
            "schemes_checked": self.schemes_checked,
            "topics_checked": self.topics_checked,
            "violations": [v.to_dict() for v in self.violations],
        }


@dataclass
class FilteredImpactReport:
    """Impact analysis partitioned by a DITAVAL deliverable profile."""

    ditaval_profile_id: int | None = None
    profile_name: str = ""
    global_impact: list[dict[str, Any]] = field(default_factory=list)
    filtered_impact: list[dict[str, Any]] = field(default_factory=list)
    excluded_by_filter: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize filtered impact report to a JSON-friendly dictionary."""
        return {
            **asdict(self),
            "counts": {
                "global": len(self.global_impact),
                "filtered": len(self.filtered_impact),
                "excluded": len(self.excluded_by_filter),
            },
        }
