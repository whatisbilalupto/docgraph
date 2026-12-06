"""RBAC configuration loading, policy evaluation, workflow state machine, and immutable audit log."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

import yaml

from docgraph.auth.models import (
    ApprovalDecisionResult,
    ApprovalRecord,
    ChangeWorkflow,
    Role,
    WorkflowStatus,
)

_VALID_ROLES: frozenset[str] = frozenset({Role.WRITER.value, Role.LEAD.value, Role.ADMIN.value})
_VALID_WORKFLOW_STATES: frozenset[str] = frozenset(s.value for s in WorkflowStatus)


def _normalize_rbac_mapping(raw: Any) -> dict[str, str]:
    """Normalize `{users: {user: role}}`, `{roles: ...}`, or `{user: role}` to lowercase."""
    if not isinstance(raw, dict):
        return {}
    if isinstance(raw.get("users"), dict):
        source = raw["users"]
    elif isinstance(raw.get("roles"), dict):
        source = raw["roles"]
    else:
        source = raw

    normalized: dict[str, str] = {}
    for user, role in source.items():
        if isinstance(role, dict):
            role_val = str(role.get("role") or "").strip().lower()
        else:
            role_val = str(role or "").strip().lower()
        user_key = str(user or "").strip().lower()
        if user_key and role_val in _VALID_ROLES:
            normalized[user_key] = role_val
    return normalized


def load_rbac_config(
    config_path: Path | str | None = None,
    repo_path: Path | str | None = None,
) -> dict[str, str]:
    """Load user -> role mapping from `config/rbac.yaml` plus env overrides."""
    merged: dict[str, str] = {}

    candidates: list[Path] = []
    if config_path is not None:
        candidates.append(Path(config_path))
    if repo_path is not None:
        candidates.append(Path(repo_path) / "config" / "rbac.yaml")
    candidates.append(Path("config") / "rbac.yaml")

    for candidate in candidates:
        if candidate.is_file():
            try:
                loaded = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
            except Exception:
                continue
            merged.update(_normalize_rbac_mapping(loaded))
            break

    for env_key in ("DOCGRAPH_RBAC_USERS", "DOCGRAPH_BOT_ROLES"):
        raw_env = os.environ.get(env_key, "").strip()
        if raw_env:
            try:
                parsed = json.loads(raw_env)
                merged.update(_normalize_rbac_mapping(parsed))
            except Exception:
                pass

    return merged


def resolve_user_role(
    username: str | None,
    *,
    config_path: Path | str | None = None,
    repo_path: Path | str | None = None,
    explicit_role: str | None = None,
) -> str:
    """Resolve user's RBAC role. Configured users take precedence; unknown defaults to 'writer'."""
    rbac_map = load_rbac_config(config_path=config_path, repo_path=repo_path)
    user_key = str(username or "").strip().lower()
    if user_key and user_key in rbac_map:
        return rbac_map[user_key]
    exp = str(explicit_role or "").strip().lower()
    if exp in _VALID_ROLES:
        return exp
    return Role.WRITER.value


def ensure_rbac_tables(conn: sqlite3.Connection) -> None:
    """Create `change_workflows`, `approvals`, and append-only triggers in SQLite."""
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS change_workflows (
                change_id TEXT PRIMARY KEY,
                proposer TEXT NOT NULL DEFAULT '',
                action_type TEXT NOT NULL DEFAULT 'edit',
                file_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'draft',
                summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS approvals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                change_id TEXT NOT NULL,
                approver TEXT NOT NULL,
                role TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                decision TEXT NOT NULL,
                action_type TEXT NOT NULL DEFAULT '',
                file_count INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_approvals_change_id ON approvals(change_id);

            CREATE TRIGGER IF NOT EXISTS prevent_approvals_update
            BEFORE UPDATE ON approvals
            BEGIN
                SELECT RAISE(ABORT, 'approvals audit log is immutable and cannot be deleted or modified');
            END;

            CREATE TRIGGER IF NOT EXISTS prevent_approvals_delete
            BEFORE DELETE ON approvals
            BEGIN
                SELECT RAISE(ABORT, 'approvals audit log is immutable and cannot be deleted or modified');
            END;
            """
        )


def _display_name(name: str) -> str:
    if not name:
        return "Unknown"
    return name[0].upper() + name[1:] if name.islower() else name


def _find_role_holder(rbac_map: dict[str, str], target_role: str) -> str:
    for user, role in rbac_map.items():
        if role == target_role:
            return _display_name(user)
    return _display_name(target_role)


def format_approval_chain(
    workflow: ChangeWorkflow | None,
    approvals: list[ApprovalRecord],
    rbac_map: dict[str, str] | None = None,
) -> str:
    """Render human-readable approval chain, e.g. 'Alice proposed, Bob (Lead) approved, Carol (Admin) pending'."""
    parts: list[str] = []
    if workflow and workflow.proposer:
        parts.append(f"{_display_name(workflow.proposer)} proposed")

    approved_roles: set[str] = set()
    rejected = False
    for rec in approvals:
        role_label = rec.role.capitalize() if rec.role else "Writer"
        actor_label = _display_name(rec.approver)
        if rec.decision == "approved":
            approved_roles.add(rec.role.lower())
            parts.append(f"{actor_label} ({role_label}) approved")
        elif rec.decision == "rejected":
            rejected = True
            parts.append(f"{actor_label} ({role_label}) rejected")

    if workflow and not rejected and workflow.status != WorkflowStatus.APPROVED.value:
        rmap = rbac_map or {}
        if workflow.file_count > 50:
            if Role.LEAD.value not in approved_roles:
                parts.append(f"{_find_role_holder(rmap, Role.LEAD.value)} (Lead) pending")
            if Role.ADMIN.value not in approved_roles:
                parts.append(f"{_find_role_holder(rmap, Role.ADMIN.value)} (Admin) pending")
        elif (
            workflow.file_count >= 20
            or workflow.action_type in {"split", "merge", "deprecate", "bot_pr"}
        ) and Role.LEAD.value not in approved_roles and Role.ADMIN.value not in approved_roles:
            parts.append(f"{_find_role_holder(rmap, Role.LEAD.value)} (Lead) pending")

    return ", ".join(parts)


def check_approval_permission(
    *,
    role: str,
    approver: str,
    proposer: str = "",
    action_type: str = "edit",
    file_count: int = 0,
    existing_approved_roles: set[str] | None = None,
    require_lead_for_bot: bool = False,
) -> tuple[bool, int, str, bool, bool, bool]:
    """Evaluate RBAC policy.

    Returns:
        (allowed, status_code, detail, requires_lead, requires_admin, record_partial)
    """
    norm_role = str(role or Role.WRITER.value).strip().lower()
    if norm_role not in _VALID_ROLES:
        norm_role = Role.WRITER.value
    norm_approver = str(approver or "").strip().lower()
    norm_proposer = str(proposer or "").strip().lower()
    norm_action = str(action_type or "edit").strip().lower()
    count = max(0, int(file_count or 0))
    prior_roles = {str(r).strip().lower() for r in (existing_approved_roles or set()) if r}

    # Global V2 rule: no self-approval for > 0 files; writers cannot approve own changes.
    if norm_proposer and norm_approver and norm_approver == norm_proposer and count > 0:
        if norm_role == Role.WRITER.value:
            return (False, 403, "Writers cannot approve their own changes", False, False, False)
        return (False, 403, "Self-approval is not allowed when file_count > 0", False, False, False)

    # Split / Merge always require at least Lead (and Lead+Admin if > 50 files).
    if norm_action in {"split", "merge"} and norm_role not in {Role.LEAD.value, Role.ADMIN.value}:
        return (False, 403, "Lead approval required for split/merge", True, count > 50, False)

    # Deprecate requires Lead (or Lead+Admin if > 50 files).
    if norm_action == "deprecate" and norm_role not in {Role.LEAD.value, Role.ADMIN.value}:
        return (False, 403, "Lead approval required for deprecate", True, count > 50, False)

    # > 50 files: BOTH Lead AND Admin must approve!
    if count > 50:
        if norm_role == Role.WRITER.value:
            return (False, 403, "Need Lead + Admin approval for >50 files", True, True, False)
        combined = prior_roles | {norm_role}
        need_lead = Role.LEAD.value not in combined
        need_admin = Role.ADMIN.value not in combined
        if need_admin and not need_lead:
            return (False, 403, "Need Admin approval for >50 files", False, True, True)
        if need_lead and not need_admin:
            return (False, 403, "Need Lead approval for >50 files", True, False, True)
        if need_lead and need_admin:
            return (False, 403, "Need Lead + Admin approval for >50 files", True, True, False)
        return (True, 200, "Approved by Lead and Admin", False, False, True)

    # 20 <= file_count <= 50: Lead (or Admin) required.
    if 20 <= count <= 50:
        if norm_role not in {Role.LEAD.value, Role.ADMIN.value}:
            return (False, 403, "Lead approval required for 20-50 files", True, False, False)
        return (True, 200, f"Approved by {norm_role}", False, False, True)

    # < 20 files:
    if require_lead_for_bot and norm_role not in {Role.LEAD.value, Role.ADMIN.value}:
        return (False, 403, "Need Lead approval", True, False, False)

    # < 20 files (standard edit): 1 other writer (non-self) OR lead OR admin.
    return (True, 200, f"Approved by {norm_role}", False, False, True)


def _fetch_workflow_and_approvals(
    conn: sqlite3.Connection,
    change_id: str,
) -> tuple[ChangeWorkflow | None, list[ApprovalRecord]]:
    wf_row = conn.execute(
        "SELECT * FROM change_workflows WHERE change_id = ?",
        (change_id,),
    ).fetchone()
    workflow = ChangeWorkflow(**dict(wf_row)) if wf_row else None

    app_rows = conn.execute(
        "SELECT * FROM approvals WHERE change_id = ? ORDER BY id ASC",
        (change_id,),
    ).fetchall()
    approvals = [ApprovalRecord(**dict(r)) for r in app_rows]
    return workflow, approvals


def create_or_update_workflow(
    db_path: Path | str,
    change_id: str,
    *,
    proposer: str = "",
    action_type: str = "edit",
    file_count: int = 0,
    status: str = WorkflowStatus.DRAFT.value,
    summary: str = "",
) -> ChangeWorkflow:
    """Create or update a workflow record in SQLite `change_workflows`."""
    norm_status = str(status or WorkflowStatus.DRAFT.value).strip().lower()
    if norm_status not in _VALID_WORKFLOW_STATES:
        raise ValueError(f"Invalid workflow status '{status}'.")

    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_rbac_tables(conn)
        with conn:
            existing = conn.execute(
                "SELECT * FROM change_workflows WHERE change_id = ?",
                (change_id,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO change_workflows (
                        change_id, proposer, action_type, file_count, status, summary, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        change_id,
                        proposer,
                        action_type or "edit",
                        max(0, int(file_count or 0)),
                        norm_status,
                        summary,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE change_workflows
                    SET proposer = COALESCE(NULLIF(?, ''), proposer),
                        action_type = COALESCE(NULLIF(?, ''), action_type),
                        file_count = CASE WHEN ? > 0 THEN ? ELSE file_count END,
                        status = ?,
                        summary = COALESCE(NULLIF(?, ''), summary),
                        updated_at = ?
                    WHERE change_id = ?
                    """,
                    (
                        proposer,
                        action_type,
                        int(file_count or 0),
                        int(file_count or 0),
                        norm_status,
                        summary,
                        now,
                        change_id,
                    ),
                )
        row = conn.execute(
            "SELECT * FROM change_workflows WHERE change_id = ?",
            (change_id,),
        ).fetchone()
        return ChangeWorkflow(**dict(row))
    finally:
        conn.close()


def submit_approval(
    db_path: Path | str,
    *,
    change_id: str,
    approver: str,
    role: str | None = None,
    proposer: str = "",
    action_type: str = "edit",
    file_count: int = 0,
    summary: str = "",
    reason: str = "",
    repo_path: Path | str | None = None,
    config_path: Path | str | None = None,
    require_lead_for_bot: bool = False,
) -> ApprovalDecisionResult:
    """Evaluate RBAC policy for an approval request and persist workflow + immutable audit log."""
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    rbac_map = load_rbac_config(config_path=config_path, repo_path=repo_path)
    effective_role = resolve_user_role(
        approver,
        config_path=config_path,
        repo_path=repo_path,
        explicit_role=role,
    )
    actor_name = str(approver or effective_role).strip()
    now = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_rbac_tables(conn)

        existing_wf, existing_approvals = _fetch_workflow_and_approvals(conn, change_id)
        eff_proposer = proposer.strip() or (existing_wf.proposer if existing_wf else "")
        eff_action = (
            action_type.strip().lower()
            if action_type and action_type.strip()
            else (existing_wf.action_type if existing_wf else "edit")
        )
        eff_count = int(file_count) if file_count and int(file_count) > 0 else (existing_wf.file_count if existing_wf else 0)

        existing_approved_roles = {
            a.role.lower() for a in existing_approvals if a.decision == "approved"
        }

        allowed, status_code, detail, req_lead, req_admin, record_partial = check_approval_permission(
            role=effective_role,
            approver=actor_name,
            proposer=eff_proposer,
            action_type=eff_action,
            file_count=eff_count,
            existing_approved_roles=existing_approved_roles,
            require_lead_for_bot=require_lead_for_bot,
        )

        with conn:
            if existing_wf is None:
                init_status = (
                    WorkflowStatus.APPROVED.value
                    if allowed
                    else WorkflowStatus.PENDING_REVIEW.value
                )
                conn.execute(
                    """
                    INSERT INTO change_workflows (
                        change_id, proposer, action_type, file_count, status, summary, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        change_id,
                        eff_proposer,
                        eff_action,
                        eff_count,
                        init_status,
                        summary,
                        now,
                        now,
                    ),
                )
            else:
                next_status = (
                    WorkflowStatus.APPROVED.value
                    if allowed
                    else (
                        WorkflowStatus.PENDING_REVIEW.value
                        if existing_wf.status == WorkflowStatus.DRAFT.value or record_partial
                        else existing_wf.status
                    )
                )
                conn.execute(
                    """
                    UPDATE change_workflows
                    SET proposer = ?, action_type = ?, file_count = ?, status = ?,
                        summary = CASE WHEN ? != '' THEN ? ELSE summary END,
                        updated_at = ?
                    WHERE change_id = ?
                    """,
                    (
                        eff_proposer,
                        eff_action,
                        eff_count,
                        next_status,
                        summary,
                        summary,
                        now,
                        change_id,
                    ),
                )

            # Record approval in append-only audit log when permitted OR when partial
            # multi-approver step (Lead or Admin leg of >50 files) succeeds.
            if allowed or record_partial:
                already_recorded = any(
                    a.decision == "approved"
                    and a.approver.lower() == actor_name.lower()
                    and a.role.lower() == effective_role
                    for a in existing_approvals
                )
                if not already_recorded:
                    conn.execute(
                        """
                        INSERT INTO approvals (
                            change_id, approver, role, timestamp, decision, action_type, file_count, reason
                        ) VALUES (?, ?, ?, ?, 'approved', ?, ?, ?)
                        """,
                        (
                            change_id,
                            actor_name,
                            effective_role,
                            now,
                            eff_action,
                            eff_count,
                            reason or detail,
                        ),
                    )

        wf_after, apps_after = _fetch_workflow_and_approvals(conn, change_id)
        chain_str = format_approval_chain(wf_after, apps_after, rbac_map=rbac_map)
        return ApprovalDecisionResult(
            allowed=allowed,
            status_code=status_code,
            change_id=change_id,
            status=wf_after.status if wf_after else WorkflowStatus.PENDING_REVIEW.value,
            detail=detail,
            role=effective_role,
            approver=actor_name,
            action_type=eff_action,
            file_count=eff_count,
            requires_lead=req_lead,
            requires_admin=req_admin,
            chain=chain_str,
            workflow=wf_after,
            approvals=apps_after,
        )
    finally:
        conn.close()


def submit_rejection(
    db_path: Path | str,
    *,
    change_id: str,
    approver: str,
    role: str | None = None,
    proposer: str = "",
    action_type: str = "edit",
    file_count: int = 0,
    reason: str = "",
    repo_path: Path | str | None = None,
    config_path: Path | str | None = None,
) -> ApprovalDecisionResult:
    """Record a rejection in the immutable `approvals` log and set workflow status to `rejected`."""
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    rbac_map = load_rbac_config(config_path=config_path, repo_path=repo_path)
    effective_role = resolve_user_role(
        approver,
        config_path=config_path,
        repo_path=repo_path,
        explicit_role=role,
    )
    actor_name = str(approver or effective_role).strip()
    now = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_rbac_tables(conn)
        existing_wf, _ = _fetch_workflow_and_approvals(conn, change_id)
        eff_proposer = proposer.strip() or (existing_wf.proposer if existing_wf else "")
        eff_action = (
            action_type.strip().lower()
            if action_type and action_type.strip()
            else (existing_wf.action_type if existing_wf else "edit")
        )
        eff_count = int(file_count) if file_count and int(file_count) > 0 else (existing_wf.file_count if existing_wf else 0)

        with conn:
            if existing_wf is None:
                conn.execute(
                    """
                    INSERT INTO change_workflows (
                        change_id, proposer, action_type, file_count, status, summary, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, '', ?, ?)
                    """,
                    (
                        change_id,
                        eff_proposer,
                        eff_action,
                        eff_count,
                        WorkflowStatus.REJECTED.value,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE change_workflows
                    SET status = ?, updated_at = ?
                    WHERE change_id = ?
                    """,
                    (WorkflowStatus.REJECTED.value, now, change_id),
                )

            conn.execute(
                """
                INSERT INTO approvals (
                    change_id, approver, role, timestamp, decision, action_type, file_count, reason
                ) VALUES (?, ?, ?, ?, 'rejected', ?, ?, ?)
                """,
                (
                    change_id,
                    actor_name,
                    effective_role,
                    now,
                    eff_action,
                    eff_count,
                    reason or "Rejected by reviewer",
                ),
            )

        wf_after, apps_after = _fetch_workflow_and_approvals(conn, change_id)
        chain_str = format_approval_chain(wf_after, apps_after, rbac_map=rbac_map)
        return ApprovalDecisionResult(
            allowed=True,
            status_code=200,
            change_id=change_id,
            status=WorkflowStatus.REJECTED.value,
            detail=reason or "Change rejected",
            role=effective_role,
            approver=actor_name,
            action_type=eff_action,
            file_count=eff_count,
            requires_lead=False,
            requires_admin=False,
            chain=chain_str,
            workflow=wf_after,
            approvals=apps_after,
        )
    finally:
        conn.close()


def get_approval_chain(
    db_path: Path | str,
    *,
    change_id: str | None = None,
    repo_path: Path | str | None = None,
    config_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return workflow status, formatted approval chain, and immutable audit log entries."""
    db = Path(db_path)
    rbac_map = load_rbac_config(config_path=config_path, repo_path=repo_path)

    if not db.exists():
        if change_id:
            return {
                "change_id": change_id,
                "status": WorkflowStatus.DRAFT.value,
                "chain": "",
                "workflow": None,
                "approvals": [],
            }
        return {"workflows": [], "approvals": [], "rbac_users": rbac_map}

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_rbac_tables(conn)
        if change_id:
            wf, apps = _fetch_workflow_and_approvals(conn, change_id)
            chain_str = format_approval_chain(wf, apps, rbac_map=rbac_map)
            return {
                "change_id": change_id,
                "status": wf.status if wf else WorkflowStatus.DRAFT.value,
                "chain": chain_str,
                "workflow": wf.model_dump(mode="json") if wf else None,
                "approvals": [a.model_dump(mode="json") for a in apps],
            }

        wf_rows = conn.execute(
            "SELECT * FROM change_workflows ORDER BY updated_at DESC"
        ).fetchall()
        app_rows = conn.execute(
            "SELECT * FROM approvals ORDER BY id DESC LIMIT 200"
        ).fetchall()
        workflows_out: list[dict[str, Any]] = []
        for wrow in wf_rows:
            wf_obj = ChangeWorkflow(**dict(wrow))
            wf_apps = [
                ApprovalRecord(**dict(r))
                for r in conn.execute(
                    "SELECT * FROM approvals WHERE change_id = ? ORDER BY id ASC",
                    (wf_obj.change_id,),
                ).fetchall()
            ]
            d = wf_obj.model_dump(mode="json")
            d["chain"] = format_approval_chain(wf_obj, wf_apps, rbac_map=rbac_map)
            workflows_out.append(d)

        return {
            "workflows": workflows_out,
            "approvals": [dict(r) for r in app_rows],
            "rbac_users": rbac_map,
        }
    finally:
        conn.close()
