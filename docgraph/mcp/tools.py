"""MCP tool implementations and JSON Schema definitions for DocGraph."""

from __future__ import annotations

from pathlib import Path
import posixpath
import re
import tempfile
from typing import Any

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
from docgraph.placement import ApprovalRequiredError
from docgraph.placement import find_orphans as placement_find_orphans
from docgraph.placement import suggest_placement as placement_suggest_placement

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


TOOL_DEFINITIONS: list[dict[str, Any]] = [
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

_TOOL_REGISTRY: dict[str, Any] = {
    "find_impacted_topics": find_impacted_topics,
    "get_topic_graph": get_topic_graph,
    "get_replacement": get_replacement,
    "find_orphans": find_orphans,
    "suggest_placement": suggest_placement,
    "apply_change": apply_change,
}

_TOOL_SCHEMAS_BY_NAME: dict[str, dict[str, Any]] = {
    tool["name"]: tool["inputSchema"] for tool in TOOL_DEFINITIONS
}


_ARG_ALIASES: dict[str, dict[str, str]] = {
    "find_impacted_topics": {"change_file": "change"},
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
