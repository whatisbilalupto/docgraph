"""SQLite persistence layer for DocGraph v4 automations, runs, and feedback."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable, TypeVar
import uuid

from docgraph.automations.models import AutomationConfig, AutomationRunResult, RunStatus

_T = TypeVar("_T")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if not isinstance(raw, str) or not raw.strip():
        return default
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, type(default)) else default
    except json.JSONDecodeError:
        return default


class AutomationStore:
    """WAL-enabled SQLite CRUD store for `automations`, `automation_runs`, and `feedback`."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._mem_conn: sqlite3.Connection | None = None
        if self.db_path == ":memory:":
            conn = sqlite3.connect(":memory:", timeout=30.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            self._ensure_schema(conn)
            self._mem_conn = conn
        else:
            conn = self._connect()
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=30000")
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:
            pass
        self._ensure_schema(conn)
        return conn

    def _close_if_not_mem(self, conn: sqlite3.Connection) -> None:
        if self._mem_conn is None:
            conn.close()

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        """Create the frozen v4 SQLite tables if they do not already exist."""
        max_attempts = 5
        for attempt in range(max_attempts):
            try:
                with conn:
                    conn.executescript(
                        """
                        CREATE TABLE IF NOT EXISTS automations (
                            id TEXT PRIMARY KEY,
                            name TEXT NOT NULL,
                            trigger_type TEXT NOT NULL,
                            schedule TEXT NOT NULL DEFAULT '',
                            source_repo TEXT NOT NULL DEFAULT '',
                            config_json TEXT NOT NULL DEFAULT '{}',
                            enabled INTEGER NOT NULL DEFAULT 1,
                            last_run_at TEXT NOT NULL DEFAULT '',
                            created_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS automation_runs (
                            id TEXT PRIMARY KEY,
                            automation_id TEXT NOT NULL,
                            trigger_type TEXT NOT NULL,
                            status TEXT NOT NULL,
                            summary_changed TEXT NOT NULL DEFAULT '[]',
                            summary_covered TEXT NOT NULL DEFAULT '[]',
                            summary_reason TEXT NOT NULL DEFAULT '',
                            draft_diff TEXT NOT NULL DEFAULT '',
                            change_yaml TEXT NOT NULL DEFAULT '',
                            target_files_json TEXT NOT NULL DEFAULT '[]',
                            approval_required INTEGER NOT NULL DEFAULT 1,
                            approved_by TEXT NOT NULL DEFAULT '',
                            mode TEXT NOT NULL DEFAULT 'rule-based',
                            created_at TEXT NOT NULL,
                            resolved_at TEXT NOT NULL DEFAULT ''
                        );

                        CREATE TABLE IF NOT EXISTS feedback (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            node_key TEXT NOT NULL DEFAULT '',
                            file_path TEXT NOT NULL,
                            version TEXT NOT NULL DEFAULT '',
                            helpful INTEGER NOT NULL,
                            comment TEXT NOT NULL DEFAULT '',
                            source TEXT NOT NULL DEFAULT 'in-docs',
                            ticket_id TEXT NOT NULL DEFAULT '',
                            status TEXT NOT NULL DEFAULT 'open',
                            created_at TEXT NOT NULL
                        );

                        CREATE INDEX IF NOT EXISTS idx_automation_runs_automation_id
                            ON automation_runs(automation_id, created_at DESC);
                        CREATE INDEX IF NOT EXISTS idx_automation_runs_status
                            ON automation_runs(status);
                        CREATE INDEX IF NOT EXISTS idx_feedback_status
                            ON feedback(status, helpful);
                        """
                    )
                return
            except sqlite3.OperationalError as exc:
                if "database is locked" in str(exc).lower() and attempt < max_attempts - 1:
                    time.sleep(0.05 * (2**attempt))
                    continue
                raise

    def _run_write(self, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        max_attempts = 5
        for attempt in range(max_attempts):
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                result = fn(conn)
                conn.commit()
                return result
            except sqlite3.OperationalError as exc:
                if conn.in_transaction:
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                if "database is locked" in str(exc).lower() and attempt < max_attempts - 1:
                    time.sleep(0.05 * (2**attempt))
                    continue
                raise
            except Exception:
                if conn.in_transaction:
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                raise
            finally:
                self._close_if_not_mem(conn)
        raise RuntimeError("Unreachable")

    @staticmethod
    def _row_to_automation(row: sqlite3.Row) -> AutomationConfig:
        data = dict(row)
        return AutomationConfig(
            id=str(data["id"]),
            name=str(data["name"]),
            trigger_type=str(data["trigger_type"]),  # type: ignore[arg-type]
            schedule=str(data.get("schedule") or ""),
            source_repo=str(data.get("source_repo") or ""),
            config=_safe_json_loads(data.get("config_json"), {}),
            enabled=bool(int(data.get("enabled", 1))),
            last_run_at=str(data.get("last_run_at") or ""),
            created_at=str(data.get("created_at") or ""),
        )

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> AutomationRunResult:
        data = dict(row)
        mode_val = str(data.get("mode") or "rule-based")
        if mode_val not in ("llm", "rule-based"):
            mode_val = "rule-based"
        return AutomationRunResult(
            id=str(data["id"]),
            automation_id=str(data["automation_id"]),
            trigger_type=str(data["trigger_type"]),  # type: ignore[arg-type]
            status=str(data["status"]),  # type: ignore[arg-type]
            summary_changed=_safe_json_loads(data.get("summary_changed"), []),
            summary_covered=_safe_json_loads(data.get("summary_covered"), []),
            summary_reason=str(data.get("summary_reason") or ""),
            draft_diff=str(data.get("draft_diff") or ""),
            change_yaml=str(data.get("change_yaml") or ""),
            target_files=_safe_json_loads(data.get("target_files_json"), []),
            approval_required=bool(int(data.get("approval_required", 1))),
            approved_by=str(data.get("approved_by") or ""),
            mode=mode_val,  # type: ignore[arg-type]
            created_at=str(data.get("created_at") or ""),
            resolved_at=str(data.get("resolved_at") or ""),
        )

    def create_automation(self, automation: AutomationConfig | dict[str, Any]) -> AutomationConfig:
        """Insert a new automation record and return the stored AutomationConfig."""
        cfg = (
            automation
            if isinstance(automation, AutomationConfig)
            else AutomationConfig.model_validate(automation)
        )
        auto_id = cfg.id.strip() or f"auto-{uuid.uuid4().hex[:12]}"
        created_at = cfg.created_at.strip() or _utc_now_iso()
        stored = cfg.model_copy(update={"id": auto_id, "created_at": created_at})

        def _op(conn: sqlite3.Connection) -> AutomationConfig:
            conn.execute(
                """
                INSERT INTO automations (
                    id, name, trigger_type, schedule, source_repo,
                    config_json, enabled, last_run_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stored.id,
                    stored.name,
                    stored.trigger_type,
                    stored.schedule,
                    stored.source_repo,
                    json.dumps(stored.config, sort_keys=True),
                    1 if stored.enabled else 0,
                    stored.last_run_at,
                    stored.created_at,
                ),
            )
            return stored

        return self._run_write(_op)

    def list_automations(
        self,
        *,
        enabled_only: bool = False,
        trigger_type: str | None = None,
    ) -> list[AutomationConfig]:
        """List automations with optional enabled/trigger filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if enabled_only:
            clauses.append("enabled = 1")
        if trigger_type is not None:
            clauses.append("trigger_type = ?")
            params.append(trigger_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM automations {where} ORDER BY created_at DESC, id ASC",
                params,
            ).fetchall()
            return [self._row_to_automation(r) for r in rows]
        finally:
            self._close_if_not_mem(conn)

    def get_automation(self, automation_id: str) -> AutomationConfig | None:
        """Fetch a single automation by id, or None if missing."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM automations WHERE id = ?",
                (automation_id,),
            ).fetchone()
            return self._row_to_automation(row) if row is not None else None
        finally:
            self._close_if_not_mem(conn)

    def delete_automation(self, automation_id: str) -> bool:
        """Delete an automation by id. Returns True if a row was deleted."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute("DELETE FROM automations WHERE id = ?", (automation_id,))
            return cur.rowcount > 0

        return self._run_write(_op)

    def update_last_run(self, automation_id: str, timestamp: str | None = None) -> None:
        """Update an automation's last_run_at timestamp."""
        ts = timestamp or _utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE automations SET last_run_at = ? WHERE id = ?",
                (ts, automation_id),
            )

        self._run_write(_op)

    def create_run(self, run: AutomationRunResult | dict[str, Any]) -> AutomationRunResult:
        """Persist a new automation run record in `automation_runs`."""
        rec = (
            run
            if isinstance(run, AutomationRunResult)
            else AutomationRunResult.model_validate(run)
        )
        run_id = rec.id.strip() or f"run-{uuid.uuid4().hex[:12]}"
        created_at = rec.created_at.strip() or _utc_now_iso()
        stored = rec.model_copy(update={"id": run_id, "created_at": created_at})

        def _op(conn: sqlite3.Connection) -> AutomationRunResult:
            conn.execute(
                """
                INSERT INTO automation_runs (
                    id, automation_id, trigger_type, status,
                    summary_changed, summary_covered, summary_reason,
                    draft_diff, change_yaml, target_files_json,
                    approval_required, approved_by, mode, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stored.id,
                    stored.automation_id,
                    stored.trigger_type,
                    stored.status,
                    json.dumps(stored.summary_changed),
                    json.dumps(stored.summary_covered),
                    stored.summary_reason,
                    stored.draft_diff,
                    stored.change_yaml,
                    json.dumps(stored.target_files),
                    1 if stored.approval_required else 0,
                    stored.approved_by,
                    stored.mode,
                    stored.created_at,
                    stored.resolved_at,
                ),
            )
            return stored

        return self._run_write(_op)

    def list_runs(
        self,
        *,
        automation_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[AutomationRunResult]:
        """List automation runs ordered newest first."""
        clauses: list[str] = []
        params: list[Any] = []
        if automation_id is not None:
            clauses.append("automation_id = ?")
            params.append(automation_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        eff_limit = max(1, min(int(limit), 1000))
        params.append(eff_limit)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM automation_runs {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_run(r) for r in rows]
        finally:
            self._close_if_not_mem(conn)

    def get_run(self, run_id: str) -> AutomationRunResult | None:
        """Fetch a single automation run by id, or None if missing."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM automation_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            return self._row_to_run(row) if row is not None else None
        finally:
            self._close_if_not_mem(conn)

    def resolve_run(
        self,
        run_id: str,
        *,
        status: RunStatus,
        approved_by: str = "",
        summary_reason: str | None = None,
        resolved_at: str | None = None,
    ) -> AutomationRunResult:
        """Update status, actor, optional reason, and resolved_at on an existing run."""
        ts = resolved_at or _utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AutomationRunResult:
            existing = conn.execute(
                "SELECT * FROM automation_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if existing is None:
                raise KeyError(f"Automation run not found: '{run_id}'")
            eff_reason = (
                summary_reason
                if summary_reason is not None
                else str(existing["summary_reason"] or "")
            )
            conn.execute(
                """
                UPDATE automation_runs
                SET status = ?, approved_by = ?, summary_reason = ?, resolved_at = ?
                WHERE id = ?
                """,
                (status, approved_by, eff_reason, ts, run_id),
            )
            updated = conn.execute(
                "SELECT * FROM automation_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            assert updated is not None
            return self._row_to_run(updated)

        return self._run_write(_op)

    def list_open_unhelpful_feedback(self) -> list[dict[str, Any]]:
        """Return open `helpful = 0` rows from the shared `feedback` table."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT id, node_key, file_path, version, helpful, comment,
                       source, ticket_id, status, created_at
                FROM feedback
                WHERE helpful = 0 AND status = 'open'
                ORDER BY id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            self._close_if_not_mem(conn)

    def close(self) -> None:
        """Close the underlying connection (only relevant for `:memory:` stores)."""
        if self._mem_conn is not None:
            self._mem_conn.close()
            self._mem_conn = None
