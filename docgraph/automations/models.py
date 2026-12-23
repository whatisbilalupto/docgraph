"""Pydantic v2 models and safety exceptions for DocGraph v4 automations."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TriggerType = Literal["cron", "webhook", "feedback", "changelog"]
RunStatus = Literal["draft_ready", "approved", "rejected", "noop", "failed"]


class ApprovalRequiredError(ValueError):
    """Raised when an operation attempts to approve/apply a run without explicit approval=True."""


class AutomationConfig(BaseModel):
    """Configuration record for a scheduled, webhook, feedback, or changelog automation."""

    id: str = ""
    name: str
    trigger_type: TriggerType
    schedule: str = ""
    source_repo: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    last_run_at: str = ""
    created_at: str = ""


class AutomationRunResult(BaseModel):
    """Recorded execution result of an automation pipeline run."""

    id: str = ""
    automation_id: str = ""
    trigger_type: TriggerType = "webhook"
    status: RunStatus = "draft_ready"
    summary_changed: list[str] = Field(default_factory=list)
    summary_covered: list[str] = Field(default_factory=list)
    summary_reason: str = ""
    draft_diff: str = ""
    change_yaml: str = ""
    target_files: list[str] = Field(default_factory=list)
    approval_required: bool = True
    approved_by: str = ""
    mode: Literal["llm", "rule-based"] = "rule-based"
    created_at: str = ""
    resolved_at: str = ""
