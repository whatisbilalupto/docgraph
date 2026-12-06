"""Data models for DocGraph V2 translation and localization impact tracking."""

from __future__ import annotations

from enum import Enum
import json
from typing import Any

from pydantic import BaseModel, Field


class TranslationStatus(str, Enum):
    """Lifecycle status values persisted in SQLite translation_status."""

    VALID = "valid"
    INVALID = "invalid"
    NEEDS_REVIEW = "needs-review"


class TranslationUnit(BaseModel):
    """Single element-level translation unit parsed from XLIFF 1.2 or 2.0."""

    element_id: str
    language: str
    topic_id: str = ""
    file_path: str = ""
    source_text: str = ""
    target_text: str = ""
    xliff_file: str = ""
    xliff_version: str = "1.2"
    status: str = TranslationStatus.VALID.value
    last_change_id: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class TranslationImpactItem(BaseModel):
    """Impacted translatable element and its affected target languages."""

    element_id: str
    topic_id: str = ""
    file_path: str = ""
    languages: list[str] = Field(default_factory=list)
    status: str = TranslationStatus.INVALID.value


class TranslationImpactReport(BaseModel):
    """Structured translation impact report produced after a DITA source edit."""

    change_id: str
    changed_elements: list[str] = Field(default_factory=list)
    affected_languages: list[str] = Field(default_factory=list)
    invalid_count: int = 0
    impacted_items: list[TranslationImpactItem] = Field(default_factory=list)
    report_markdown: str = ""
    report_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)
