"""Pydantic models for the DocGraph DITA-OT publishing bridge."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import os
import re
from typing import Any
import uuid

from pydantic import BaseModel, Field, field_validator

_ENV_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def expand_env_placeholders(value: str | None) -> str:
    """Expand ${VAR} placeholders from os.environ, resolving unset vars to empty string."""
    if not value:
        return ""
    expanded = _ENV_PLACEHOLDER_RE.sub(
        lambda m: os.environ.get(m.group(1), ""),
        str(value).strip(),
    )
    return expanded.strip()


class BuildStatus(str, Enum):
    """Lifecycle outcomes for a DITA-OT build."""

    SUCCESS = "success"
    WARNING = "warning"
    FAILED = "failed"
    SKIPPED = "skipped"


class DitaOtConfig(BaseModel):
    """Configuration for DITA-OT executable resolution, formats, and concurrency."""

    dita_ot_path_env: str = "DITA_OT_HOME"
    dita_ot_path: str | None = "${DITA_OT_HOME}"
    default_format: str = "html5"
    formats: list[str] = Field(default_factory=lambda: ["html5"])
    optional_formats: list[str] = Field(default_factory=lambda: ["pdf"])
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_parallel_builds: int = Field(default=2, ge=1)

    @field_validator("default_format", mode="before")
    @classmethod
    def _normalize_default_format(cls, value: Any) -> str:
        val = str(value or "html5").strip().lower()
        return val or "html5"

    @field_validator("formats", "optional_formats", mode="before")
    @classmethod
    def _normalize_format_list(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        return [str(v).strip().lower() for v in value if str(v).strip()]

    def allowed_formats(self) -> list[str]:
        """Return all configured primary and optional output formats."""
        seen: set[str] = set()
        result: list[str] = []
        for fmt in [*self.formats, *self.optional_formats]:
            norm = fmt.strip().lower()
            if norm and norm not in seen:
                seen.add(norm)
                result.append(norm)
        if not result:
            result.append(self.default_format)
        return result

    def resolve_home_path(self, override: str | None = None) -> str:
        """Resolve DITA_OT_HOME from override, configured env var, or config path."""
        if override is not None and str(override).strip():
            return expand_env_placeholders(str(override))
        env_name = (self.dita_ot_path_env or "DITA_OT_HOME").strip()
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            return env_val
        if env_name != "DITA_OT_HOME":
            fallback_env = os.environ.get("DITA_OT_HOME", "").strip()
            if fallback_env:
                return fallback_env
        if self.dita_ot_path:
            return expand_env_placeholders(self.dita_ot_path)
        return ""


class BuildWarningItem(BaseModel):
    """Structured warning extracted from DITA-OT output."""

    message: str
    topic_path: str = ""
    line: int | None = None
    code: str = ""
    raw: str = ""


class BuildReport(BaseModel):
    """Structured result of a single DITA-OT map build."""

    build_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    map: str
    format: str = "html5"
    status: str = BuildStatus.SUCCESS.value
    warnings: list[str] = Field(default_factory=list)
    warning_details: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    broken_links: list[str] = Field(default_factory=list)
    missing_keys: list[str] = Field(default_factory=list)
    duration: float = 0.0
    message: str = ""
    output_dir: str = ""
    log_output: str = ""
    ditaval_file: str = ""
    command: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this report."""
        return self.model_dump(mode="json")


class BatchBuildResult(BaseModel):
    """Result of building all DITA maps in the INCLUDES closure for changed files."""

    changed_files: list[str] = Field(default_factory=list)
    impacted_maps: list[str] = Field(default_factory=list)
    format: str = "html5"
    status: str = BuildStatus.SUCCESS.value
    builds: list[BuildReport] = Field(default_factory=list)
    total_maps: int = 0
    total_warnings: int = 0
    total_errors: int = 0
    total_broken_links: int = 0
    total_missing_keys: int = 0
    duration: float = 0.0
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this batch result."""
        return self.model_dump(mode="json")
