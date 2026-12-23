"""V1 to V2 SQLite schema migration, intent compatibility check, and config audit."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import sqlite3
from typing import Any

V2_TABLES: tuple[str, ...] = (
    "topic_embeddings",
    "bot_runs",
    "build_reports",
    "translation_status",
    "translation_impacts",
    "change_workflows",
    "approvals",
)

V4_TABLES: tuple[str, ...] = (
    "automations",
    "automation_runs",
    "feedback",
    "ask_ai_logs",
    "readiness_scores",
    "page_views",
    "openapi_specs",
)

V2_TRIGGERS: tuple[str, ...] = (
    "prevent_approvals_update",
    "prevent_approvals_delete",
)

V2_CONFIG_FILES: tuple[str, ...] = (
    "config/llm.yaml",
    "config/embeddings.yaml",
    "config/rbac.yaml",
    "config/bot.yaml.example",
    "config/dita_ot.yaml",
    "config/repos.yaml",
)

_V1_TABLE_CANDIDATES: tuple[str, ...] = (
    "topics",
    "maps",
    "keys",
    "edges",
    "indexed_files",
    "index_state",
    "activity_log",
    "nodes",
    "activity",
    "file_hashes",
)


@dataclass
class MigrationResult:
    """Structured result of migrating a V1 DocGraph repository to V2."""

    source_version: str
    target_version: str
    repo_path: str
    db_path: str
    dry_run: bool
    v1_row_counts_before: dict[str, int] = field(default_factory=dict)
    v1_row_counts_after: dict[str, int] = field(default_factory=dict)
    data_preserved: bool = True
    v2_tables_created: list[str] = field(default_factory=list)
    v2_tables_existing: list[str] = field(default_factory=list)
    v2_triggers_created: list[str] = field(default_factory=list)
    v2_triggers_existing: list[str] = field(default_factory=list)
    v4_tables_created: list[str] = field(default_factory=list)
    v4_tables_existing: list[str] = field(default_factory=list)
    change_files_checked: list[dict[str, Any]] = field(default_factory=list)
    config_status: dict[str, dict[str, Any]] = field(default_factory=dict)
    ok: bool = True
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        """Serialize migration result to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)


def _list_sqlite_objects(conn: sqlite3.Connection, obj_type: str) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE 'sqlite_%'",
        (obj_type,),
    ).fetchall()
    return {str(r[0]) for r in rows}


def _count_table_rows(conn: sqlite3.Connection, tables: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in tables:
        escaped = table.replace('"', '""')
        row = conn.execute(f'SELECT COUNT(*) FROM "{escaped}"').fetchone()
        counts[table] = int(row[0]) if row is not None else 0
    return counts


def _check_change_files(repo: Path) -> list[dict[str, Any]]:
    """Validate existing V1 change*.yaml files against parse_change_yaml."""
    from docgraph.intent import IntentValidationError, parse_change_yaml

    candidates = sorted(
        {
            *repo.rglob("change*.yaml"),
            *repo.rglob("change*.yml"),
        },
        key=lambda p: p.as_posix(),
    )
    results: list[dict[str, Any]] = []
    for path in candidates:
        if any(part in {".git", ".docgraph", "node_modules", ".venv"} for part in path.parts):
            continue
        rel = path.relative_to(repo).as_posix()
        try:
            intent = parse_change_yaml(path)
            results.append(
                {
                    "file": rel,
                    "valid": True,
                    "change_id": intent.change_id,
                    "type": intent.change_type,
                    "product": intent.product,
                    "version": intent.version,
                    "error": "",
                }
            )
        except (IntentValidationError, OSError, ValueError) as exc:
            results.append(
                {
                    "file": rel,
                    "valid": False,
                    "change_id": "",
                    "type": "",
                    "product": "",
                    "version": "",
                    "error": str(exc),
                }
            )
    return results


def _check_v2_configs(repo: Path) -> dict[str, dict[str, Any]]:
    """Report presence and location of V2 configuration files."""
    status: dict[str, dict[str, Any]] = {}
    for rel in V2_CONFIG_FILES:
        repo_candidate = repo / rel
        cwd_candidate = Path(rel)
        if repo_candidate.is_file():
            status[rel] = {
                "exists": True,
                "location": "repo",
                "path": str(repo_candidate),
            }
        elif cwd_candidate.is_file():
            status[rel] = {
                "exists": True,
                "location": "workspace",
                "path": str(cwd_candidate),
            }
        else:
            status[rel] = {
                "exists": False,
                "location": "missing",
                "path": None,
            }
    return status


def _ensure_legacy_translation_tables(conn: sqlite3.Connection) -> None:
    """Create legacy translation tables inline for V1->V2 backwards compatibility."""
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS translation_status (
                element_id TEXT NOT NULL,
                topic_id TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'valid',
                last_change_id TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT '',
                source_text TEXT NOT NULL DEFAULT '',
                target_text TEXT NOT NULL DEFAULT '',
                xliff_file TEXT NOT NULL DEFAULT '',
                xliff_version TEXT NOT NULL DEFAULT '1.2',
                PRIMARY KEY (element_id, language)
            );

            CREATE TABLE IF NOT EXISTS translation_impacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                change_id TEXT NOT NULL,
                element_id TEXT NOT NULL,
                topic_id TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                languages_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'invalid',
                report_markdown TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                UNIQUE(change_id, element_id)
            );

            CREATE INDEX IF NOT EXISTS idx_translation_status_topic
                ON translation_status(topic_id);
            CREATE INDEX IF NOT EXISTS idx_translation_status_lang
                ON translation_status(language);
            CREATE INDEX IF NOT EXISTS idx_translation_status_state
                ON translation_status(status);
            CREATE INDEX IF NOT EXISTS idx_translation_impacts_change
                ON translation_impacts(change_id);
            """
        )


def migrate_v1_to_v2(
    repo_path: Path | str,
    db_path: Path | str | None = None,
    source_version: str = "v1",
    dry_run: bool = False,
) -> MigrationResult:
    """Upgrade a V1 DocGraph SQLite database to V2 idempotently without losing V1 data."""
    norm_source = str(source_version or "").strip().lower()
    if norm_source != "v1":
        raise ValueError(
            f"Unsupported migration source version '{source_version}'. Only 'v1' is supported."
        )

    repo = Path(repo_path)
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    resolved_db = Path(db_path) if db_path is not None else (repo / ".docgraph" / "docgraph.db")
    if not resolved_db.exists() or not resolved_db.is_file():
        raise FileNotFoundError(
            f"Graph database not found at '{resolved_db}'. Run 'docgraph index' first."
        )

    conn = sqlite3.connect(str(resolved_db))
    conn.row_factory = sqlite3.Row
    try:
        tables_before = _list_sqlite_objects(conn, "table")
        triggers_before = _list_sqlite_objects(conn, "trigger")

        v2_set = set(V2_TABLES)
        v1_tables_present = sorted(
            t for t in tables_before if t in _V1_TABLE_CANDIDATES or t not in v2_set
        )
        counts_before = _count_table_rows(conn, v1_tables_present)

        v2_tables_existing = [t for t in V2_TABLES if t in tables_before]
        v2_tables_missing = [t for t in V2_TABLES if t not in tables_before]
        v2_triggers_existing = [tr for tr in V2_TRIGGERS if tr in triggers_before]
        v2_triggers_missing = [tr for tr in V2_TRIGGERS if tr not in triggers_before]

        if not dry_run:
            from docgraph.auth.rbac import ensure_rbac_tables
            from docgraph.bot.webhook import BotRunStore
            from docgraph.publish.dita_ot import BuildReportStore
            from docgraph.semantic.embeddings import _ensure_embeddings_table

            _ensure_embeddings_table(conn)
            BotRunStore._ensure_schema(conn)
            BuildReportStore._ensure_schema(conn)
            _ensure_legacy_translation_tables(conn)
            ensure_rbac_tables(conn)

            tables_after = _list_sqlite_objects(conn, "table")
            triggers_after = _list_sqlite_objects(conn, "trigger")
            counts_after = _count_table_rows(conn, v1_tables_present)

            created_tables = [t for t in v2_tables_missing if t in tables_after]
            created_triggers = [tr for tr in v2_triggers_missing if tr in triggers_after]
        else:
            counts_after = dict(counts_before)
            created_tables = list(v2_tables_missing)
            created_triggers = list(v2_triggers_missing)
    finally:
        conn.close()

    data_preserved = counts_before == counts_after
    change_checks = _check_change_files(repo)
    config_status = _check_v2_configs(repo)

    invalid_changes = [c for c in change_checks if not c["valid"]]
    ok = data_preserved and not invalid_changes

    if dry_run:
        msg = (
            f"DRY-RUN v1 -> v2 migration: would create {len(created_tables)} table(s) "
            f"and {len(created_triggers)} trigger(s); V1 rows intact ({sum(counts_before.values())} total)."
        )
    else:
        msg = (
            f"Migrated v1 -> v2: created {len(created_tables)} table(s) "
            f"and {len(created_triggers)} trigger(s); V1 rows preserved ({sum(counts_after.values())} total)."
        )

    return MigrationResult(
        source_version="v1",
        target_version="v2",
        repo_path=str(repo),
        db_path=str(resolved_db),
        dry_run=dry_run,
        v1_row_counts_before=counts_before,
        v1_row_counts_after=counts_after,
        data_preserved=data_preserved,
        v2_tables_created=created_tables,
        v2_tables_existing=v2_tables_existing,
        v2_triggers_created=created_triggers,
        v2_triggers_existing=v2_triggers_existing,
        change_files_checked=change_checks,
        config_status=config_status,
        ok=ok,
        message=msg,
    )


def migrate_to_v4(
    repo_path: Path | str,
    db_path: Path | str | None = None,
    dry_run: bool = False,
) -> MigrationResult:
    """Idempotently add the frozen v4 tables without dropping existing data or tables."""
    from docgraph.graph.store import _V4_SCHEMA_SQL

    repo = Path(repo_path)
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    resolved_db = Path(db_path) if db_path is not None else (repo / ".docgraph" / "docgraph.db")
    if not resolved_db.exists() or not resolved_db.is_file():
        raise FileNotFoundError(
            f"Graph database not found at '{resolved_db}'. Run 'docgraph index' first."
        )

    conn = sqlite3.connect(str(resolved_db))
    conn.row_factory = sqlite3.Row
    try:
        tables_before = _list_sqlite_objects(conn, "table")
        v4_set = set(V4_TABLES)
        existing_non_v4 = sorted(t for t in tables_before if t not in v4_set)
        counts_before = _count_table_rows(conn, existing_non_v4)

        v4_existing = [t for t in V4_TABLES if t in tables_before]
        v4_missing = [t for t in V4_TABLES if t not in tables_before]

        if not dry_run:
            with conn:
                conn.executescript(_V4_SCHEMA_SQL)
            tables_after = _list_sqlite_objects(conn, "table")
            counts_after = _count_table_rows(conn, existing_non_v4)
            v4_created = [t for t in v4_missing if t in tables_after]
        else:
            counts_after = dict(counts_before)
            v4_created = list(v4_missing)
    finally:
        conn.close()

    data_preserved = counts_before == counts_after
    if dry_run:
        msg = (
            f"DRY-RUN v4 migration: would create {len(v4_created)} table(s); "
            f"{len(v4_existing)} already present; existing rows intact ({sum(counts_before.values())} total)."
        )
    else:
        msg = (
            f"Migrated to v4: created {len(v4_created)} table(s); "
            f"{len(v4_existing)} already present; existing rows preserved ({sum(counts_after.values())} total)."
        )

    return MigrationResult(
        source_version="v3",
        target_version="v4",
        repo_path=str(repo),
        db_path=str(resolved_db),
        dry_run=dry_run,
        v1_row_counts_before=counts_before,
        v1_row_counts_after=counts_after,
        data_preserved=data_preserved,
        v4_tables_created=v4_created,
        v4_tables_existing=v4_existing,
        ok=data_preserved,
        message=msg,
    )
