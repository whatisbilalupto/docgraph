"""Pydantic models and enums for the DocGraph GitHub/GitLab PR bot."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ProviderType(str, Enum):
    """Supported Git hosting providers for DocGraph PR webhooks."""

    GITHUB = "github"
    GITLAB = "gitlab"


class BotRunStatus(str, Enum):
    """Lifecycle status values persisted in SQLite bot_runs."""

    ANALYZED = "analyzed"
    TOO_LARGE = "too_large"
    TIMEOUT = "timeout"
    APPROVED = "approved"
    BLOCKED_RBAC = "blocked_rbac"
    REJECTED = "rejected"
    ERROR = "error"


class RBACRole(str, Enum):
    """RBAC roles for PR bot approval governance."""

    WRITER = "writer"
    LEAD = "lead"
    ADMIN = "admin"
    UNKNOWN = "unknown"


class BotImpactSummary(BaseModel):
    """Structured impact & validation summary computed for a PR's changed files."""

    impacted_topics: int = 0
    impacted_links: int = 0
    broken_links: int = 0
    deprecated_in_active_map: int = 0
    conrefs_need_review: int = 0
    changed_dita_files: list[str] = Field(default_factory=list)
    impacted_topic_files: list[str] = Field(default_factory=list)
    conref_files: list[str] = Field(default_factory=list)
    broken_link_details: list[dict[str, Any]] = Field(default_factory=list)
    deprecated_details: list[dict[str, Any]] = Field(default_factory=list)
    parse_errors: list[dict[str, Any]] = Field(default_factory=list)
    build_summary: str = ""
    build_reports: list[dict[str, Any]] = Field(default_factory=list)


class BotRunRecord(BaseModel):
    """Serializable representation of a row in SQLite bot_runs."""

    id: int | None = None
    provider: str
    repo: str
    pr_number: int
    title: str = ""
    author: str = ""
    changed_files: list[str] = Field(default_factory=list)
    excluded_topics: list[str] = Field(default_factory=list)
    impact_summary: dict[str, Any] = Field(default_factory=dict)
    comment_markdown: str = ""
    status: str = BotRunStatus.ANALYZED.value
    created_at: str = ""
    updated_at: str = ""


class BotCommentCommand(BaseModel):
    """Parsed /docgraph command from a PR or MR comment."""

    command: str
    topic: str | None = None
    approve_conrefs: bool = False
