"""MCP tool implementations and JSON Schema definitions for DocGraph."""

from __future__ import annotations

from pathlib import Path
import posixpath
import re
import sqlite3
import tempfile
from typing import Any

from lxml import etree

from docgraph.editor import apply_change as editor_apply_change
from docgraph.graph import EdgeType, GraphStore, normalize_path
from docgraph.graph.store import _resolve_target_path
from docgraph.impact import analyze_impact
from docgraph.indexer import index_repo
from docgraph.intent import (
    ChangeIntent,
    IntentValidationError,
    parse_change_dict,
    parse_change_yaml,
    parse_jira_ticket,
)
from docgraph.parser.dita_parser import localname, make_secure_xml_parser
from docgraph.placement import ApprovalRequiredError
from docgraph.placement import find_orphans as placement_find_orphans
from docgraph.placement import suggest_placement as placement_suggest_placement
from docgraph.validator import validate_repo

_VALID_DIRECTIONS = frozenset({"both", "out", "outgoing", "in", "incoming"})
_DEPRECATED_STATUSES = frozenset({"deprecated", "obsolete", "retired", "eol"})
_VERSION_TOKEN_RE = re.compile(r"(?:^|(?<=[/_\-.]))v?(\d+(?:\.\d+)*)(?=$|[/_\-.])", re.IGNORECASE)
_STRIP_PATH_VER_RE = re.compile(r"(?:^|(?<=[/_\-.]))v?\d+(?:\.\d+)*(?=$|[/_\-.])", re.IGNORECASE)


def _resolve_repo_path(repo_path: Path | str) -> Path:
    """Validate and resolve the DITA repository directory."""
    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(
            f"Repository path does not exist or is not a directory: '{repo_path}'"
        )
    return repo


def _resolve_db_path(
    repo: Path,
    db_path: Path | str | None,
    *,
    must_exist: bool = True,
) -> Path:
    """Resolve the SQLite GraphStore path for a repository."""
    if db_path is not None:
        candidate = Path(db_path)
        if not candidate.is_absolute() and not candidate.exists() and (repo / candidate).exists():
            candidate = repo / candidate
        resolved = candidate.resolve() if candidate.exists() else candidate
    else:
        resolved = repo / ".docgraph" / "docgraph.db"

    if must_exist and not resolved.exists():
        raise FileNotFoundError(
            f"Graph database not found at '{resolved}'. Run 'docgraph index' first."
        )
    return resolved


def _parse_change_input(
    change: str | Path | dict[str, Any] | ChangeIntent,
    repo: Path,
    *,
    is_jira: bool = False,
) -> ChangeIntent:
    """Parse a change specification from file path, inline YAML/JSON, or dict."""
    if isinstance(change, ChangeIntent):
        return change

    if isinstance(change, dict):
        looks_like_jira = is_jira or (
            "fields" in change or ("key" in change and "change_id" not in change)
        )
        if looks_like_jira:
            return parse_jira_ticket(change)
        return parse_change_dict(change)

    if isinstance(change, (str, Path)):
        source: Path | str = change
        if isinstance(change, Path):
            if not change.is_absolute() and not change.exists() and (repo / change).exists():
                source = repo / change
        elif "\n" not in change and "\r" not in change:
            cand = Path(change.strip())
            if not cand.is_absolute() and not cand.exists() and (repo / cand).exists():
                source = repo / cand

        is_json = False
        if isinstance(source, Path):
            is_json = source.suffix.lower() == ".json"
        elif isinstance(source, str) and "\n" not in source and "\r" not in source:
            is_json = source.strip().lower().endswith(".json")

        if is_jira or is_json:
            return parse_jira_ticket(source)
        return parse_change_yaml(source)

    raise IntentValidationError(
        f"Unsupported change input type: {type(change).__name__}",
        code="invalid_format",
        questions=["Please provide a change YAML/JSON path, inline YAML string, or dictionary."],
    )


def _matches_scope(
    record: dict[str, Any],
    *,
    product: str | None = None,
    version: str | None = None,
) -> bool:
    """Return True if a topic/map record matches optional product and version filters."""
    if product is not None and str(record.get("product") or "").strip() != product.strip():
        return False
    if version is not None and str(record.get("version") or "").strip() != version.strip():
        return False
    return True


def _resolve_topic_records(
    store: GraphStore,
    query: str,
    *,
    product: str | None = None,
    version: str | None = None,
    include_maps: bool = False,
) -> list[dict[str, Any]]:
    """Resolve a query (node_key, topic.id, or file_path) to matching GraphStore records."""
    raw = (query or "").strip()
    if not raw:
        return []

    exact_topic = store.get_topic(raw)
    if exact_topic is not None and _matches_scope(exact_topic, product=product, version=version):
        exact_topic["node_type"] = "topic"
        return [exact_topic]

    if include_maps:
        exact_map = store.get_map(raw)
        if exact_map is not None and _matches_scope(exact_map, product=product, version=version):
            exact_map["node_type"] = "map"
            return [exact_map]

    all_topics = store.get_topics(product=product, version=version)
    for t in all_topics:
        t["node_type"] = "topic"

    by_id = [t for t in all_topics if str(t.get("id") or "").strip() == raw]
    if by_id:
        return by_id

    norm = normalize_path(raw)
    by_path = [t for t in all_topics if t.get("file_path") == norm]
    if by_path:
        return by_path

    if norm:
        suffix = f"/{norm}"
        by_suffix = [t for t in all_topics if str(t.get("file_path") or "").endswith(suffix)]
        if by_suffix:
            return by_suffix

        if "/" not in norm:
            by_base = [
                t
                for t in all_topics
                if posixpath.basename(str(t.get("file_path") or "")) == norm
            ]
            if by_base:
                return by_base

    if include_maps:
        all_maps = store.get_maps(product=product, version=version)
        for m in all_maps:
            m["node_type"] = "map"

        maps_by_id = [m for m in all_maps if str(m.get("id") or "").strip() == raw]
        if maps_by_id:
            return maps_by_id

        maps_by_path = [m for m in all_maps if m.get("file_path") == norm]
        if maps_by_path:
            return maps_by_path

        if norm:
            suffix = f"/{norm}"
            maps_by_suffix = [
                m for m in all_maps if str(m.get("file_path") or "").endswith(suffix)
            ]
            if maps_by_suffix:
                return maps_by_suffix

    return []


def _parse_version_tuple(version_str: str) -> tuple[int, ...] | None:
    """Parse a version string (e.g. 'v2', '3.1.0') into an integer tuple for comparison."""
    cleaned = (version_str or "").strip()
    if not cleaned:
        return None
    match = _VERSION_TOKEN_RE.search(cleaned)
    if not match:
        return None
    parts = [int(p) for p in match.group(1).split(".") if p.isdigit()]
    return tuple(parts) if parts else None


def _extract_version_tuple_from_topic(topic: dict[str, Any]) -> tuple[int, ...] | None:
    """Extract a comparable version tuple from topic metadata or file_path."""
    ver = _parse_version_tuple(str(topic.get("version") or ""))
    if ver is not None:
        return ver
    fp = str(topic.get("file_path") or "")
    matches = _VERSION_TOKEN_RE.findall(fp)
    if matches:
        parts = [int(p) for p in matches[-1].split(".") if p.isdigit()]
        return tuple(parts) if parts else None
    return None


def _strip_version_tokens(text: str) -> str:
    """Normalize a path or ID by removing version segments for counterpart comparison."""
    stripped = _STRIP_PATH_VER_RE.sub("", text.strip().lower())
    stripped = re.sub(r"[/_\-.]{2,}", lambda m: m.group(0)[0], stripped)
    return stripped


def _topic_summary(topic: dict[str, Any]) -> dict[str, Any]:
    """Return a compact JSON-serializable summary of a topic record."""
    return {
        "node_key": str(topic.get("node_key") or ""),
        "id": str(topic.get("id") or ""),
        "title": str(topic.get("title") or ""),
        "file_path": str(topic.get("file_path") or ""),
        "product": str(topic.get("product") or ""),
        "version": str(topic.get("version") or ""),
        "status": str(topic.get("status") or ""),
    }


def _find_higher_version_counterparts(
    src: dict[str, Any],
    pool: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Find active higher-version counterpart topics for a source topic."""
    src_ver_tuple = _extract_version_tuple_from_topic(src)
    if src_ver_tuple is None:
        return []

    src_key = str(src.get("node_key") or "")
    src_fp = str(src.get("file_path") or "")
    src_ver = str(src.get("version") or "").strip()
    src_id = str(src.get("id") or "").strip()
    src_fp_stripped = _strip_version_tokens(src_fp)
    src_base_stripped = _strip_version_tokens(posixpath.basename(src_fp))
    src_id_stripped = _strip_version_tokens(src_id) if src_id else ""

    matches: list[tuple[int, tuple[int, ...], dict[str, Any]]] = []
    for cand in pool:
        if str(cand.get("node_key") or "") == src_key:
            continue
        cand_status = str(cand.get("status") or "").strip().lower()
        if cand_status in _DEPRECATED_STATUSES:
            continue

        cand_ver_tuple = _extract_version_tuple_from_topic(cand)
        if cand_ver_tuple is None or cand_ver_tuple <= src_ver_tuple:
            continue

        cand_fp = str(cand.get("file_path") or "")
        cand_ver = str(cand.get("version") or "").strip()
        cand_id = str(cand.get("id") or "").strip()

        rank = 0
        if cand_fp == src_fp:
            rank = 4
        elif (
            src_ver
            and cand_ver
            and src_ver.lower() in src_fp.lower()
            and re.sub(re.escape(src_ver), cand_ver, src_fp, flags=re.IGNORECASE) == cand_fp
        ):
            rank = 3
        elif _strip_version_tokens(cand_fp) == src_fp_stripped:
            rank = 2
        elif (
            posixpath.dirname(cand_fp) == posixpath.dirname(src_fp)
            and _strip_version_tokens(posixpath.basename(cand_fp)) == src_base_stripped
        ):
            rank = 1
        elif src_id and cand_id and (
            cand_id == src_id
            or (src_id_stripped and _strip_version_tokens(cand_id) == src_id_stripped)
        ):
            rank = 1

        if rank > 0:
            matches.append((rank, cand_ver_tuple, cand))

    matches.sort(key=lambda item: (item[0], item[1], item[2].get("node_key", "")), reverse=True)
    return [item[2] for item in matches]


def find_impacted_topics(
    change: str | Path | dict[str, Any] | None = None,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    is_jira: bool = False,
    *,
    change_file: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Analyze documentation impact for a change YAML, dict, or Jira ticket."""
    change_input = change if change is not None else change_file
    if change_input is None:
        raise ValueError("Missing required argument: 'change' (or 'change_file').")
    repo = _resolve_repo_path(repo_path)
    intent = _parse_change_input(change_input, repo, is_jira=is_jira)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    with GraphStore(resolved_db) as store:
        report = analyze_impact(store, intent, repo_path=repo)
    return report.to_dict()


def get_topic_graph(
    topic_id: str | None = None,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    hops: int = 2,
    direction: str = "both",
    *,
    topic: str | None = None,
) -> dict[str, Any]:
    """Traverse the DocGraph neighborhood around a topic (or map) up to N hops."""
    query = topic_id if topic_id is not None else topic
    if query is None:
        raise ValueError("Missing required argument: 'topic_id' (or 'topic').")
    if hops < 0:
        raise ValueError("hops must be >= 0")
    if direction not in _VALID_DIRECTIONS:
        raise ValueError(
            f"Invalid direction '{direction}'. Must be one of: {sorted(_VALID_DIRECTIONS)}"
        )

    repo = _resolve_repo_path(repo_path)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    with GraphStore(resolved_db) as store:
        matches = _resolve_topic_records(store, query, include_maps=True)
        start_keys = [str(m["node_key"]) for m in matches]

        merged_nodes: list[dict[str, Any]] = []
        seen_node_keys: set[str] = set()
        merged_edges: list[dict[str, Any]] = []
        seen_edge_ids: set[int] = set()
        merged_visited: list[str] = []
        seen_visited: set[str] = set()

        for sk in start_keys:
            traversal = store.traverse(sk, max_hops=hops, direction=direction)
            for node in traversal["nodes"]:
                nk = str(node["node_key"])
                if nk not in seen_node_keys:
                    seen_node_keys.add(nk)
                    merged_nodes.append(dict(node))
            for edge in traversal["edges"]:
                eid = int(edge["id"])
                if eid not in seen_edge_ids:
                    seen_edge_ids.add(eid)
                    merged_edges.append(dict(edge))
            for vk in traversal["visited_keys"]:
                if vk not in seen_visited:
                    seen_visited.add(vk)
                    merged_visited.append(vk)

    return {
        "query": query,
        "hops": hops,
        "direction": direction,
        "start_keys": start_keys,
        "nodes": merged_nodes,
        "edges": merged_edges,
        "visited_keys": merged_visited,
    }


def get_replacement(
    topic: str,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    product: str | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    """Look up replacement topics via REPLACED_BY edges, othermeta, or higher-version counterparts."""
    repo = _resolve_repo_path(repo_path)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    with GraphStore(resolved_db) as store:
        source_matches = _resolve_topic_records(
            store,
            topic,
            product=product,
            version=version,
            include_maps=False,
        )
        source_topics = [_topic_summary(t) for t in source_matches]

        candidates: list[dict[str, Any]] = []
        seen_candidates: set[tuple[str, str]] = set()

        def add_candidate(
            *,
            target: str,
            source_kind: str,
            reason: str,
            resolved_topic: dict[str, Any] | None = None,
        ) -> None:
            cand_key = str(resolved_topic["node_key"]) if resolved_topic else ""
            dedup_id = (target, cand_key)
            if not target or dedup_id in seen_candidates:
                return
            seen_candidates.add(dedup_id)
            candidates.append(
                {
                    "target": target,
                    "file_path": str(resolved_topic.get("file_path") or "")
                    if resolved_topic
                    else (target if ".dita" in target else ""),
                    "node_key": cand_key,
                    "id": str(resolved_topic.get("id") or "") if resolved_topic else "",
                    "title": str(resolved_topic.get("title") or "") if resolved_topic else "",
                    "product": str(resolved_topic.get("product") or "") if resolved_topic else "",
                    "version": str(resolved_topic.get("version") or "") if resolved_topic else "",
                    "status": str(resolved_topic.get("status") or "") if resolved_topic else "",
                    "source": source_kind,
                    "reason": reason,
                }
            )

        # (a) REPLACED_BY edges
        for src in source_matches:
            for edge in store.get_edges(source=src["node_key"], edge_type=EdgeType.REPLACED_BY):
                tgt_raw = str(edge.get("target") or "").strip()
                tgt_topic = store.get_topic(tgt_raw)
                if tgt_topic is None:
                    extracted_fp = GraphStore._extract_file_path_from_key(tgt_raw)
                    resolved_list = _resolve_topic_records(
                        store,
                        extracted_fp or tgt_raw,
                        product=src.get("product") or None,
                    )
                    if not resolved_list and extracted_fp:
                        resolved_list = _resolve_topic_records(store, extracted_fp)
                    tgt_topic = resolved_list[0] if resolved_list else None

                target_label = (
                    str(tgt_topic["file_path"])
                    if tgt_topic is not None
                    else (GraphStore._extract_file_path_from_key(tgt_raw) or tgt_raw)
                )
                add_candidate(
                    target=target_label,
                    source_kind="edge",
                    reason=f"REPLACED_BY edge from {src['node_key']}",
                    resolved_topic=tgt_topic,
                )

        # (b) othermeta["replaced-by"]
        for src in source_matches:
            othermeta = (src.get("metadata") or {}).get("othermeta") or {}
            if not isinstance(othermeta, dict):
                continue
            rep_val = str(
                othermeta.get("replaced-by") or othermeta.get("replaced_by") or ""
            ).strip()
            if not rep_val:
                continue

            resolved_topics: list[dict[str, Any]] = []
            rel_resolved = _resolve_target_path(str(src.get("file_path") or ""), rep_val)
            if rel_resolved:
                resolved_topics = _resolve_topic_records(
                    store,
                    rel_resolved,
                    product=src.get("product") or None,
                )
            if not resolved_topics:
                resolved_topics = _resolve_topic_records(
                    store,
                    rep_val,
                    product=src.get("product") or None,
                )
            if not resolved_topics:
                resolved_topics = _resolve_topic_records(store, rep_val)

            if not resolved_topics:
                # Handle version-string values such as replaced-by="v3"
                ver_pool = store.get_topics(
                    product=str(src.get("product") or "").strip() or None,
                    version=rep_val,
                )
                resolved_topics = _find_higher_version_counterparts(src, ver_pool)

            if resolved_topics:
                for rt in resolved_topics:
                    add_candidate(
                        target=str(rt["file_path"]),
                        source_kind="othermeta",
                        reason=f"othermeta['replaced-by']={rep_val!r} on {src['node_key']}",
                        resolved_topic=rt,
                    )
            else:
                add_candidate(
                    target=rep_val,
                    source_kind="othermeta",
                    reason=f"othermeta['replaced-by']={rep_val!r} on {src['node_key']}",
                    resolved_topic=None,
                )

        # (c) Active higher-version counterparts
        for src in source_matches:
            src_prod = str(src.get("product") or "").strip()
            pool = store.get_topics(product=src_prod) if src_prod else store.get_topics()
            for counterpart in _find_higher_version_counterparts(src, pool):
                add_candidate(
                    target=str(counterpart["file_path"]),
                    source_kind="higher_version",
                    reason=(
                        f"Active higher-version counterpart "
                        f"({counterpart.get('version') or 'newer'}) for {src['node_key']}"
                    ),
                    resolved_topic=counterpart,
                )

    replacement = candidates[0]["target"] if candidates else None
    return {
        "query": topic,
        "found": replacement is not None,
        "source_topics": source_topics,
        "replacement": replacement,
        "candidates": candidates,
    }


def find_orphans(
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    include_archived_maps: bool = True,
) -> dict[str, Any]:
    """List topics in the knowledge graph not referenced by any DITA map."""
    repo = _resolve_repo_path(repo_path)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    with GraphStore(resolved_db) as store:
        items = placement_find_orphans(store, include_archived_maps=include_archived_maps)

    return {
        "total": len(items),
        "orphans": [item.model_dump(mode="json") for item in items],
    }


def suggest_placement(
    new_topic_path: Path | str,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    duplicate_threshold: float = 0.85,
    top_k: int = 2,
) -> dict[str, Any]:
    """Suggest compatible DITA map placement for a new topic and detect near-duplicates."""
    repo = _resolve_repo_path(repo_path)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    with GraphStore(resolved_db) as store:
        proposal = placement_suggest_placement(
            store,
            new_topic_path,
            repo_path=repo,
            duplicate_threshold=duplicate_threshold,
            top_k=top_k,
        )
    return proposal.to_dict()


def apply_change(
    change: str | Path | dict[str, Any] | None = None,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    approval: bool = False,
    dry_run: bool = False,
    create_pr: bool = True,
    approve_conref_sources: bool = False,
    is_jira: bool = False,
    *,
    change_file: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply a validated documentation change safely (strictly requires approval=True)."""
    if approval is not True:
        raise ApprovalRequiredError(
            "Human approval required (approval=True) before applying changes."
        )

    change_input = change if change is not None else change_file
    if change_input is None:
        raise ValueError("Missing required argument: 'change' (or 'change_file').")

    repo = _resolve_repo_path(repo_path)
    intent = _parse_change_input(change_input, repo, is_jira=is_jira)
    target_db = (
        _resolve_db_path(repo, db_path, must_exist=False)
        if db_path is not None
        else (repo / ".docgraph" / "docgraph.db")
    )

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    try:
        if target_db.exists():
            effective_db = target_db
        elif dry_run:
            temp_dir = tempfile.TemporaryDirectory()
            effective_db = Path(temp_dir.name) / "docgraph.db"
            index_repo(repo_path=repo, db_path=effective_db)
        else:
            effective_db = target_db
            index_repo(repo_path=repo, db_path=effective_db)

        with GraphStore(effective_db) as store:
            report = analyze_impact(store, intent, repo_path=repo)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    result = editor_apply_change(
        repo_path=repo,
        intent=intent,
        report=report,
        dry_run=dry_run,
        create_pr=create_pr,
        approve_conref_sources=approve_conref_sources,
    )
    return result.to_dict()


# ---------------------------------------------------------------------------
# v4 Dual MCP: Reader & Authoring tools
# ---------------------------------------------------------------------------

_ALLOWED_DRAFT_TOPIC_TYPES = frozenset({"topic", "concept", "task", "reference"})
_BODY_TAG_BY_TYPE = {
    "topic": "body",
    "concept": "conbody",
    "task": "taskbody",
    "reference": "refbody",
}
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


def _safe_resolve_repo_file(repo: Path, file_path: str) -> tuple[Path, str]:
    """Resolve a relative path strictly inside `repo`, blocking traversal with ValueError."""
    raw = str(file_path or "").strip()
    if not raw:
        raise ValueError("file_path must be a non-empty relative path.")
    if "\x00" in raw:
        raise ValueError("Invalid file_path containing null byte.")
    normalized_raw = raw.replace("\\", "/")
    if normalized_raw.startswith("/") or _DRIVE_PREFIX_RE.match(normalized_raw):
        candidate = Path(raw).resolve()
    else:
        parts = [p for p in normalized_raw.split("/") if p]
        if any(p == ".." for p in parts):
            raise ValueError(f"Path traversal blocked for '{file_path}'.")
        candidate = (repo / normalized_raw).resolve()

    repo_resolved = repo.resolve()
    try:
        rel = candidate.relative_to(repo_resolved)
    except ValueError as exc:
        raise ValueError(f"Path '{file_path}' escapes repository root.") from exc
    return candidate, rel.as_posix()


def _fallback_search_docs(
    db_path: Path,
    query: str,
    *,
    product: str | None = None,
    version: str | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Direct SQLite search fallback against rag_chunks or topics tables."""
    terms = [t.strip().lower() for t in re.findall(r"[A-Za-z0-9_.-]+", query) if len(t.strip()) >= 2]
    if not terms:
        terms = [query.strip().lower()] if query.strip() else []
    if not terms:
        return []

    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        results: list[dict[str, Any]] = []
        if "rag_chunks" in tables:
            like_clauses = " OR ".join("(LOWER(title) LIKE ? OR LOWER(body) LIKE ?)" for _ in terms)
            params: list[Any] = []
            for t in terms:
                pat = f"%{t}%"
                params.extend([pat, pat])
            rows = conn.execute(
                f"SELECT node_key, topic_id, file_path, product, version, status, title, body "
                f"FROM rag_chunks WHERE ({like_clauses}) LIMIT ?",
                (*params, max(20, int(top_k) * 5)),
            ).fetchall()
            for r in rows:
                d = dict(r)
                if not _matches_scope(d, product=product, version=version):
                    continue
                hay = f"{d.get('title', '')} {d.get('body', '')}".lower()
                score = sum(1 for t in terms if t in hay)
                results.append(
                    {
                        "node_key": str(d.get("node_key") or ""),
                        "topic_id": str(d.get("topic_id") or ""),
                        "file_path": str(d.get("file_path") or ""),
                        "title": str(d.get("title") or ""),
                        "product": str(d.get("product") or ""),
                        "version": str(d.get("version") or ""),
                        "snippet": str(d.get("body") or "")[:300],
                        "score": score,
                    }
                )
        elif "topics" in tables:
            like_clauses = " OR ".join(
                "(LOWER(title) LIKE ? OR LOWER(file_path) LIKE ? OR LOWER(id) LIKE ?)"
                for _ in terms
            )
            params = []
            for t in terms:
                pat = f"%{t}%"
                params.extend([pat, pat, pat])
            rows = conn.execute(
                f"SELECT node_key, id, title, file_path, product, version, status "
                f"FROM topics WHERE ({like_clauses}) LIMIT ?",
                (*params, max(20, int(top_k) * 5)),
            ).fetchall()
            for r in rows:
                d = dict(r)
                if not _matches_scope(d, product=product, version=version):
                    continue
                hay = f"{d.get('title', '')} {d.get('file_path', '')} {d.get('id', '')}".lower()
                score = sum(1 for t in terms if t in hay)
                results.append(
                    {
                        "node_key": str(d.get("node_key") or ""),
                        "topic_id": str(d.get("id") or ""),
                        "file_path": str(d.get("file_path") or ""),
                        "title": str(d.get("title") or ""),
                        "product": str(d.get("product") or ""),
                        "version": str(d.get("version") or ""),
                        "snippet": str(d.get("title") or ""),
                        "score": score,
                    }
                )
        results.sort(key=lambda item: (-int(item.get("score", 0)), item.get("file_path", "")))
        return results[: max(1, int(top_k))]
    finally:
        conn.close()


def search_docs(
    query: str,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    product: str | None = None,
    version: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Read-only documentation search across GraphRAG index or indexed topics."""
    q = str(query or "").strip()
    if not q:
        raise ValueError("Missing required argument: 'query'.")
    if top_k < 1:
        raise ValueError("top_k must be >= 1")

    repo = _resolve_repo_path(repo_path)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    results: list[dict[str, Any]] = []
    used_rag = False
    try:
        from docgraph.rag.retriever import retrieve as rag_retrieve

        rag_hits = rag_retrieve(
            q,
            resolved_db,
            top_k=top_k,
            product=product,
            version=version,
        )
        if rag_hits:
            used_rag = True
            for item in rag_hits:
                results.append(
                    {
                        "node_key": str(item.get("node_key") or ""),
                        "topic_id": str(item.get("topic_id") or ""),
                        "file_path": str(item.get("file_path") or ""),
                        "title": str(item.get("title") or ""),
                        "product": str(item.get("product") or ""),
                        "version": str(item.get("version") or ""),
                        "snippet": str(item.get("body") or "")[:300],
                        "neighbors": item.get("neighbors", []),
                    }
                )
    except ImportError:
        used_rag = False

    if not results:
        results = _fallback_search_docs(
            resolved_db,
            q,
            product=product,
            version=version,
            top_k=top_k,
        )

    return {
        "query": q,
        "product": product,
        "version": version,
        "top_k": top_k,
        "total": len(results),
        "backend": "rag" if used_rag else "graph_store",
        "results": results,
    }


def _extract_xml_section(root: etree._Element, section: str) -> tuple[str, str, bool]:
    """Extract title and prose content from a DITA XML document or matching section."""
    doc_title = ""
    for child in root:
        if isinstance(child.tag, str) and localname(child) == "title":
            doc_title = " ".join("".join(child.itertext()).split())
            break

    target = section.strip()
    if not target:
        parts: list[str] = []
        for el in root:
            if isinstance(el.tag, str) and localname(el) not in {"prolog", "titlealts"}:
                txt = " ".join("".join(el.itertext()).split())
                if txt:
                    parts.append(txt)
        return doc_title, "\n\n".join(parts), True

    target_lower = target.lower()
    # 1. Exact id match
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        el_id = (el.attrib.get("id") or "").strip()
        if el_id and el_id.lower() == target_lower:
            sec_title = doc_title
            for child in el:
                if isinstance(child.tag, str) and localname(child) == "title":
                    sec_title = " ".join("".join(child.itertext()).split())
                    break
            txt = " ".join("".join(el.itertext()).split())
            return sec_title, txt, True

    # 2. Section/topic title substring match
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if localname(el) in {"section", "topic", "concept", "task", "reference"}:
            for child in el:
                if isinstance(child.tag, str) and localname(child) == "title":
                    t_text = " ".join("".join(child.itertext()).split())
                    if target_lower in t_text.lower():
                        txt = " ".join("".join(el.itertext()).split())
                        return t_text, txt, True

    return doc_title, "", False


def _extract_markdown_section(text: str, section: str) -> tuple[str, str, bool]:
    """Extract a heading section from Markdown/text content."""
    lines = text.splitlines()
    doc_title = ""
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            doc_title = stripped.lstrip("#").strip()
            break

    target = section.strip().lower()
    if not target:
        return doc_title, text.strip(), True

    capturing = False
    capture_level = 0
    captured_title = ""
    buf: list[str] = []
    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            level = len(m.group(1))
            heading = m.group(2).strip()
            if capturing and level <= capture_level:
                break
            if not capturing and target in heading.lower():
                capturing = True
                capture_level = level
                captured_title = heading
                buf.append(line)
                continue
        if capturing:
            buf.append(line)

    if capturing:
        return captured_title, "\n".join(buf).strip(), True
    return doc_title, "", False


def get_section(
    file_path: str,
    section: str = "",
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Read-only retrieval of a document or named section (blocks path traversal)."""
    _ = db_path  # accepted for uniform reader tool signature
    repo = _resolve_repo_path(repo_path)
    full_path, norm_rel = _safe_resolve_repo_file(repo, file_path)
    if not full_path.exists() or not full_path.is_file():
        raise FileNotFoundError(f"Document not found: '{norm_rel}'")

    suffix = full_path.suffix.lower()
    if suffix in {".dita", ".ditamap", ".xml"}:
        raw = full_path.read_bytes()
        try:
            root = etree.fromstring(raw, parser=make_secure_xml_parser())
        except (etree.XMLSyntaxError, ValueError) as exc:
            raise ValueError(f"Failed to parse XML '{norm_rel}': {exc}") from exc
        title, content, found = _extract_xml_section(root, section)
    else:
        raw_text = full_path.read_text(encoding="utf-8", errors="replace")
        title, content, found = _extract_markdown_section(raw_text, section)

    return {
        "file_path": norm_rel,
        "section": section,
        "title": title,
        "content": content,
        "found": found,
    }


def preview_impact(
    change: str | Path | dict[str, Any] | None = None,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    is_jira: bool = False,
    *,
    change_file: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Authoring tool: preview impact of a change without mutating files."""
    return find_impacted_topics(
        change=change,
        repo_path=repo_path,
        db_path=db_path,
        is_jira=is_jira,
        change_file=change_file,
    )


def propose_change(
    change: str | Path | dict[str, Any] | None = None,
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
    is_jira: bool = False,
    *,
    change_file: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Authoring tool: compute impact and a dry-run patch proposal (never writes files)."""
    change_input = change if change is not None else change_file
    if change_input is None:
        raise ValueError("Missing required argument: 'change' (or 'change_file').")
    repo = _resolve_repo_path(repo_path)
    intent = _parse_change_input(change_input, repo, is_jira=is_jira)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=True)

    with GraphStore(resolved_db) as store:
        report = analyze_impact(store, intent, repo_path=repo)

    proposal: dict[str, Any] | None = None
    note = ""
    try:
        dry_res = editor_apply_change(
            repo_path=repo,
            intent=intent,
            report=report,
            dry_run=True,
            create_pr=False,
        )
        proposal = dry_res.to_dict()
    except NotImplementedError as exc:
        note = str(exc)

    return {
        "approval_required": True,
        "applied": False,
        "impact": report.to_dict(),
        "proposal": proposal,
        "note": note,
    }


def draft_topic(
    title: str,
    topic_id: str = "",
    topic_type: str = "concept",
    shortdesc: str = "",
    body: str = "",
    product: str = "",
    version: str = "",
    audience: str = "developer",
    repo_path: Path | str = ".",
    output_path: str | None = None,
    write: bool = False,
    approval: bool = False,
) -> dict[str, Any]:
    """Authoring tool: draft a well-formed DITA topic (writes only with write=True and approval=True)."""
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("Missing required argument: 'title'.")
    ttype = str(topic_type or "concept").strip().lower()
    if ttype not in _ALLOWED_DRAFT_TOPIC_TYPES:
        raise ValueError(
            f"Invalid topic_type '{topic_type}'. Must be one of: {sorted(_ALLOWED_DRAFT_TOPIC_TYPES)}"
        )

    eff_id = str(topic_id or "").strip()
    if not eff_id:
        eff_id = re.sub(r"[^a-z0-9]+", "_", clean_title.lower()).strip("_") or "draft_topic"

    root = etree.Element(ttype, id=eff_id)
    title_el = etree.SubElement(root, "title")
    title_el.text = clean_title
    if shortdesc.strip():
        sd_el = etree.SubElement(root, "shortdesc")
        sd_el.text = shortdesc.strip()

    if product.strip() or version.strip() or audience.strip():
        prolog_el = etree.SubElement(root, "prolog")
        meta_el = etree.SubElement(prolog_el, "metadata")
        if product.strip() or version.strip():
            prodinfo_el = etree.SubElement(meta_el, "prodinfo")
            if product.strip():
                prodname_el = etree.SubElement(prodinfo_el, "prodname")
                prodname_el.text = product.strip()
            if version.strip():
                vrmlist_el = etree.SubElement(prodinfo_el, "vrmlist")
                etree.SubElement(vrmlist_el, "vrm", version=version.strip())
        if audience.strip():
            etree.SubElement(meta_el, "audience", type=audience.strip())

    body_el = etree.SubElement(root, _BODY_TAG_BY_TYPE[ttype])
    if body.strip():
        for para in [p.strip() for p in body.strip().splitlines() if p.strip()]:
            p_el = etree.SubElement(body_el, "p")
            p_el.text = para
    else:
        p_el = etree.SubElement(body_el, "p")
        p_el.text = "Documentation content pending."

    xml_text = etree.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
    ).decode("utf-8")

    written_path: str | None = None
    if write:
        if approval is not True:
            raise ApprovalRequiredError(
                "Human approval required (approval=True) before writing a drafted topic."
            )
        if not output_path:
            raise ValueError("output_path is required when write=True.")
        repo = _resolve_repo_path(repo_path)
        full_path, norm_rel = _safe_resolve_repo_file(repo, output_path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(xml_text, encoding="utf-8")
        written_path = norm_rel

    return {
        "topic_id": eff_id,
        "topic_type": ttype,
        "title": clean_title,
        "xml": xml_text,
        "written": written_path is not None,
        "output_path": written_path,
    }


def validate(
    repo_path: Path | str = ".",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Authoring tool: validate DITA XML, references, and graph consistency."""
    repo = _resolve_repo_path(repo_path)
    resolved_db = _resolve_db_path(repo, db_path, must_exist=False)
    if resolved_db.exists():
        with GraphStore(resolved_db) as store:
            report = validate_repo(repo_path=repo, store=store)
    else:
        report = validate_repo(repo_path=repo, store=None)
    return report.to_dict()


READER_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_docs",
        "description": "Search indexed documentation topics (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query text.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "product": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional product filter.",
                },
                "version": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional version filter.",
                },
                "top_k": {
                    "type": "integer",
                    "default": 5,
                    "minimum": 1,
                    "description": "Maximum number of results to return.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_section",
        "description": "Read a documentation file or named section strictly inside repo_path (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Relative path to the document inside repo_path.",
                },
                "section": {
                    "type": "string",
                    "default": "",
                    "description": "Optional section id or heading title to extract.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
            },
            "required": ["file_path"],
        },
    },
]

_NEW_AUTHORING_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "propose_change",
        "description": "Compute impact and a dry-run patch proposal without modifying repository files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "change": {
                    "type": ["string", "object"],
                    "description": "Change YAML/JSON file path, inline YAML/JSON string, or change dict.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "is_jira": {
                    "type": "boolean",
                    "default": False,
                    "description": "Parse change input as a Jira ticket payload.",
                },
            },
            "required": ["change"],
        },
    },
    {
        "name": "preview_impact",
        "description": "Preview documentation impact across DITA topics, maps, xrefs, keydefs, and conrefs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "change": {
                    "type": ["string", "object"],
                    "description": "Change YAML/JSON file path, inline YAML/JSON string, or change dict.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "is_jira": {
                    "type": "boolean",
                    "default": False,
                    "description": "Parse change input as a Jira ticket payload.",
                },
            },
            "required": ["change"],
        },
    },
    {
        "name": "draft_topic",
        "description": "Draft a well-formed DITA topic XML document (writes only with write=True and approval=True).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Topic title."},
                "topic_id": {"type": "string", "default": "", "description": "Optional DITA topic id."},
                "topic_type": {
                    "type": "string",
                    "enum": ["topic", "concept", "task", "reference"],
                    "default": "concept",
                    "description": "DITA root element type.",
                },
                "shortdesc": {"type": "string", "default": "", "description": "Short description."},
                "body": {"type": "string", "default": "", "description": "Plain-text body paragraphs."},
                "product": {"type": "string", "default": "", "description": "Product metadata."},
                "version": {"type": "string", "default": "", "description": "Version metadata."},
                "audience": {"type": "string", "default": "developer", "description": "Audience type."},
                "repo_path": {"type": "string", "default": ".", "description": "Repository root path."},
                "output_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Relative path under repo_path when write=True.",
                },
                "write": {"type": "boolean", "default": False, "description": "Write draft to disk."},
                "approval": {
                    "type": "boolean",
                    "default": False,
                    "description": "Explicit human approval required when write=True.",
                },
            },
            "required": ["title"],
        },
    },
    {
        "name": "validate",
        "description": "Validate DITA XML syntax, links, keyrefs, and conrefs in a repository.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
            },
            "required": [],
        },
    },
]

_LEGACY_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "find_impacted_topics",
        "description": (
            "Analyze documentation impact across DITA topics, maps, xrefs, keydefs, and conrefs "
            "for a change specification YAML, dict, or Jira ticket."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "change": {
                    "type": ["string", "object"],
                    "description": "Change YAML/JSON file path, inline YAML/JSON string, or change dict.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "is_jira": {
                    "type": "boolean",
                    "default": False,
                    "description": "Parse change input as a Jira ticket payload.",
                },
            },
            "required": ["change"],
        },
    },
    {
        "name": "get_topic_graph",
        "description": (
            "Retrieve the graph neighborhood (nodes, edges, visited_keys) around a topic or map "
            "up to N hops."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic_id": {
                    "type": "string",
                    "description": "Topic node_key, DITA topic id, or file_path.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "hops": {
                    "type": "integer",
                    "default": 2,
                    "minimum": 0,
                    "description": "Maximum BFS traversal depth.",
                },
                "direction": {
                    "type": "string",
                    "enum": ["both", "out", "outgoing", "in", "incoming"],
                    "default": "both",
                    "description": "Traversal direction.",
                },
            },
            "required": ["topic_id"],
        },
    },
    {
        "name": "get_replacement",
        "description": (
            "Look up replacement topics for a deprecated or older-version topic via REPLACED_BY "
            "edges, othermeta['replaced-by'], or active higher-version counterparts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "Topic node_key, DITA topic id, or file_path.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "product": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional product scope filter.",
                },
                "version": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional version scope filter.",
                },
            },
            "required": ["topic"],
        },
    },
    {
        "name": "find_orphans",
        "description": "List DITA topics in the knowledge graph not included by any map.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "include_archived_maps": {
                    "type": "boolean",
                    "default": True,
                    "description": "Treat topics referenced only by archive-*.ditamap as non-orphans.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "suggest_placement",
        "description": (
            "Suggest ranked DITA map placement targets for a new topic and block near-duplicates."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "new_topic_path": {
                    "type": "string",
                    "description": "Path to the new DITA topic file.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "duplicate_threshold": {
                    "type": "number",
                    "default": 0.85,
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "description": "Similarity threshold above which duplicates are blocked.",
                },
                "top_k": {
                    "type": "integer",
                    "default": 2,
                    "minimum": 1,
                    "description": "Maximum number of ranked map suggestions to return.",
                },
            },
            "required": ["new_topic_path"],
        },
    },
    {
        "name": "apply_change",
        "description": (
            "Apply a validated documentation change safely to a DITA repository. "
            "Requires explicit human approval (approval=True)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "change": {
                    "type": ["string", "object"],
                    "description": "Change YAML/JSON file path, inline YAML/JSON string, or change dict.",
                },
                "repo_path": {
                    "type": "string",
                    "default": ".",
                    "description": "Path to the DITA repository directory.",
                },
                "db_path": {
                    "type": ["string", "null"],
                    "default": None,
                    "description": "Optional path to the SQLite graph database.",
                },
                "approval": {
                    "type": "boolean",
                    "default": False,
                    "description": "Explicit human approval flag; must be true to apply changes.",
                },
                "dry_run": {
                    "type": "boolean",
                    "default": False,
                    "description": "Preview edits without modifying files or git.",
                },
                "create_pr": {
                    "type": "boolean",
                    "default": True,
                    "description": "Create git branch/commit batches (max 50 files per PR).",
                },
                "approve_conref_sources": {
                    "type": "boolean",
                    "default": False,
                    "description": "Allow updating flagged conref source topics once.",
                },
                "is_jira": {
                    "type": "boolean",
                    "default": False,
                    "description": "Parse change input as a Jira ticket payload.",
                },
            },
            "required": ["change", "approval"],
        },
    },
]

AUTHORING_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    *_LEGACY_TOOL_DEFINITIONS,
    *_NEW_AUTHORING_TOOL_DEFINITIONS,
]

TOOL_DEFINITIONS: list[dict[str, Any]] = AUTHORING_TOOL_DEFINITIONS

_READER_TOOL_NAMES: frozenset[str] = frozenset(t["name"] for t in READER_TOOL_DEFINITIONS)
_ALL_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    *READER_TOOL_DEFINITIONS,
    *AUTHORING_TOOL_DEFINITIONS,
]

_TOOL_REGISTRY: dict[str, Any] = {
    "search_docs": search_docs,
    "get_section": get_section,
    "propose_change": propose_change,
    "preview_impact": preview_impact,
    "draft_topic": draft_topic,
    "validate": validate,
    "find_impacted_topics": find_impacted_topics,
    "get_topic_graph": get_topic_graph,
    "get_replacement": get_replacement,
    "find_orphans": find_orphans,
    "suggest_placement": suggest_placement,
    "apply_change": apply_change,
}

_TOOL_SCHEMAS_BY_NAME: dict[str, dict[str, Any]] = {
    tool["name"]: tool["inputSchema"] for tool in _ALL_TOOL_DEFINITIONS
}


_ARG_ALIASES: dict[str, dict[str, str]] = {
    "find_impacted_topics": {"change_file": "change"},
    "preview_impact": {"change_file": "change"},
    "propose_change": {"change_file": "change"},
    "apply_change": {"change_file": "change"},
    "get_topic_graph": {"topic": "topic_id"},
}


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Dispatch an MCP tool call by name with validated keyword arguments."""
    fn = _TOOL_REGISTRY.get(name)
    if fn is None:
        raise ValueError(f"Unknown tool: '{name}'")

    raw_args = dict(arguments) if arguments is not None else {}
    aliases = _ARG_ALIASES.get(name, {})
    args: dict[str, Any] = {}
    for k, v in raw_args.items():
        canonical = aliases.get(k, k)
        if canonical in args and k in aliases:
            continue
        args[canonical] = v

    schema = _TOOL_SCHEMAS_BY_NAME[name]
    allowed_keys = set(schema.get("properties", {}).keys())
    unknown_keys = sorted(k for k in args if k not in allowed_keys)
    if unknown_keys:
        raise ValueError(f"Unknown argument(s) for '{name}': {', '.join(unknown_keys)}")

    missing_required = [
        req
        for req in schema.get("required", [])
        if (req not in args or args[req] is None) and not (name == "apply_change" and req == "approval")
    ]
    if missing_required:
        raise ValueError(
            f"Missing required argument(s) for '{name}': {', '.join(missing_required)}"
        )
    if name == "apply_change" and args.get("approval") is None:
        args["approval"] = False

    return fn(**args)
