"""All-or-nothing transactional DITA ingestion over SQLite."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from docgraph.graph.models import EdgeType, make_node_key, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.parser.dita_parser import DitaParseError, parse_dita_file
from docgraph.parser.models import ParsedMap, ParsedTopic
from docgraph.validator.validator import DitaValidator


def atomic_ingest(
    repo_path: Path | str,
    db_path: Path | str,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """Ingest a batch of DITA files atomically; any error rolls back all DB changes."""
    repo = Path(repo_path).resolve()
    db = Path(db_path)

    # Ensure schema exists before opening atomic transaction
    with GraphStore(db) as init_store:
        _ = init_store

    if files is None:
        target_files = DitaValidator(repo).discover_files()
    else:
        target_files = []
        for raw_fp in files:
            candidate = Path(raw_fp)
            full = (candidate if candidate.is_absolute() else (repo / candidate)).resolve()
            if not full.is_relative_to(repo):
                return {
                    "committed": False,
                    "rolled_back": True,
                    "error": f"Path escapes repository root: '{raw_fp}'",
                    "failed_file": str(raw_fp),
                    "topics_ingested": 0,
                    "maps_ingested": 0,
                }
            target_files.append(normalize_path(full.relative_to(repo).as_posix()))

    # Phase 1: Parse ALL files completely before touching DB state
    parsed_docs: list[tuple[str, ParsedTopic | ParsedMap]] = []
    for rel_fp in target_files:
        full_fp = repo / rel_fp
        try:
            parsed = parse_dita_file(full_fp, root_dir=repo)
        except DitaParseError as exc:
            return {
                "committed": False,
                "rolled_back": True,
                "error": str(exc),
                "failed_file": rel_fp,
                "topics_ingested": 0,
                "maps_ingested": 0,
            }
        parsed_docs.append((rel_fp, parsed))

    # Phase 2: Execute ALL SQLite writes inside ONE explicit BEGIN IMMEDIATE transaction
    conn = sqlite3.connect(str(db), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    now = datetime.now(timezone.utc).isoformat()
    topics_count = 0
    maps_count = 0

    try:
        conn.execute("BEGIN IMMEDIATE")
        for rel_fp, doc in parsed_docs:
            norm_fp = normalize_path(doc.file_path)
            node_key = make_node_key(norm_fp, doc.product, doc.version)
            if isinstance(doc, ParsedTopic):
                meta_json = json.dumps(
                    {"othermeta": doc.othermeta, "element_ids": doc.element_ids},
                    sort_keys=True,
                )
                conn.execute(
                    """
                    INSERT INTO topics (
                        node_key, id, title, file_path, product, version,
                        audience, status, topic_type, file_hash, metadata_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(node_key) DO UPDATE SET
                        id = excluded.id, title = excluded.title, file_path = excluded.file_path,
                        product = excluded.product, version = excluded.version, audience = excluded.audience,
                        status = excluded.status, topic_type = excluded.topic_type,
                        file_hash = excluded.file_hash, metadata_json = excluded.metadata_json
                    """,
                    (
                        node_key,
                        doc.id,
                        doc.title,
                        norm_fp,
                        doc.product.strip(),
                        doc.version.strip(),
                        doc.audience,
                        doc.status,
                        doc.topic_type,
                        doc.file_hash,
                        meta_json,
                    ),
                )
                conn.execute(
                    "DELETE FROM edges WHERE source = ? AND edge_type IN (?, ?, ?)",
                    (node_key, EdgeType.XREFS.value, EdgeType.CONREFS.value, EdgeType.KEYREFS.value),
                )
                for xref in doc.xrefs:
                    if not xref.href:
                        continue
                    target = (
                        xref.href
                        if (xref.scope == "external" or "://" in xref.target_file)
                        else make_node_key(_resolve_target_path(norm_fp, xref.target_file), doc.product, doc.version)
                    )
                    conn.execute(
                        """
                        INSERT INTO edges (source, target, edge_type, target_element_id, source_file, line, metadata_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (node_key, target, EdgeType.XREFS.value, xref.target_id or "", norm_fp, xref.line, "{}"),
                    )
                for conref in doc.conrefs:
                    target = make_node_key(_resolve_target_path(norm_fp, conref.target_file), doc.product, doc.version)
                    conn.execute(
                        """
                        INSERT INTO edges (source, target, edge_type, target_element_id, source_file, line, metadata_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (node_key, target, EdgeType.CONREFS.value, conref.conref_target_id or "", norm_fp, conref.line, "{}"),
                    )
                for kref in doc.keyrefs:
                    conn.execute(
                        """
                        INSERT INTO edges (source, target, edge_type, target_element_id, source_file, line, metadata_json)
                        VALUES (?, ?, ?, '', ?, ?, ?)
                        """,
                        (node_key, f"key:{kref.keyref}", EdgeType.KEYREFS.value, norm_fp, kref.line, json.dumps({"key_name": kref.keyref})),
                    )
                conn.execute(
                    """
                    INSERT INTO indexed_files (file_path, file_hash, doc_kind, last_indexed_at)
                    VALUES (?, ?, 'topic', ?)
                    ON CONFLICT(file_path) DO UPDATE SET
                        file_hash = excluded.file_hash, doc_kind = excluded.doc_kind, last_indexed_at = excluded.last_indexed_at
                    """,
                    (norm_fp, doc.file_hash, now),
                )
                topics_count += 1
            else:
                conn.execute(
                    """
                    INSERT INTO maps (node_key, id, title, file_path, product, version, file_hash, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '{}')
                    ON CONFLICT(node_key) DO UPDATE SET
                        id = excluded.id, title = excluded.title, file_path = excluded.file_path,
                        product = excluded.product, version = excluded.version, file_hash = excluded.file_hash
                    """,
                    (node_key, doc.id, doc.title, norm_fp, doc.product.strip(), doc.version.strip(), doc.file_hash),
                )
                conn.execute(
                    "DELETE FROM edges WHERE source = ? AND edge_type = ?",
                    (node_key, EdgeType.INCLUDES.value),
                )
                for tref in doc.topicrefs:
                    if not tref.href:
                        continue
                    target = (
                        tref.href
                        if (tref.scope == "external" or "://" in tref.href)
                        else make_node_key(_resolve_target_path(norm_fp, tref.href), doc.product, doc.version)
                    )
                    conn.execute(
                        """
                        INSERT INTO edges (source, target, edge_type, target_element_id, source_file, line, metadata_json)
                        VALUES (?, ?, ?, '', ?, ?, '{}')
                        """,
                        (node_key, target, EdgeType.INCLUDES.value, norm_fp, tref.line),
                    )
                conn.execute("DELETE FROM keys WHERE map_node_key = ?", (node_key,))
                for kd in doc.keydefs:
                    conn.execute(
                        """
                        INSERT INTO keys (map_node_key, key_name, href, value, product, version, line)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(map_node_key, key_name) DO UPDATE SET
                            href = excluded.href, value = excluded.value, line = excluded.line
                        """,
                        (node_key, kd.keys, kd.href, kd.value, doc.product.strip(), doc.version.strip(), kd.line),
                    )
                conn.execute(
                    """
                    INSERT INTO indexed_files (file_path, file_hash, doc_kind, last_indexed_at)
                    VALUES (?, ?, 'map', ?)
                    ON CONFLICT(file_path) DO UPDATE SET
                        file_hash = excluded.file_hash, doc_kind = excluded.doc_kind, last_indexed_at = excluded.last_indexed_at
                    """,
                    (norm_fp, doc.file_hash, now),
                )
                maps_count += 1

        conn.execute("COMMIT")
        return {
            "committed": True,
            "rolled_back": False,
            "topics_ingested": topics_count,
            "maps_ingested": maps_count,
            "files_processed": len(parsed_docs),
        }
    except Exception as exc:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        return {
            "committed": False,
            "rolled_back": True,
            "error": str(exc),
            "topics_ingested": 0,
            "maps_ingested": 0,
        }
    finally:
        conn.close()
