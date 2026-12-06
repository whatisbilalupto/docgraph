"""Data models for DocGraph V2 RBAC and multi-step approval workflows."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Role(str, Enum):
    """DocGraph governance roles."""

    WRITER = "writer"
    LEAD = "lead"
    ADMIN = "admin"


class WorkflowStatus(str, Enum):
    """Supported change workflow lifecycle states."""

    DRAFT = "draft"
    PENDING_REVIEW = "pending-review"
    APPROVED = "approved"
    APPLIED = "applied"
    MERGED = "merged"
    REJECTED = "rejected"


class ApprovalRecord(BaseModel):
    """Single immutable row from the SQLite `approvals` audit log."""

    id: int | None = None
    change_id: str
    approver: str
    role: str
    timestamp: str
    decision: str
    action_type: str = ""
    file_count: int = 0
    reason: str = ""


class ChangeWorkflow(BaseModel):
    """Persisted workflow state for a change in SQLite `change_workflows`."""

    change_id: str
    proposer: str = ""
    action_type: str = "edit"
    file_count: int = 0
    status: str = WorkflowStatus.DRAFT.value
    summary: str = ""
    created_at: str = ""
    updated_at: str = ""


class ApprovalDecisionResult(BaseModel):
    """Outcome of evaluating and persisting an approval or rejection action."""

    allowed: bool
    status_code: int
    change_id: str
    status: str
    detail: str
    role: str
    approver: str
    action_type: str = "edit"
    file_count: int = 0
    requires_lead: bool = False
    requires_admin: bool = False
    chain: str = ""
    workflow: ChangeWorkflow | None = None
    approvals: list[ApprovalRecord] = Field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
