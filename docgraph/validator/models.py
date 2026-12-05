"""Data models and exceptions for DocGraph DITA validation and edit safety."""

from __future__ import annotations

from enum import Enum
import json
from typing import Any

from pydantic import BaseModel, Field


class ValidationSeverity(str, Enum):
    """Severity level of a DITA repository validation issue."""

    ERROR = "error"
    WARNING = "warning"


class IssueCode(str, Enum):
    """Canonical validation issue codes produced by DitaValidator."""

    INVALID_XML = "invalid_xml"
    BROKEN_XREF = "broken_xref"
    DEPRECATED_IN_ACTIVE_MAP = "deprecated_in_active_map"
    UNDEFINED_KEYREF = "undefined_keyref"
    MISSING_CONREF_ID = "missing_conref_id"
    CONCURRENT_MODIFICATION = "concurrent_modification"


class ConcurrentEditError(RuntimeError):
    """Raised when a file's SHA-256 hash changed unexpectedly during an edit operation."""

    def __init__(
        self,
        file_path: str,
        expected_hash: str,
        actual_hash: str,
        message: str | None = None,
    ) -> None:
        self.file_path = file_path
        self.expected_hash = expected_hash
        self.actual_hash = actual_hash
        if message is None:
            actual_desc = actual_hash if actual_hash else "<missing>"
            message = (
                f"Concurrent modification detected for '{file_path}': "
                f"expected sha256 '{expected_hash}', found '{actual_desc}'."
            )
        super().__init__(message)


class ValidationIssue(BaseModel):
    """Single structural, reference, or safety issue found during validation."""

    code: str
    severity: ValidationSeverity = ValidationSeverity.ERROR
    file_path: str
    line: int = 0
    message: str
    target: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class ValidationReport(BaseModel):
    """Complete validation report for a DITA repository."""

    valid: bool
    repo_path: str
    files_checked: int
    issues: list[ValidationIssue] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this report."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize this validation report to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)
