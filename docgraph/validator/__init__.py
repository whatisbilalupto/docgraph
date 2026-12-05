"""DITA structural, reference, and concurrent-edit safety validator package."""

from __future__ import annotations

from docgraph.validator.models import (
    ConcurrentEditError,
    IssueCode,
    ValidationIssue,
    ValidationReport,
    ValidationSeverity,
)
from docgraph.validator.safety import (
    EditSafetyGuard,
    capture_file_hashes,
    compute_sha256,
    verify_file_hashes,
)
from docgraph.validator.validator import DitaValidator, validate_repo

__all__ = [
    "ConcurrentEditError",
    "DitaValidator",
    "EditSafetyGuard",
    "IssueCode",
    "ValidationIssue",
    "ValidationReport",
    "ValidationSeverity",
    "capture_file_hashes",
    "compute_sha256",
    "validate_repo",
    "verify_file_hashes",
]
