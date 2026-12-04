"""Data models and validation errors for DocGraph change intents."""

from __future__ import annotations

from enum import Enum
import fnmatch
import posixpath
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator
import yaml

DEFAULT_EXCLUDE_PATTERNS: tuple[str, ...] = (
    "*changelog*",
    "*release-notes*",
    "*release_notes*",
    "*whats-new*",
)

_CHANGELOG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"change[-_\s]?logs?", re.IGNORECASE),
    re.compile(r"release[-_\s]?notes?", re.IGNORECASE),
    re.compile(r"what['’]?s[-_\s]?new", re.IGNORECASE),
    re.compile(r"what[-_\s]?is[-_\s]?new", re.IGNORECASE),
    re.compile(r"whatsnew", re.IGNORECASE),
)


class ChangeType(str, Enum):
    """Supported semantic documentation change types."""

    DEPRECATE = "deprecate"
    COMMAND_CHANGE = "command_change"
    TERMINOLOGY_CHANGE = "terminology_change"
    VERSION_BUMP = "version_bump"
    PRODUCT_RENAME = "product_rename"


class IntentValidationError(ValueError):
    """Raised when a change intent is invalid, incomplete, or ambiguous."""

    def __init__(
        self,
        message: str,
        code: str = "validation_error",
        questions: list[str] | None = None,
    ) -> None:
        self.message = message
        self.code = code
        self.questions: list[str] = list(questions) if questions is not None else []
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        """Return a structured dictionary representation of the validation error."""
        return {
            "error": self.message,
            "code": self.code,
            "questions": list(self.questions),
        }


def matches_changelog_indicators(
    file_path: str,
    title: str = "",
    topic_id: str = "",
) -> bool:
    """Return True if file_path, title, or topic_id indicates a changelog/release-notes topic."""
    norm_path = file_path.replace("\\", "/").strip()
    candidates = [norm_path, posixpath.basename(norm_path), title.strip(), topic_id.strip()]
    for candidate in candidates:
        if not candidate:
            continue
        if any(pattern.search(candidate) for pattern in _CHANGELOG_PATTERNS):
            return True
    return False


class ChangeIntent(BaseModel):
    """Structured representation of a validated documentation change intent."""

    change_id: str
    type: ChangeType
    product: str
    version: str
    replacement_version: str | None = None
    replacement_topic: str | None = None
    eol_date: str | None = None
    action_mode: str = "mode_b"
    old_command: str | None = None
    new_command: str | None = None
    old_term: str | None = None
    new_term: str | None = None
    new_product: str | None = None
    target_topics: list[str] = Field(default_factory=list)
    exclude_changelogs: bool = True
    exclude_patterns: list[str] = Field(
        default_factory=lambda: list(DEFAULT_EXCLUDE_PATTERNS)
    )
    description: str = ""

    @model_validator(mode="before")
    @classmethod
    def _accept_change_type_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and "type" not in data and "change_type" in data:
            copied = dict(data)
            copied["type"] = copied.pop("change_type")
            return copied
        return data

    @property
    def change_type(self) -> ChangeType:
        """Alias for `type` to support callers reading `.change_type`."""
        return self.type

    @field_validator("target_topics", mode="before")
    @classmethod
    def _coerce_target_topics(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            return [stripped] if stripped else []
        return [str(item) for item in value]

    @field_validator("exclude_patterns", mode="before")
    @classmethod
    def _coerce_exclude_patterns(cls, value: Any) -> list[str]:
        if value is None:
            return list(DEFAULT_EXCLUDE_PATTERNS)
        if isinstance(value, str):
            stripped = value.strip()
            return [stripped] if stripped else []
        return [str(item) for item in value]

    @field_validator("exclude_changelogs", mode="before")
    @classmethod
    def _coerce_exclude_changelogs(cls, value: Any) -> bool:
        if value is None:
            return True
        return bool(value)

    @field_validator("action_mode", mode="before")
    @classmethod
    def _coerce_action_mode(cls, value: Any) -> str:
        if value is None:
            return "mode_b"
        text = str(value).strip()
        return text or "mode_b"

    @field_validator("description", mode="before")
    @classmethod
    def _coerce_description(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value)

    def is_topic_excluded(
        self,
        file_path: str,
        title: str = "",
        topic_id: str = "",
        status: str = "",
    ) -> bool:
        """Return True if a topic should be excluded from impact/edits for this intent."""
        del status  # Reserved for caller metadata parity; exclusion rules use path/title/id.
        if self.exclude_changelogs and matches_changelog_indicators(
            file_path=file_path,
            title=title,
            topic_id=topic_id,
        ):
            return True

        patterns = self.exclude_patterns
        if not self.exclude_changelogs:
            default_set = set(DEFAULT_EXCLUDE_PATTERNS)
            patterns = [p for p in patterns if p not in default_set]

        if not patterns:
            return False

        norm_path = file_path.replace("\\", "/").strip().lower()
        basename = posixpath.basename(norm_path)
        candidates = [c for c in (norm_path, basename, title.strip().lower(), topic_id.strip().lower()) if c]

        for pattern in patterns:
            pat = pattern.strip().lower()
            if not pat:
                continue
            for candidate in candidates:
                if fnmatch.fnmatchcase(candidate, pat):
                    return True

        return False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this intent."""
        return self.model_dump(mode="json")

    def to_yaml(self) -> str:
        """Serialize this change intent to YAML."""
        return yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True)
