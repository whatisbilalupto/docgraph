"""SQLite-backed knowledge graph storage and traversal for DITA topics, maps, keys, and edges."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
import posixpath
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable, TypeVar

from docgraph.graph.models import EdgeType, make_node_key, normalize_path
from docgraph.parser.models import ParsedMap, ParsedTopic

_T = TypeVar("_T")

_VALID_DIRECTIONS = frozenset({"both", "out", "outgoing", "in", "incoming"})


def _resolve_target_path(source_file: str, target_href: str) -> str:
    """Resolve a relative href target against the source file's directory."""
    if not target_href:
        return source_file
    if "://" in target_href:
        return target_href
    norm_target = normalize_path(target_href)
    base_dir = posixpath.dirname(normalize_path(source_file))
    if base_dir and base_dir != ".":
        return posixpath.normpath(posixpath.join(base_dir, norm_target))
    return norm_target


def _validate_edge_type(edge_type: EdgeType | str) -> str:
    """Validate and return the string value of an EdgeType."""
    if isinstance(edge_type, EdgeType):
        return edge_type.value
    try:
        return EdgeType(str(edge_type)).value
    except ValueError as exc:
        valid = ", ".join(e.value for e in EdgeType)
        raise ValueError(f"Invalid edge_type '{edge_type}'. Must be one of: {valid}") from exc


_V4_SCHEMA_SQL = """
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

                CREATE TABLE IF NOT EXISTS ask_ai_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT NOT NULL,
                    product TEXT NOT NULL DEFAULT '',
                    version TEXT NOT NULL DEFAULT '',
                    answer TEXT NOT NULL DEFAULT '',
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 0.0,
                    is_content_gap INTEGER NOT NULL DEFAULT 0,
                    mode TEXT NOT NULL DEFAULT 'extractive',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS readiness_scores (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    overall_score INTEGER NOT NULL,
                    retrievability_score INTEGER NOT NULL,
                    structure_score INTEGER NOT NULL,
                    llms_coverage_score INTEGER NOT NULL,
                    link_health_score INTEGER NOT NULL,
                    freshness_score INTEGER NOT NULL,
                    topics_total INTEGER NOT NULL,
                    topics_in_llms INTEGER NOT NULL,
                    broken_links INTEGER NOT NULL,
                    stale_topics INTEGER NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    computed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS page_views (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL,
                    product TEXT NOT NULL DEFAULT '',
                    version TEXT NOT NULL DEFAULT '',
                    viewed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS openapi_specs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '1.0.0',
                    spec_format TEXT NOT NULL DEFAULT 'json',
                    raw_spec TEXT NOT NULL,
                    generated_files_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
"""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default


class TraversalResult(dict):
    """Dictionary traversal result whose iteration yields visited_keys."""

    def __iter__(self):  # type: ignore[override]
        return iter(self["visited_keys"])


class GraphStore:
    """Persistent or in-memory SQLite store for the DITA knowledge graph."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA busy_timeout=30000")
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:
            pass
        self._init_schema()

    def _run_write_tx(self, fn: Callable[[], _T]) -> _T:
        """Execute a SQLite write inside BEGIN IMMEDIATE with 5x backoff retry on lock."""
        max_attempts = 5
        for attempt in range(max_attempts):
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                result = fn()
                self._conn.commit()
                return result
            except sqlite3.OperationalError as exc:
                if self._conn.in_transaction:
                    try:
                        self._conn.rollback()
                    except sqlite3.Error:
                        pass
                if "database is locked" in str(exc).lower() and attempt < max_attempts - 1:
                    time.sleep(0.05 * (2**attempt))
                    continue
                raise
            except Exception:
                if self._conn.in_transaction:
                    try:
                        self._conn.rollback()
                    except sqlite3.Error:
                        pass
                raise
        raise RuntimeError("Unreachable")

    def _init_schema(self) -> None:
        """Create SQLite tables and indexes if they do not already exist."""
        max_attempts = 5
        for attempt in range(max_attempts):
            try:
                with self._conn:
                    self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS topics (
                    node_key TEXT PRIMARY KEY,
                    id TEXT,
                    title TEXT,
                    file_path TEXT NOT NULL,
                    product TEXT NOT NULL DEFAULT '',
                    version TEXT NOT NULL DEFAULT '',
                    audience TEXT DEFAULT '',
                    status TEXT DEFAULT '',
                    topic_type TEXT DEFAULT 'topic',
                    file_hash TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}',
                    UNIQUE(file_path, product, version)
                );

                CREATE TABLE IF NOT EXISTS maps (
                    node_key TEXT PRIMARY KEY,
                    id TEXT,
                    title TEXT,
                    file_path TEXT NOT NULL,
                    product TEXT NOT NULL DEFAULT '',
                    version TEXT NOT NULL DEFAULT '',
                    file_hash TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}',
                    UNIQUE(file_path, product, version)
                );

                CREATE TABLE IF NOT EXISTS keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    map_node_key TEXT NOT NULL,
                    key_name TEXT NOT NULL,
                    href TEXT DEFAULT '',
                    value TEXT DEFAULT '',
                    product TEXT NOT NULL DEFAULT '',
                    version TEXT NOT NULL DEFAULT '',
                    line INTEGER DEFAULT 0,
                    UNIQUE(map_node_key, key_name)
                );

                CREATE TABLE IF NOT EXISTS edges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    target TEXT NOT NULL,
                    edge_type TEXT NOT NULL,
                    target_element_id TEXT DEFAULT '',
                    source_file TEXT DEFAULT '',
                    line INTEGER DEFAULT 0,
                    metadata_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS indexed_files (
                    file_path TEXT PRIMARY KEY,
                    file_hash TEXT NOT NULL,
                    doc_kind TEXT NOT NULL DEFAULT '',
                    last_indexed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS index_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS topic_embeddings (
                    topic_id TEXT PRIMARY KEY,
                    embedding BLOB,
                    model TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS autofix_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id INTEGER NOT NULL DEFAULT 1,
                    file_path TEXT NOT NULL,
                    fix_type TEXT NOT NULL,
                    original_value TEXT NOT NULL DEFAULT '',
                    fixed_value TEXT NOT NULL DEFAULT '',
                    confidence REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'applied',
                    actor TEXT NOT NULL DEFAULT 'autofix',
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
"""
                        + _V4_SCHEMA_SQL
                        + """
                CREATE INDEX IF NOT EXISTS idx_topics_file_path ON topics(file_path);
                CREATE INDEX IF NOT EXISTS idx_topics_prod_ver ON topics(product, version);
                CREATE INDEX IF NOT EXISTS idx_maps_file_path ON maps(file_path);
                CREATE INDEX IF NOT EXISTS idx_maps_prod_ver ON maps(product, version);
                CREATE INDEX IF NOT EXISTS idx_keys_name ON keys(key_name);
                CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source);
                CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target);
                CREATE INDEX IF NOT EXISTS idx_edges_type ON edges(edge_type);
                CREATE INDEX IF NOT EXISTS idx_edges_source_file ON edges(source_file);
                """
                    )
                return
            except sqlite3.OperationalError as exc:
                if "database is locked" in str(exc).lower() and attempt < max_attempts - 1:
                    time.sleep(0.05 * (2**attempt))
                    continue
                raise

    @staticmethod
    def _row_to_dict(row: sqlite3.Row, *, parse_metadata: bool = True) -> dict[str, Any]:
        """Convert a sqlite3.Row into a plain dictionary, optionally decoding metadata_json."""
        data = dict(row)
        if parse_metadata and "metadata_json" in data:
            try:
                data["metadata"] = json.loads(data["metadata_json"] or "{}")
            except json.JSONDecodeError:
                data["metadata"] = {}
        return data

    def upsert_topic(
        self,
        topic: ParsedTopic | None = None,
        *,
        id: str = "",
        title: str = "",
        file_path: str | Path = "",
        product: str | None = None,
        version: str | None = None,
        audience: str = "",
        status: str = "",
        topic_type: str = "topic",
        file_hash: str = "",
        metadata: dict[str, Any] | None = None,
        product_override: str | None = None,
        version_override: str | None = None,
        store_edges: bool = True,
    ) -> str:
        """Insert or update a topic node and return its canonical node_key."""
        if topic is not None:
            eff_id = topic.id
            eff_title = topic.title
            eff_file_path = normalize_path(topic.file_path)
            eff_product = (
                product_override
                if product_override is not None
                else (product if product is not None else topic.product)
            ).strip()
            eff_version = (
                version_override
                if version_override is not None
                else (version if version is not None else topic.version)
            ).strip()
            eff_audience = topic.audience
            eff_status = topic.status
            eff_type = topic.topic_type
            eff_hash = topic.file_hash
            meta_dict: dict[str, Any] = {
                "othermeta": topic.othermeta,
                "element_ids": topic.element_ids,
            }
            if metadata:
                meta_dict.update(metadata)
        else:
            eff_id = id
            eff_title = title
            eff_file_path = normalize_path(file_path)
            eff_product = (
                product_override if product_override is not None else (product or "")
            ).strip()
            eff_version = (
                version_override if version_override is not None else (version or "")
            ).strip()
            eff_audience = audience
            eff_status = status
            eff_type = topic_type
            eff_hash = file_hash
            meta_dict = dict(metadata) if metadata else {}

        if not eff_file_path:
            raise ValueError("file_path is required to upsert a topic")

        node_key = make_node_key(eff_file_path, eff_product, eff_version)
        metadata_json = json.dumps(meta_dict, sort_keys=True)

        self._run_write_tx(
            lambda: self._conn.execute(
                """
                INSERT INTO topics (
                    node_key, id, title, file_path, product, version,
                    audience, status, topic_type, file_hash, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_key) DO UPDATE SET
                    id = excluded.id,
                    title = excluded.title,
                    file_path = excluded.file_path,
                    product = excluded.product,
                    version = excluded.version,
                    audience = excluded.audience,
                    status = excluded.status,
                    topic_type = excluded.topic_type,
                    file_hash = excluded.file_hash,
                    metadata_json = excluded.metadata_json
                """,
                (
                    node_key,
                    eff_id,
                    eff_title,
                    eff_file_path,
                    eff_product,
                    eff_version,
                    eff_audience,
                    eff_status,
                    eff_type,
                    eff_hash,
                    metadata_json,
                ),
            )
        )

        if topic is not None and store_edges:
            self._sync_topic_edges(topic, node_key, eff_file_path, eff_product, eff_version)

        return node_key

    def _sync_topic_edges(
        self,
        topic: ParsedTopic,
        node_key: str,
        source_file: str,
        product: str,
        version: str,
    ) -> None:
        """Replace extracted XREFS/CONREFS/KEYREFS edges for an upserted ParsedTopic."""
        self._run_write_tx(
            lambda: self._conn.execute(
                "DELETE FROM edges WHERE source = ? AND edge_type IN (?, ?, ?)",
                (
                    node_key,
                    EdgeType.XREFS.value,
                    EdgeType.CONREFS.value,
                    EdgeType.KEYREFS.value,
                ),
            )
        )

        for xref in topic.xrefs:
            if xref.href:
                if xref.scope == "external" or "://" in xref.target_file:
                    target = xref.href
                else:
                    resolved = _resolve_target_path(source_file, xref.target_file)
                    target = make_node_key(resolved, product, version)
                self.add_edge(
                    source=node_key,
                    target=target,
                    edge_type=EdgeType.XREFS,
                    target_element_id=xref.target_id or "",
                    source_file=source_file,
                    line=xref.line,
                    metadata={"format": xref.format, "scope": xref.scope, "text": xref.text},
                )

        for conref in topic.conrefs:
            resolved = _resolve_target_path(source_file, conref.target_file)
            target = make_node_key(resolved, product, version)
            self.add_edge(
                source=node_key,
                target=target,
                edge_type=EdgeType.CONREFS,
                target_element_id=conref.conref_target_id or "",
                source_file=source_file,
                line=conref.line,
                metadata={
                    "element_tag": conref.element_tag,
                    "target_topic_id": conref.target_topic_id,
                },
            )

        for keyref in topic.keyrefs:
            self.add_edge(
                source=node_key,
                target=keyref.keyref,
                edge_type=EdgeType.KEYREFS,
                source_file=source_file,
                line=keyref.line,
                metadata={"element_tag": keyref.element_tag, "text": keyref.text},
            )

    def upsert_map(
        self,
        dita_map: ParsedMap | None = None,
        *,
        id: str = "",
        title: str = "",
        file_path: str | Path = "",
        product: str | None = None,
        version: str | None = None,
        file_hash: str = "",
        metadata: dict[str, Any] | None = None,
        product_override: str | None = None,
        version_override: str | None = None,
        store_edges: bool = True,
    ) -> str:
        """Insert or update a map node, store its keydefs, and optionally record INCLUDES edges."""
        if dita_map is not None:
            eff_id = dita_map.id
            eff_title = dita_map.title
            eff_file_path = normalize_path(dita_map.file_path)
            eff_product = (
                product_override
                if product_override is not None
                else (product if product is not None else dita_map.product)
            ).strip()
            eff_version = (
                version_override
                if version_override is not None
                else (version if version is not None else dita_map.version)
            ).strip()
            eff_hash = dita_map.file_hash
            meta_dict: dict[str, Any] = {
                "map_type": dita_map.map_type,
                "audience": dita_map.audience,
                "status": dita_map.status,
            }
            if metadata:
                meta_dict.update(metadata)
        else:
            eff_id = id
            eff_title = title
            eff_file_path = normalize_path(file_path)
            eff_product = (
                product_override if product_override is not None else (product or "")
            ).strip()
            eff_version = (
                version_override if version_override is not None else (version or "")
            ).strip()
            eff_hash = file_hash
            meta_dict = dict(metadata) if metadata else {}

        if not eff_file_path:
            raise ValueError("file_path is required to upsert a map")

        node_key = make_node_key(eff_file_path, eff_product, eff_version)
        metadata_json = json.dumps(meta_dict, sort_keys=True)

        self._run_write_tx(
            lambda: self._conn.execute(
                """
                INSERT INTO maps (
                    node_key, id, title, file_path, product, version, file_hash, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_key) DO UPDATE SET
                    id = excluded.id,
                    title = excluded.title,
                    file_path = excluded.file_path,
                    product = excluded.product,
                    version = excluded.version,
                    file_hash = excluded.file_hash,
                    metadata_json = excluded.metadata_json
                """,
                (
                    node_key,
                    eff_id,
                    eff_title,
                    eff_file_path,
                    eff_product,
                    eff_version,
                    eff_hash,
                    metadata_json,
                ),
            )
        )

        if dita_map is not None:
            self._run_write_tx(
                lambda: self._conn.execute("DELETE FROM keys WHERE map_node_key = ?", (node_key,))
            )
            for kd in dita_map.keydefs:
                if kd.keys:
                    self.upsert_key(
                        map_node_key=node_key,
                        key_name=kd.keys,
                        href=kd.href,
                        value=kd.value,
                        product=eff_product,
                        version=eff_version,
                        line=kd.line,
                    )

            if store_edges:
                self._run_write_tx(
                    lambda: self._conn.execute(
                        "DELETE FROM edges WHERE source = ? AND edge_type IN (?, ?)",
                        (node_key, EdgeType.INCLUDES.value, EdgeType.KEYREFS.value),
                    )
                )
                for ref in dita_map.topicrefs:
                    if ref.href:
                        if ref.scope == "external" or "://" in ref.href:
                            target = ref.href
                            target_el_id = ""
                        else:
                            href_parts = ref.href.split("#", 1)
                            href_file = href_parts[0]
                            target_el_id = href_parts[1] if len(href_parts) > 1 else ""
                            resolved = _resolve_target_path(eff_file_path, href_file)
                            target = self._resolve_map_target_node_key(
                                resolved, eff_product, eff_version
                            )
                        self.add_edge(
                            source=node_key,
                            target=target,
                            edge_type=EdgeType.INCLUDES,
                            target_element_id=target_el_id,
                            source_file=eff_file_path,
                            line=ref.line,
                            metadata={
                                "navtitle": ref.navtitle,
                                "format": ref.format,
                                "scope": ref.scope,
                            },
                        )
                    elif ref.keyref:
                        self.add_edge(
                            source=node_key,
                            target=ref.keyref,
                            edge_type=EdgeType.KEYREFS,
                            source_file=eff_file_path,
                            line=ref.line,
                        )

        return node_key

    def upsert_key(
        self,
        map_node_key: str,
        key_name: str,
        href: str = "",
        value: str = "",
        product: str = "",
        version: str = "",
        line: int = 0,
    ) -> None:
        """Insert or update a DITA key definition associated with a map node."""
        norm_href = href.strip().replace("\\", "/") if href else ""
        self._run_write_tx(
            lambda: self._conn.execute(
                """
                INSERT INTO keys (
                    map_node_key, key_name, href, value, product, version, line
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(map_node_key, key_name) DO UPDATE SET
                    href = excluded.href,
                    value = excluded.value,
                    product = excluded.product,
                    version = excluded.version,
                    line = excluded.line
                """,
                (
                    map_node_key,
                    key_name.strip(),
                    norm_href,
                    value,
                    product.strip(),
                    version.strip(),
                    line,
                ),
            )
        )

    def add_edge(
        self,
        source: str,
        target: str,
        edge_type: EdgeType | str,
        target_element_id: str = "",
        source_file: str = "",
        line: int = 0,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Add a validated graph edge, deduplicating identical (source, target, edge_type, target_element_id, line)."""
        et_val = _validate_edge_type(edge_type)
        norm_source_file = normalize_path(source_file) if source_file else ""
        meta_json = json.dumps(metadata or {}, sort_keys=True)

        existing = self._conn.execute(
            """
            SELECT id FROM edges
            WHERE source = ? AND target = ? AND edge_type = ?
              AND target_element_id = ? AND line = ?
            """,
            (source, target, et_val, target_element_id, line),
        ).fetchone()

        if existing is not None:
            self._run_write_tx(
                lambda: self._conn.execute(
                    "UPDATE edges SET source_file = ?, metadata_json = ? WHERE id = ?",
                    (norm_source_file, meta_json, existing["id"]),
                )
            )
            return int(existing["id"])

        def _insert_edge() -> int:
            cursor = self._conn.execute(
                """
                INSERT INTO edges (
                    source, target, edge_type, target_element_id, source_file, line, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (source, target, et_val, target_element_id, norm_source_file, line, meta_json),
            )
            return int(cursor.lastrowid)

        return self._run_write_tx(_insert_edge)

    def delete_edges_from(self, source: str) -> int:
        """Delete all outgoing edges from the given source node_key and return deleted count."""
        return self._run_write_tx(
            lambda: int(self._conn.execute("DELETE FROM edges WHERE source = ?", (source,)).rowcount)
        )

    def get_topic(self, node_key: str) -> dict[str, Any] | None:
        """Fetch a single topic record by canonical node_key."""
        row = self._conn.execute(
            "SELECT * FROM topics WHERE node_key = ?", (node_key,)
        ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def get_topics(
        self,
        file_path: str | Path | None = None,
        product: str | None = None,
        version: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query topics filtered by optional file_path, product, version, and status."""
        clauses: list[str] = []
        params: list[Any] = []
        if file_path is not None:
            clauses.append("file_path = ?")
            params.append(normalize_path(file_path))
        if product is not None:
            clauses.append("product = ?")
            params.append(product.strip())
        if version is not None:
            clauses.append("version = ?")
            params.append(version.strip())
        if status is not None:
            clauses.append("status = ?")
            params.append(status.strip())

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM topics {where} ORDER BY node_key", params
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_map(self, node_key: str) -> dict[str, Any] | None:
        """Fetch a single map record by canonical node_key."""
        row = self._conn.execute(
            "SELECT * FROM maps WHERE node_key = ?", (node_key,)
        ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def get_maps(
        self,
        product: str | None = None,
        version: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query maps filtered by optional product and version."""
        clauses: list[str] = []
        params: list[Any] = []
        if product is not None:
            clauses.append("product = ?")
            params.append(product.strip())
        if version is not None:
            clauses.append("version = ?")
            params.append(version.strip())

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM maps {where} ORDER BY node_key", params
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_keys(
        self,
        key_name: str | None = None,
        product: str | None = None,
        version: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query key definitions filtered by optional key_name, product, and version."""
        clauses: list[str] = []
        params: list[Any] = []
        if key_name is not None:
            clauses.append("key_name = ?")
            params.append(key_name.strip())
        if product is not None:
            clauses.append("product = ?")
            params.append(product.strip())
        if version is not None:
            clauses.append("version = ?")
            params.append(version.strip())

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM keys {where} ORDER BY map_node_key, key_name", params
        ).fetchall()
        return [self._row_to_dict(r, parse_metadata=False) for r in rows]

    def get_edges(
        self,
        source: str | None = None,
        target: str | None = None,
        edge_type: EdgeType | str | None = None,
    ) -> list[dict[str, Any]]:
        """Query edges filtered by optional source, target, and validated edge_type."""
        clauses: list[str] = []
        params: list[Any] = []
        if source is not None:
            clauses.append("source = ?")
            params.append(source)
        if target is not None:
            clauses.append("target = ?")
            params.append(target)
        if edge_type is not None:
            clauses.append("edge_type = ?")
            params.append(_validate_edge_type(edge_type))

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM edges {where} ORDER BY id", params
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def traverse(
        self,
        start_key: str,
        max_hops: int = 2,
        direction: str = "both",
        edge_types: list[EdgeType | str] | None = None,
    ) -> TraversalResult:
        """Breadth-first traversal up to max_hops with cycle protection via visited set."""
        if max_hops < 0:
            raise ValueError("max_hops must be >= 0")
        if direction not in _VALID_DIRECTIONS:
            raise ValueError(
                f"Invalid direction '{direction}'. Must be one of: {sorted(_VALID_DIRECTIONS)}"
            )

        allowed_types: set[str] | None = None
        if edge_types is not None:
            allowed_types = {_validate_edge_type(et) for et in edge_types}

        visited: set[str] = {start_key}
        visited_order: list[str] = [start_key]
        queue: deque[tuple[str, int]] = deque([(start_key, 0)])
        collected_edges: list[dict[str, Any]] = []
        seen_edge_ids: set[int] = set()

        want_out = direction in ("both", "out", "outgoing")
        want_in = direction in ("both", "in", "incoming")

        while queue:
            current_key, depth = queue.popleft()
            if depth >= max_hops:
                continue

            candidate_neighbors: list[tuple[dict[str, Any], str]] = []
            if want_out:
                for edge in self.get_edges(source=current_key):
                    if allowed_types is None or edge["edge_type"] in allowed_types:
                        candidate_neighbors.append((edge, edge["target"]))
            if want_in:
                for edge in self.get_edges(target=current_key):
                    if allowed_types is None or edge["edge_type"] in allowed_types:
                        candidate_neighbors.append((edge, edge["source"]))

            for edge, neighbor_key in candidate_neighbors:
                edge_id = int(edge["id"])
                if edge_id not in seen_edge_ids:
                    seen_edge_ids.add(edge_id)
                    collected_edges.append(edge)
                if neighbor_key not in visited:
                    visited.add(neighbor_key)
                    visited_order.append(neighbor_key)
                    queue.append((neighbor_key, depth + 1))

        nodes: list[dict[str, Any]] = []
        for key in visited_order:
            topic = self.get_topic(key)
            if topic is not None:
                topic["node_type"] = "topic"
                nodes.append(topic)
                continue
            dita_map = self.get_map(key)
            if dita_map is not None:
                dita_map["node_type"] = "map"
                nodes.append(dita_map)

        return TraversalResult(
            start_key=start_key,
            nodes=nodes,
            edges=collected_edges,
            visited_keys=visited_order,
        )

    def _resolve_map_target_node_key(
        self, resolved_file: str, product: str, version: str
    ) -> str:
        """Resolve an INCLUDES edge target node_key, matching known topic/map when map has empty product/version."""
        if not product and not version:
            topic_rows = self._conn.execute(
                "SELECT node_key FROM topics WHERE file_path = ? ORDER BY node_key",
                (resolved_file,),
            ).fetchall()
            if len(topic_rows) == 1:
                return str(topic_rows[0]["node_key"])
            if not topic_rows:
                map_rows = self._conn.execute(
                    "SELECT node_key FROM maps WHERE file_path = ? ORDER BY node_key",
                    (resolved_file,),
                ).fetchall()
                if len(map_rows) == 1:
                    return str(map_rows[0]["node_key"])
        return make_node_key(resolved_file, product, version)

    @staticmethod
    def _extract_file_path_from_key(node_or_target: str) -> str:
        """Extract normalized file_path from a canonical node_key or target string."""
        raw = (node_or_target or "").strip()
        if not raw or "://" in raw:
            return ""
        if "|" in raw:
            raw = raw.split("|", 1)[0]
        elif "::" in raw:
            raw = raw.split("::", 1)[0]
        if "#" in raw:
            raw = raw.split("#", 1)[0]
        return normalize_path(raw) if raw.strip() else ""

    def set_file_hash(
        self, file_path: str | Path, file_hash: str, doc_kind: str = ""
    ) -> None:
        """Record or update the indexed content hash and timestamp for a file."""
        norm_path = normalize_path(file_path)
        if not norm_path:
            raise ValueError("file_path is required")
        now_iso = datetime.now(timezone.utc).isoformat()
        self._run_write_tx(
            lambda: self._conn.execute(
                """
                INSERT INTO indexed_files (file_path, file_hash, doc_kind, last_indexed_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    file_hash = excluded.file_hash,
                    doc_kind = excluded.doc_kind,
                    last_indexed_at = excluded.last_indexed_at
                """,
                (norm_path, file_hash, doc_kind.strip(), now_iso),
            )
        )

    def get_file_hash(self, file_path: str | Path) -> str | None:
        """Return the last recorded file_hash for file_path, or None if not indexed."""
        norm_path = normalize_path(file_path)
        row = self._conn.execute(
            "SELECT file_hash FROM indexed_files WHERE file_path = ?",
            (norm_path,),
        ).fetchone()
        return str(row["file_hash"]) if row is not None else None

    def get_all_file_hashes(self) -> dict[str, str]:
        """Return a mapping of normalized file_path -> file_hash for all indexed files."""
        rows = self._conn.execute(
            "SELECT file_path, file_hash FROM indexed_files ORDER BY file_path"
        ).fetchall()
        return {str(row["file_path"]): str(row["file_hash"]) for row in rows}

    def set_state(self, key: str, value: str) -> None:
        """Persist a key-value entry in the index_state metadata table."""
        self._run_write_tx(
            lambda: self._conn.execute(
                """
                INSERT INTO index_state (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
        )

    def get_state(self, key: str) -> str | None:
        """Retrieve a value from index_state by key, or None if unset."""
        row = self._conn.execute(
            "SELECT value FROM index_state WHERE key = ?",
            (key,),
        ).fetchone()
        return str(row["value"]) if row is not None else None

    def remove_file(self, file_path: str | Path) -> None:
        """Remove topics, maps, outgoing edges, map keys, and indexed_files entry for file_path."""
        norm_path = normalize_path(file_path)
        if not norm_path:
            return

        topic_keys = [
            str(r["node_key"])
            for r in self._conn.execute(
                "SELECT node_key FROM topics WHERE file_path = ?", (norm_path,)
            ).fetchall()
        ]
        map_keys = [
            str(r["node_key"])
            for r in self._conn.execute(
                "SELECT node_key FROM maps WHERE file_path = ?", (norm_path,)
            ).fetchall()
        ]
        all_keys = topic_keys + map_keys

        def _delete_all() -> None:
            if all_keys:
                placeholders = ", ".join("?" for _ in all_keys)
                self._conn.execute(
                    f"DELETE FROM edges WHERE source IN ({placeholders})",
                    all_keys,
                )
            self._conn.execute(
                "DELETE FROM edges WHERE source_file = ?",
                (norm_path,),
            )
            if map_keys:
                placeholders = ", ".join("?" for _ in map_keys)
                self._conn.execute(
                    f"DELETE FROM keys WHERE map_node_key IN ({placeholders})",
                    map_keys,
                )
            self._conn.execute("DELETE FROM topics WHERE file_path = ?", (norm_path,))
            self._conn.execute("DELETE FROM maps WHERE file_path = ?", (norm_path,))
            self._conn.execute(
                "DELETE FROM indexed_files WHERE file_path = ?", (norm_path,)
            )

        self._run_write_tx(_delete_all)

    def get_1hop_neighbor_files(self, file_paths: list[str]) -> set[str]:
        """Return 1-hop neighbor file_paths connected via edges or KEYREFS/keys, excluding inputs."""
        input_files = {normalize_path(fp) for fp in file_paths if normalize_path(fp)}
        if not input_files:
            return set()

        placeholders = ", ".join("?" for _ in input_files)
        params = tuple(sorted(input_files))

        topic_rows = self._conn.execute(
            f"SELECT node_key FROM topics WHERE file_path IN ({placeholders})",
            params,
        ).fetchall()
        map_rows = self._conn.execute(
            f"SELECT node_key FROM maps WHERE file_path IN ({placeholders})",
            params,
        ).fetchall()

        seed_topic_keys = {str(r["node_key"]) for r in topic_rows}
        seed_map_keys = {str(r["node_key"]) for r in map_rows}
        seed_keys = seed_topic_keys | seed_map_keys

        key_rows = self._conn.execute("SELECT map_node_key, key_name FROM keys").fetchall()
        defined_key_names: set[str] = set()
        for kr in key_rows:
            m_key = str(kr["map_node_key"])
            if m_key in seed_map_keys or self._extract_file_path_from_key(m_key) in input_files:
                k_name = str(kr["key_name"]).strip()
                if k_name:
                    defined_key_names.add(k_name)

        neighbors: set[str] = set()
        referenced_key_names: set[str] = set()

        all_edges = self._conn.execute(
            "SELECT source, target, edge_type, source_file FROM edges"
        ).fetchall()

        for edge in all_edges:
            src = str(edge["source"])
            tgt = str(edge["target"])
            et = str(edge["edge_type"])
            src_file_col = normalize_path(edge["source_file"]) if edge["source_file"] else ""
            src_file = src_file_col or self._extract_file_path_from_key(src)

            src_matches = (src in seed_keys) or (src_file in input_files)

            if et == EdgeType.KEYREFS.value:
                key_name = tgt.strip()
                if src_matches and key_name:
                    referenced_key_names.add(key_name)
                if key_name in defined_key_names and src_file:
                    neighbors.add(src_file)
                continue

            tgt_file = self._extract_file_path_from_key(tgt)
            tgt_matches = (tgt in seed_keys) or (tgt_file in input_files)

            if src_matches and tgt_file:
                neighbors.add(tgt_file)
            if tgt_matches and src_file:
                neighbors.add(src_file)

        if referenced_key_names:
            for kr in key_rows:
                if str(kr["key_name"]).strip() in referenced_key_names:
                    map_file = self._extract_file_path_from_key(str(kr["map_node_key"]))
                    if map_file:
                        neighbors.add(map_file)

        neighbors -= input_files
        neighbors.discard("")
        return neighbors

    def get_counts(self) -> dict[str, int]:
        """Return counts of topics, maps, keys, edges, and indexed_files."""
        return {
            "topics": int(self._conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]),
            "maps": int(self._conn.execute("SELECT COUNT(*) FROM maps").fetchone()[0]),
            "keys": int(self._conn.execute("SELECT COUNT(*) FROM keys").fetchone()[0]),
            "edges": int(self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]),
            "indexed_files": int(
                self._conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]
            ),
        }

    # ------------------------------------------------------------------
    # v4 CRUD helpers (page views, feedback, Ask AI logs, readiness, OpenAPI)
    # ------------------------------------------------------------------

    def record_page_view(
        self,
        file_path: str | Path,
        product: str = "",
        version: str = "",
        viewed_at: str | None = None,
    ) -> int:
        """Record a single documentation page view event and return its row id."""
        norm_file = normalize_path(file_path)
        if not norm_file:
            raise ValueError("file_path is required to record a page view")
        ts = viewed_at or _utc_now_iso()

        def _insert() -> int:
            cur = self._conn.execute(
                """
                INSERT INTO page_views (file_path, product, version, viewed_at)
                VALUES (?, ?, ?, ?)
                """,
                (norm_file, str(product or "").strip(), str(version or "").strip(), ts),
            )
            return int(cur.lastrowid)

        return self._run_write_tx(_insert)

    def add_feedback(
        self,
        file_path: str | Path,
        helpful: bool | int,
        *,
        node_key: str = "",
        version: str = "",
        comment: str = "",
        source: str = "in-docs",
        ticket_id: str = "",
        status: str = "open",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """Insert a reader feedback entry and return the stored record."""
        norm_file = normalize_path(file_path)
        if not norm_file:
            raise ValueError("file_path is required to add feedback")
        ts = created_at or _utc_now_iso()
        helpful_int = 1 if helpful else 0

        def _insert() -> int:
            cur = self._conn.execute(
                """
                INSERT INTO feedback (
                    node_key, file_path, version, helpful, comment,
                    source, ticket_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(node_key or "").strip(),
                    norm_file,
                    str(version or "").strip(),
                    helpful_int,
                    str(comment or ""),
                    str(source or "in-docs").strip(),
                    str(ticket_id or "").strip(),
                    str(status or "open").strip(),
                    ts,
                ),
            )
            return int(cur.lastrowid)

        row_id = self._run_write_tx(_insert)
        row = self._conn.execute("SELECT * FROM feedback WHERE id = ?", (row_id,)).fetchone()
        return dict(row) if row is not None else {}

    def list_feedback(
        self,
        *,
        file_path: str | Path | None = None,
        status: str | None = None,
        helpful: bool | int | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List feedback entries ordered newest first with optional filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if file_path is not None:
            clauses.append("file_path = ?")
            params.append(normalize_path(file_path))
        if status is not None:
            clauses.append("status = ?")
            params.append(str(status).strip())
        if helpful is not None:
            clauses.append("helpful = ?")
            params.append(1 if helpful else 0)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        rows = self._conn.execute(
            f"SELECT * FROM feedback {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def log_ask_ai(
        self,
        query: str,
        *,
        product: str = "",
        version: str = "",
        answer: str = "",
        citations: list[Any] | None = None,
        confidence: float = 0.0,
        is_content_gap: bool | int = False,
        mode: str = "extractive",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """Log an Ask AI query/answer event and return the stored record."""
        q_text = str(query or "").strip()
        if not q_text:
            raise ValueError("query is required to log an Ask AI entry")
        ts = created_at or _utc_now_iso()
        citations_json = json.dumps(citations if citations is not None else [])
        gap_int = 1 if is_content_gap else 0

        def _insert() -> int:
            cur = self._conn.execute(
                """
                INSERT INTO ask_ai_logs (
                    query, product, version, answer, citations_json,
                    confidence, is_content_gap, mode, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    q_text,
                    str(product or "").strip(),
                    str(version or "").strip(),
                    str(answer or ""),
                    citations_json,
                    float(confidence),
                    gap_int,
                    str(mode or "extractive").strip(),
                    ts,
                ),
            )
            return int(cur.lastrowid)

        row_id = self._run_write_tx(_insert)
        row = self._conn.execute("SELECT * FROM ask_ai_logs WHERE id = ?", (row_id,)).fetchone()
        if row is None:
            return {}
        data = dict(row)
        data["citations"] = _safe_json_loads(data.get("citations_json"), [])
        return data

    def list_content_gaps(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """List Ask AI log entries flagged as content gaps ordered newest first."""
        rows = self._conn.execute(
            """
            SELECT * FROM ask_ai_logs
            WHERE is_content_gap = 1
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            data["citations"] = _safe_json_loads(data.get("citations_json"), [])
            results.append(data)
        return results

    def save_readiness_score(
        self,
        *,
        overall_score: int,
        retrievability_score: int,
        structure_score: int,
        llms_coverage_score: int,
        link_health_score: int,
        freshness_score: int,
        topics_total: int,
        topics_in_llms: int,
        broken_links: int,
        stale_topics: int,
        details: dict[str, Any] | None = None,
        computed_at: str | None = None,
    ) -> dict[str, Any]:
        """Persist an AI readiness score snapshot and return the stored record."""
        ts = computed_at or _utc_now_iso()
        details_json = json.dumps(details if details is not None else {}, sort_keys=True)

        def _insert() -> int:
            cur = self._conn.execute(
                """
                INSERT INTO readiness_scores (
                    overall_score, retrievability_score, structure_score,
                    llms_coverage_score, link_health_score, freshness_score,
                    topics_total, topics_in_llms, broken_links, stale_topics,
                    details_json, computed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(overall_score),
                    int(retrievability_score),
                    int(structure_score),
                    int(llms_coverage_score),
                    int(link_health_score),
                    int(freshness_score),
                    int(topics_total),
                    int(topics_in_llms),
                    int(broken_links),
                    int(stale_topics),
                    details_json,
                    ts,
                ),
            )
            return int(cur.lastrowid)

        row_id = self._run_write_tx(_insert)
        row = self._conn.execute(
            "SELECT * FROM readiness_scores WHERE id = ?", (row_id,)
        ).fetchone()
        if row is None:
            return {}
        data = dict(row)
        data["details"] = _safe_json_loads(data.get("details_json"), {})
        return data

    def get_latest_readiness_score(self) -> dict[str, Any] | None:
        """Return the most recently persisted readiness score snapshot, or None."""
        row = self._conn.execute(
            "SELECT * FROM readiness_scores ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["details"] = _safe_json_loads(data.get("details_json"), {})
        return data

    def save_openapi_spec(
        self,
        spec_id: str,
        title: str,
        raw_spec: str,
        *,
        version: str = "1.0.0",
        spec_format: str = "json",
        generated_files: list[str] | None = None,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """Insert or update an OpenAPI spec record and return it."""
        sid = str(spec_id or "").strip()
        if not sid:
            raise ValueError("spec_id is required to save an OpenAPI spec")
        ts = created_at or _utc_now_iso()
        gen_json = json.dumps(list(generated_files) if generated_files is not None else [])

        self._run_write_tx(
            lambda: self._conn.execute(
                """
                INSERT INTO openapi_specs (
                    id, title, version, spec_format, raw_spec, generated_files_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    version = excluded.version,
                    spec_format = excluded.spec_format,
                    raw_spec = excluded.raw_spec,
                    generated_files_json = excluded.generated_files_json,
                    created_at = excluded.created_at
                """,
                (
                    sid,
                    str(title or "").strip(),
                    str(version or "1.0.0").strip(),
                    str(spec_format or "json").strip(),
                    str(raw_spec or ""),
                    gen_json,
                    ts,
                ),
            )
        )
        saved = self.get_openapi_spec(sid)
        assert saved is not None
        return saved

    def list_openapi_specs(self) -> list[dict[str, Any]]:
        """List saved OpenAPI specs ordered newest first."""
        rows = self._conn.execute(
            "SELECT * FROM openapi_specs ORDER BY created_at DESC, id ASC"
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            data["generated_files"] = _safe_json_loads(data.get("generated_files_json"), [])
            results.append(data)
        return results

    def get_openapi_spec(self, spec_id: str) -> dict[str, Any] | None:
        """Fetch a single saved OpenAPI spec by id, or None if not found."""
        row = self._conn.execute(
            "SELECT * FROM openapi_specs WHERE id = ?",
            (str(spec_id or "").strip(),),
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["generated_files"] = _safe_json_loads(data.get("generated_files_json"), [])
        return data

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    def __enter__(self) -> GraphStore:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()
