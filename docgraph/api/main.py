"""FastAPI backend for DocGraph Dashboard and API."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_default_policy
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
import httpx
from lxml import etree
import yaml

from docgraph.agent import (
    DocGraphAgent,
    LLMConfig,
    load_llm_config,
    parse_llm_config_dict,
    save_llm_config,
    test_llm_connection,
)
from docgraph.auth import (
    WorkflowStatus,
    create_or_update_workflow,
    get_approval_chain,
    load_rbac_config,
    submit_approval,
    submit_rejection,
)
from docgraph.autofix import (
    fix_broken_link,
    fix_empty_topics,
    fix_heading_hierarchy,
    list_autofix_history,
    normalize_whitespace,
)
from docgraph.bot import create_bot_router, load_bot_config
from docgraph.collab import (
    acquire_lock,
    add_comment,
    get_presence,
    is_locked,
    list_comments,
    release_lock,
    resolve_comment,
    set_presence,
)
from docgraph.diff import (
    RendererNotAvailable,
    approve_diff,
    compare_images,
    format_viewport,
    get_baseline,
    list_baselines,
    list_diff_results,
    record_diff_result,
    render_html_to_png,
    save_baseline,
)
from docgraph.ditaval import (
    DitavalParseError,
    DitavalStore,
    evaluate_health_for_profile,
    filter_impact,
    parse_ditaval,
    validate_taxonomy,
)
from docgraph.editor import apply_change
from docgraph.federation import (
    FederationRegistry,
    MultiRepoPRPlan,
    execute_multi_repo_pr_step,
    load_repos_config,
    plan_multi_repo_pr,
)
from docgraph.graph.store import GraphStore
from docgraph.guardrails import (
    extract_rules_from_styleguide_text,
    load_guardrail_audit,
    load_guardrail_rules,
    save_guardrail_rules,
    scan_repo_guardrails,
)
from docgraph.i18n import (
    export_xliff_list,
    get_translation_impact,
    get_translation_status,
    record_translation_impact,
    sync_xliff_translations,
)
from docgraph.indexer.indexer import RepoIndexer, index_repo
from docgraph.impact import analyze_impact
from docgraph.intent import IntentValidationError, parse_change_dict, parse_change_yaml
from docgraph.mcp import find_orphans as mcp_find_orphans
from docgraph.mcp import get_topic_graph
from docgraph.placement import compute_text_similarity, insert_topicref, suggest_placement
from docgraph.placement.models import ApprovalRequiredError
from docgraph.publish import (
    BuildReportStore,
    build_impacted_maps,
    format_build_summary,
    load_dita_ot_config,
    run_dita_ot_build,
)
from docgraph.rag import answer as rag_answer
from docgraph.rag import build_index as build_rag_index
from docgraph.rag import retrieve as rag_retrieve
from docgraph.refactor import (
    InvalidSplitPlanError,
    MergeBlockedError,
    merge_topics,
    split_topic,
)
from docgraph.review import (
    analyze_repo_readability,
    find_review_duplicates,
    find_stale_topics,
    suggest_fixes,
)
from docgraph.review.duplicates import iter_length_bucketed_candidates
from docgraph.semantic import (
    EmbeddingsConfig,
    find_semantic_duplicates,
    load_embeddings_config,
    reindex_embeddings,
    suggest_placement_semantic,
)
from docgraph.txn import atomic_ingest, create_snapshot, restore_snapshot
from docgraph.validator import IssueCode, validate_repo

_BROKEN_LINK_CODES = {
    IssueCode.BROKEN_XREF,
    IssueCode.MISSING_CONREF_ID,
    IssueCode.UNDEFINED_KEYREF,
    IssueCode.INVALID_XML,
    IssueCode.DEPRECATED_IN_ACTIVE_MAP,
}


def _resolve_repo_and_db(
    repo_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> tuple[Path, Path]:
    """Resolve default repo_path and db_path."""
    if repo_path is None:
        env_repo = os.environ.get("DOCGRAPH_REPO")
        if env_repo:
            repo = Path(env_repo)
        else:
            cwd_db = Path(".") / ".docgraph" / "docgraph.db"
            demo_repo = Path("examples") / "nimbusx-demo"
            demo_db = demo_repo / ".docgraph" / "docgraph.db"
            if not cwd_db.exists() and demo_db.exists():
                repo = demo_repo
            else:
                repo = Path(".")
    else:
        repo = Path(repo_path)

    db = Path(db_path) if db_path is not None else repo / ".docgraph" / "docgraph.db"
    return repo, db


def _parse_intent_from_payload(payload: dict[str, Any]) -> Any:
    """Parse ChangeIntent from a JSON dict containing change_yaml or change."""
    yaml_text = payload.get("change_yaml") if payload.get("change_yaml") is not None else payload.get("yaml")
    if yaml_text is not None:
        return parse_change_yaml(str(yaml_text))
    if "change" in payload and isinstance(payload["change"], dict):
        return parse_change_dict(payload["change"])
    raise HTTPException(
        status_code=400,
        detail="Request body must include 'change_yaml' (string) or 'change' (object).",
    )


async def _extract_intent_from_request(request: Request) -> Any:
    """Extract ChangeIntent from JSON or raw YAML/text request body."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type or not content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                return _parse_intent_from_payload(body)
        except HTTPException:
            raise
        except Exception:
            pass

    raw_bytes = await request.body()
    raw_text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="Empty request body.")
    return parse_change_yaml(raw_text)


def _ensure_activity_table(conn: sqlite3.Connection) -> None:
    """Create the activity_log table if it does not exist."""
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS activity_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                action TEXT NOT NULL,
                change_id TEXT DEFAULT '',
                actor TEXT DEFAULT 'human',
                approved INTEGER NOT NULL DEFAULT 1,
                ai_suggestion TEXT DEFAULT '',
                human_override TEXT DEFAULT '',
                details_json TEXT DEFAULT '{}'
            )
            """
        )


def _record_activity(
    db_path: Path,
    *,
    action: str,
    change_id: str = "",
    actor: str = "human",
    approved: bool = True,
    ai_suggestion: str = "",
    human_override: str = "",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist an activity log entry in SQLite and return it."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    details_str = json.dumps(details or {})
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_activity_table(conn)
        with conn:
            cur = conn.execute(
                """
                INSERT INTO activity_log (
                    timestamp, action, change_id, actor, approved,
                    ai_suggestion, human_override, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, action, change_id, actor, 1 if approved else 0, ai_suggestion, human_override, details_str),
            )
            entry_id = cur.lastrowid
        return {
            "id": entry_id,
            "timestamp": ts,
            "action": action,
            "change_id": change_id,
            "actor": actor,
            "approved": approved,
            "ai_suggestion": ai_suggestion,
            "human_override": human_override,
            "details": details or {},
        }
    finally:
        conn.close()


def _list_activities(db_path: Path, limit: int = 200) -> list[dict[str, Any]]:
    """Return recorded activity log entries ordered newest first."""
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_activity_table(conn)
        rows = conn.execute(
            "SELECT * FROM activity_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            try:
                details = json.loads(d.pop("details_json", "{}") or "{}")
            except json.JSONDecodeError:
                details = {}
            d["approved"] = bool(d.get("approved", 0))
            d["details"] = details
            results.append(d)
        return results
    finally:
        conn.close()


_DEFAULT_LLM_SETTINGS: dict[str, Any] = {
    "provider": "ollama",
    "base_url": "http://localhost:11434/v1",
    "model": "llama3.1",
    "temperature": 0.1,
    "api_key": "",
}


def create_app(
    repo_path: Path | str | None = None,
    db_path: Path | str | None = None,
    *,
    federation_config_path: Path | str | None = None,
) -> FastAPI:
    """Create and configure the DocGraph FastAPI application."""
    resolved_repo, resolved_db = _resolve_repo_and_db(repo_path, db_path)

    app = FastAPI(
        title="DocGraph API",
        version="0.1.0",
        description="Graph-native DITA documentation impact & governance API",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    impact_cache: dict[str, dict[str, Any]] = {}
    federation_plans: dict[str, MultiRepoPRPlan] = {}
    app.state.federation_config_path = federation_config_path
    app.state.federation_registry = None
    app.state.federation_executor = None

    def _resolve_federation_config_path() -> Path | None:
        injected = getattr(app.state, "federation_config_path", None)
        if injected is not None and str(injected).strip():
            return Path(str(injected))
        env_cfg = os.environ.get("DOCGRAPH_REPOS_CONFIG", "").strip()
        if env_cfg:
            return Path(env_cfg)
        for candidate in (
            resolved_repo / "config" / "repos.yaml",
            resolved_repo / "repos.yaml",
            Path("config") / "repos.yaml",
            Path("examples") / "federation-demo" / "repos.yaml",
        ):
            if candidate.exists() and candidate.is_file():
                return candidate
        return None

    def _get_federation_registry() -> FederationRegistry:
        injected_reg = getattr(app.state, "federation_registry", None)
        if isinstance(injected_reg, FederationRegistry):
            return injected_reg
        cfg_path = _resolve_federation_config_path()
        if cfg_path is not None:
            repos = load_repos_config(cfg_path, repo_root=resolved_repo)
            # If default config/repos.yaml points to non-existent sibling dirs and no explicit
            # override was set, fall back to examples/federation-demo/repos.yaml if available.
            if (
                getattr(app.state, "federation_config_path", None) is None
                and not os.environ.get("DOCGRAPH_REPOS_CONFIG", "").strip()
                and repos
                and not any(r.resolved_path().exists() for r in repos)
            ):
                demo_cfg = Path("examples") / "federation-demo" / "repos.yaml"
                if demo_cfg.exists() and demo_cfg.is_file():
                    cfg_path = demo_cfg
                    repos = load_repos_config(cfg_path, repo_root=resolved_repo)
            return FederationRegistry(repos, config_path=cfg_path, repo_root=resolved_repo)
        return FederationRegistry([], repo_root=resolved_repo)

    def _get_store() -> GraphStore:
        return GraphStore(resolved_db)

    def _has_translation_tracking() -> bool:
        if (resolved_repo / "translations").is_dir():
            return True
        if not resolved_db.exists():
            return False
        conn = sqlite3.connect(str(resolved_db))
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='translation_status'"
            ).fetchone()
            if not row:
                return False
            cnt = conn.execute("SELECT COUNT(*) FROM translation_status").fetchone()
            return bool(cnt and cnt[0] > 0)
        except Exception:
            return False
        finally:
            conn.close()

    def _snapshot_translation_files(extra_paths: list[str] | None = None) -> dict[str, bytes]:
        if not _has_translation_tracking():
            return {}
        status_data = get_translation_status(resolved_repo, resolved_db, sync=True)
        tracked_paths = {
            str(u.get("file_path") or "").strip().replace("\\", "/").lstrip("./")
            for u in status_data.get("units", [])
            if u.get("file_path")
        }
        for ep in extra_paths or []:
            norm = str(ep or "").strip().replace("\\", "/").lstrip("./")
            if norm:
                tracked_paths.add(norm)
        snapshots: dict[str, bytes] = {}
        for rel in tracked_paths:
            full = resolved_repo / rel
            if full.is_file():
                try:
                    snapshots[rel] = full.read_bytes()
                except OSError:
                    pass
        return snapshots

    def _run_translation_impact_hook(
        change_id: str,
        before_snapshots: dict[str, bytes],
        modified_files: list[str] | None = None,
        deleted_files: list[str] | None = None,
    ) -> dict[str, Any] | None:
        if not before_snapshots and not _has_translation_tracking():
            return None
        candidate_paths = set(before_snapshots.keys())
        for p in (modified_files or []) + (deleted_files or []):
            norm = str(p or "").strip().replace("\\", "/").lstrip("./")
            if norm:
                candidate_paths.add(norm)
        pairs: list[tuple[str, bytes, bytes]] = []
        for rel in sorted(candidate_paths):
            full = resolved_repo / rel
            after_bytes = full.read_bytes() if full.is_file() else b""
            before_bytes = before_snapshots.get(rel, b"")
            if before_bytes != after_bytes and (before_bytes or after_bytes):
                pairs.append((rel, before_bytes, after_bytes))
        if not pairs:
            return None
        imp_report = record_translation_impact(
            change_id=change_id,
            repo_path=resolved_repo,
            db_path=resolved_db,
            before_after_files=pairs,
            write_report=True,
        )
        return imp_report.to_dict()

    @app.get("/api/topics")
    def list_topics(
        product: str | None = Query(default=None),
        version: str | None = Query(default=None),
        status: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=2000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        store = _get_store()
        try:
            all_topics = store.get_topics(
                product=product or None,
                version=version or None,
                status=status or None,
            )
            total = len(all_topics)
            sliced = [
                {**t, "key": t.get("key") or t.get("node_key", "")}
                for t in all_topics[offset : offset + limit]
            ]
            return {"total": total, "topics": sliced}
        finally:
            store.close()

    @app.get("/api/graph")
    def get_graph(
        topic_id: str | None = Query(default=None),
        hops: int = Query(default=2, ge=0, le=10),
        direction: str = Query(default="both"),
        product: str | None = Query(default=None),
        version: str | None = Query(default=None),
        status: str | None = Query(default=None),
        edge_type: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        if topic_id and topic_id.strip():
            result = get_topic_graph(
                topic_id.strip(),
                repo_path=resolved_repo,
                db_path=resolved_db,
                hops=hops,
                direction=direction,
            )
            if edge_type and edge_type.strip():
                allowed_types = {et.strip() for et in edge_type.split(",") if et.strip()}
                result["edges"] = [e for e in result.get("edges", []) if e.get("edge_type") in allowed_types]
            return result

        store = _get_store()
        try:
            topics = store.get_topics(
                product=product or None,
                version=version or None,
                status=status or None,
            )
            maps = (
                store.get_maps(
                    product=product or None,
                    version=version or None,
                )
                if not status
                else []
            )

            all_nodes: list[dict[str, Any]] = []
            for t in topics:
                nk = t.get("node_key") or t.get("key", "")
                all_nodes.append({"node_type": "topic", "key": nk, **t})
            for m in maps:
                nk = m.get("node_key") or m.get("key", "")
                all_nodes.append({"node_type": "map", "key": nk, **m})

            total_nodes = len(all_nodes)
            paged_nodes = all_nodes[offset : offset + limit]
            node_keys = {n["node_key"] for n in paged_nodes if "node_key" in n}

            allowed_types = {et.strip() for et in edge_type.split(",") if et.strip()} if edge_type else set()
            if len(allowed_types) == 1:
                all_edges = store.get_edges(edge_type=next(iter(allowed_types)))
            else:
                all_edges = store.get_edges(edge_type=None)
                if allowed_types:
                    all_edges = [e for e in all_edges if e.get("edge_type") in allowed_types]
            edges = [
                e
                for e in all_edges
                if e.get("source") in node_keys and e.get("target") in node_keys
            ]

            return {
                "start_keys": [],
                "visited_keys": sorted(node_keys),
                "total_nodes": total_nodes,
                "limit": limit,
                "offset": offset,
                "nodes": paged_nodes,
                "edges": edges,
            }
        finally:
            store.close()

    @app.post("/api/impact")
    async def post_impact(
        request: Request,
        ditaval_profile_id: int | None = Query(default=None),
    ) -> JSONResponse:
        try:
            intent = await _extract_intent_from_request(request)
        except IntentValidationError as exc:
            return JSONResponse(
                status_code=400,
                content={
                    "detail": str(exc),
                    "questions": getattr(exc, "questions", []),
                },
            )

        store = _get_store()
        try:
            report = analyze_impact(store, intent, repo_path=resolved_repo)
            if ditaval_profile_id is not None:
                profile = DitavalStore(resolved_db).get_profile(ditaval_profile_id)
                if profile is None:
                    raise HTTPException(
                        status_code=404,
                        detail=f"DITAVAL profile {ditaval_profile_id} not found.",
                    )
                filtered = filter_impact(report, profile, repo_path=resolved_repo)
                payload = {
                    **filtered.to_dict(),
                    "change_id": report.change_id,
                    "change_type": report.change_type,
                    "product": report.product,
                    "version": report.version,
                }
                return JSONResponse(status_code=200, content=payload)

            data = report.to_dict()
            impact_cache[intent.change_id] = data
            return JSONResponse(status_code=200, content=data)
        finally:
            store.close()

    @app.get("/api/impact")
    def get_impact(change_id: str | None = Query(default=None)) -> dict[str, Any]:
        if change_id is None or not change_id.strip():
            return {
                "changes": list(impact_cache.values()),
                "change_ids": list(impact_cache.keys()),
            }

        cid = change_id.strip()
        if cid in impact_cache:
            return impact_cache[cid]

        search_dirs = [resolved_repo, Path("examples")]
        for base in search_dirs:
            if not base.exists():
                continue
            for yaml_file in base.rglob("*.y*ml"):
                try:
                    intent = parse_change_yaml(yaml_file.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if intent.change_id == cid:
                    store = _get_store()
                    try:
                        report = analyze_impact(store, intent, repo_path=resolved_repo)
                        data = report.to_dict()
                        impact_cache[cid] = data
                        return data
                    finally:
                        store.close()

        raise HTTPException(status_code=404, detail=f"Change '{cid}' not found.")

    @app.post("/api/apply")
    async def post_apply(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        if payload.get("approval") is not True:
            return JSONResponse(
                status_code=403,
                content={"detail": "Human approval required (approval=true)"},
            )

        try:
            intent = _parse_intent_from_payload(payload)
        except IntentValidationError as exc:
            return JSONResponse(
                status_code=400,
                content={
                    "detail": str(exc),
                    "questions": getattr(exc, "questions", []),
                },
            )

        dry_run = bool(payload.get("dry_run", False))
        create_pr = bool(payload.get("create_pr", True))
        approve_conref_sources = bool(payload.get("approve_conref_sources", False))
        approved_files = payload.get("approved_files")
        rejected_files = payload.get("rejected_files")

        store = _get_store()
        try:
            report = analyze_impact(store, intent, repo_path=resolved_repo)
        finally:
            store.close()

        before_snapshots = (
            _snapshot_translation_files(
                [str(t.file_path) for t in getattr(report, "impacted_topics", []) if getattr(t, "file_path", "")]
            )
            if not dry_run
            else {}
        )

        result = apply_change(
            resolved_repo,
            intent,
            report,
            dry_run=dry_run,
            create_pr=create_pr,
            approve_conref_sources=approve_conref_sources,
            approved_files=approved_files,
            rejected_files=rejected_files,
        )
        result_dict = result.to_dict()
        if not dry_run:
            trans_impact = _run_translation_impact_hook(
                intent.change_id,
                before_snapshots,
                modified_files=result_dict.get("modified_files", []),
            )
            if trans_impact is not None:
                result_dict["translation_impact"] = trans_impact
            try:
                chain_info = get_approval_chain(resolved_db, change_id=intent.change_id, repo_path=resolved_repo)
                if chain_info.get("workflow") is not None:
                    create_or_update_workflow(
                        resolved_db,
                        intent.change_id,
                        action_type=intent.change_type,
                        file_count=int(result_dict.get("counts", {}).get("total_files_changed", 0)),
                        status=WorkflowStatus.APPLIED.value,
                    )
            except Exception:
                pass
            _record_activity(
                resolved_db,
                action="apply_change",
                change_id=intent.change_id,
                actor=str(payload.get("actor", "human")),
                approved=True,
                ai_suggestion=f"{intent.change_type} ({report.total_impacted} impacted)",
                human_override=str(payload.get("human_override", "") or ""),
                details={
                    "dry_run": dry_run,
                    "prs": [p.get("branch_name") for p in result_dict.get("prs", [])],
                    "counts": result_dict.get("counts", {}),
                },
            )
        return JSONResponse(status_code=200, content=result_dict)

    @app.get("/api/health")
    def get_health(include_duplicates: bool = Query(default=True)) -> dict[str, Any]:
        orphans_res = mcp_find_orphans(
            repo_path=resolved_repo,
            db_path=resolved_db,
        )
        orphans = orphans_res.get("orphans", [])

        store = _get_store()
        try:
            val_report = validate_repo(resolved_repo, store=store)
            broken_links = [
                issue.model_dump(mode="json")
                for issue in val_report.issues
                if issue.code in _BROKEN_LINK_CODES
            ]

            duplicates: list[dict[str, Any]] = []
            if include_duplicates:
                topics = store.get_topics()
                prep = [
                    (
                        t.get("node_key") or t.get("key"),
                        f"{t.get('title', '')} {t.get('shortdesc', '')}".strip().lower(),
                    )
                    for t in topics
                ]
                prep = [(k, txt) for k, txt in prep if txt]
                prep_texts = [txt for _, txt in prep]
                for i, j in iter_length_bucketed_candidates(prep_texts, min_len_ratio=0.5):
                    k1, text1 = prep[i]
                    k2, text2 = prep[j]
                    sim = compute_text_similarity(text1, text2)
                    if sim > 0.85:
                        duplicates.append(
                            {
                                "topic_a": k1,
                                "topic_b": k2,
                                "similarity": round(sim, 4),
                            }
                        )

            all_keys = store.get_keys()
            keyref_edges = store.get_edges(edge_type="KEYREFS")
            referenced_keys: set[str] = set()
            for edge in keyref_edges:
                target = edge.get("target") or edge.get("target_key") or ""
                if target:
                    referenced_keys.add(target)
                meta = edge.get("metadata") or {}
                if isinstance(meta, dict):
                    kn = meta.get("key_name") or meta.get("keyname")
                    if kn:
                        referenced_keys.add(str(kn))

            unused_keys = [
                k
                for k in all_keys
                if (k.get("key_name") or k.get("keyname")) not in referenced_keys
                and f"key:{k.get('key_name') or k.get('keyname')}" not in referenced_keys
            ]

            return {
                "orphans": orphans,
                "broken_links": broken_links,
                "duplicates": duplicates,
                "unused_keys": unused_keys,
                "counts": {
                    "orphans": len(orphans),
                    "broken_links": len(broken_links),
                    "duplicates": len(duplicates),
                    "unused_keys": len(unused_keys),
                },
            }
        finally:
            store.close()

    @app.post("/api/health")
    async def post_health(
        request: Request,
        ditaval_profile_id: int | None = Query(default=None),
    ) -> dict[str, Any]:
        eff_profile_id = ditaval_profile_id
        if eff_profile_id is None:
            try:
                body = await request.json()
                if isinstance(body, dict) and body.get("ditaval_profile_id") is not None:
                    eff_profile_id = int(body["ditaval_profile_id"])
            except Exception:
                pass

        profile = None
        if eff_profile_id is not None:
            profile = DitavalStore(resolved_db).get_profile(eff_profile_id)
            if profile is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"DITAVAL profile {eff_profile_id} not found.",
                )

        store = _get_store()
        try:
            return evaluate_health_for_profile(resolved_repo, store, profile)
        finally:
            store.close()

    @app.get("/api/duplicates")
    def get_duplicates(
        mode: str = Query(default="semantic"),
        threshold: float = Query(default=0.85, ge=0.0, le=1.0),
    ) -> dict[str, Any]:
        store = _get_store()
        try:
            res = find_semantic_duplicates(
                store,
                threshold=threshold,
                repo_path=resolved_repo,
                mode=mode,
            )
            return res.to_dict()
        finally:
            store.close()

    @app.post("/api/embed/reindex")
    def post_embed_reindex() -> dict[str, Any]:
        store = _get_store()
        try:
            res = reindex_embeddings(store, repo_path=resolved_repo)
            return res.to_dict()
        finally:
            store.close()

    @app.get("/api/placement")
    def get_placement(
        new_topic: str = Query(...),
        mode: str = Query(default="lexical"),
    ) -> dict[str, Any]:
        store = _get_store()
        try:
            if str(mode or "lexical").strip().lower() == "semantic":
                return suggest_placement_semantic(
                    store,
                    new_topic,
                    repo_path=resolved_repo,
                )
            proposal = suggest_placement(store, new_topic, repo_path=resolved_repo)
            return proposal.to_dict()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            store.close()

    @app.post("/api/placement/upload")
    async def post_placement_upload(
        request: Request,
        mode: str = Query(default="lexical"),
    ) -> dict[str, Any]:
        content_type = (request.headers.get("content-type") or "").lower()
        filename = "uploaded-topic.dita"
        raw_bytes: bytes = b""

        if "multipart/form-data" in content_type:
            raw_ct = request.headers.get("content-type") or ""
            raw_body = await request.body()
            msg = BytesParser(policy=email_default_policy).parsebytes(
                f"Content-Type: {raw_ct}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + raw_body
            )
            found_part = None
            for part in msg.iter_parts():
                if part.get_param("name", header="content-disposition") == "file":
                    found_part = part
                    break
            if found_part is None:
                raise HTTPException(status_code=400, detail="Missing 'file' upload in multipart form.")
            filename = found_part.get_filename() or filename
            payload_bytes = found_part.get_payload(decode=True)
            if payload_bytes is None:
                text_payload = found_part.get_content()
                raw_bytes = text_payload.encode("utf-8") if isinstance(text_payload, str) else bytes(text_payload)
            else:
                raw_bytes = payload_bytes
        else:
            try:
                body = await request.json()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid request body: {exc}") from exc
            if not isinstance(body, dict) or "content" not in body:
                raise HTTPException(status_code=400, detail="JSON body must include 'filename' and 'content'.")
            filename = str(body.get("filename") or filename)
            raw_bytes = str(body.get("content") or "").encode("utf-8")

        safe_name = Path(filename).name.strip() or "uploaded-topic.dita"
        if not safe_name.endswith((".dita", ".xml")):
            safe_name = f"{safe_name}.dita"

        staging_dir = resolved_repo / ".docgraph" / "staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        target_path = staging_dir / safe_name
        target_path.write_bytes(raw_bytes)

        store = _get_store()
        try:
            if str(mode or "lexical").strip().lower() == "semantic":
                return suggest_placement_semantic(
                    store,
                    target_path,
                    repo_path=resolved_repo,
                )
            proposal = suggest_placement(store, target_path, repo_path=resolved_repo)
            return proposal.to_dict()
        finally:
            store.close()

    @app.post("/api/placement/insert")
    async def post_placement_insert(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        if payload.get("approval") is not True:
            return JSONResponse(
                status_code=403,
                content={"detail": "Human approval required (approval=true)"},
            )

        new_topic = str(payload.get("new_topic") or payload.get("new_topic_path") or "").strip()
        map_file = str(payload.get("map_file") or payload.get("map_file_path") or "").strip()
        insert_after = str(payload.get("insert_after") or "").strip() or None

        if not new_topic or not map_file:
            raise HTTPException(status_code=400, detail="'new_topic' and 'map_file' are required.")

        try:
            res = insert_topicref(
                resolved_repo,
                new_topic,
                map_file,
                insert_after=insert_after,
                approved=True,
            )
        except ApprovalRequiredError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        res_dict = res.model_dump(mode="json")
        res_dict["map_file"] = res.map_file_path

        _record_activity(
            resolved_db,
            action="insert_topicref",
            change_id=str(payload.get("change_id") or ""),
            actor=str(payload.get("actor") or "human"),
            approved=True,
            ai_suggestion=f"Insert {res.topic_file_path} into {res.map_file_path}"
            + (f" after {res.insert_after_file}" if res.insert_after_file else ""),
            human_override=str(payload.get("human_override") or ""),
            details=res_dict,
        )
        return JSONResponse(status_code=200, content=res_dict)

    @app.get("/api/activity")
    def get_activity(limit: int = Query(default=200, ge=1, le=1000)) -> dict[str, Any]:
        entries = _list_activities(resolved_db, limit=limit)
        return {"activities": entries, "total": len(entries)}

    @app.post("/api/activity")
    async def post_activity(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        entry = _record_activity(
            resolved_db,
            action=str(payload.get("action") or "manual_note"),
            change_id=str(payload.get("change_id") or ""),
            actor=str(payload.get("actor") or "human"),
            approved=bool(payload.get("approved", False)),
            ai_suggestion=str(payload.get("ai_suggestion") or ""),
            human_override=str(payload.get("human_override") or ""),
            details=payload.get("details") if isinstance(payload.get("details"), dict) else {},
        )
        return JSONResponse(status_code=201, content=entry)

    def _load_active_llm_config() -> LLMConfig:
        store = _get_store()
        try:
            raw = store.get_state("llm_settings")
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        return parse_llm_config_dict(parsed)
                except Exception:
                    pass
        finally:
            store.close()
        return load_llm_config()

    @app.get("/api/settings/llm")
    def get_llm_settings() -> dict[str, Any]:
        cfg = _load_active_llm_config()
        data = cfg.model_dump(mode="json")
        data["api_key"] = cfg.api_key or ""
        return data

    @app.post("/api/settings/llm")
    async def post_llm_settings(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        try:
            cfg = parse_llm_config_dict(payload)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid LLM settings: {exc}") from exc

        settings = cfg.model_dump(mode="json")
        settings["api_key"] = cfg.api_key or ""
        store = _get_store()
        try:
            store.set_state("llm_settings", json.dumps(settings))
        finally:
            store.close()
        save_llm_config(cfg, resolved_db.parent / "llm.yaml")
        return {"saved": True, "settings": settings}

    @app.post("/api/settings/llm/test")
    async def test_llm_settings(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        try:
            cfg = parse_llm_config_dict(payload) if payload else _load_active_llm_config()
        except Exception as exc:
            return {
                "ok": False,
                "provider": str(payload.get("provider") or ""),
                "base_url": str(payload.get("base_url") or ""),
                "message": f"Invalid LLM config: {exc}",
            }
        return test_llm_connection(cfg)

    def _resolve_embeddings_config_path(*, for_write: bool = False) -> Path:
        injected = getattr(app.state, "embeddings_config_path", None)
        if injected is not None and str(injected).strip():
            return Path(str(injected))
        repo_cfg = resolved_repo / "config" / "embeddings.yaml"
        if repo_cfg.is_file():
            return repo_cfg
        cwd_cfg = Path("config") / "embeddings.yaml"
        if not for_write:
            return cwd_cfg if cwd_cfg.is_file() else repo_cfg
        try:
            resolved_repo.resolve().relative_to(Path.cwd().resolve())
            repo_inside_cwd = True
        except ValueError:
            repo_inside_cwd = False
        if (resolved_repo / "config").is_dir():
            return repo_cfg
        if repo_inside_cwd and (cwd_cfg.exists() or Path("config").is_dir()):
            return cwd_cfg
        return repo_cfg

    def _load_active_embeddings_config() -> EmbeddingsConfig:
        cfg_path = _resolve_embeddings_config_path(for_write=False)
        if cfg_path.is_file():
            return load_embeddings_config(cfg_path)
        return load_embeddings_config()

    def _embeddings_public_dict(cfg: EmbeddingsConfig) -> dict[str, Any]:
        env_name = cfg.openai_api_key_env or "OPENAI_API_KEY"
        return {
            "provider": cfg.provider,
            "base_url": cfg.base_url,
            "model": cfg.model,
            "threshold": cfg.threshold,
            "timeout": cfg.timeout,
            "max_chunk_tokens": cfg.max_chunk_tokens,
            "openai_api_key_env": env_name,
            "api_key_configured": bool(os.environ.get(env_name, "").strip()),
        }

    def _parse_embeddings_payload(payload: dict[str, Any]) -> EmbeddingsConfig:
        sanitized = {k: v for k, v in payload.items() if k != "api_key"}
        return EmbeddingsConfig.model_validate(sanitized)

    @app.get("/api/settings/embeddings")
    def get_embeddings_settings() -> dict[str, Any]:
        cfg = _load_active_embeddings_config()
        return _embeddings_public_dict(cfg)

    @app.post("/api/settings/embeddings")
    async def post_embeddings_settings(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        try:
            cfg = _parse_embeddings_payload(payload)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid embeddings settings: {exc}") from exc

        yaml_data = {
            "provider": cfg.provider,
            "model": cfg.model,
            "base_url": cfg.base_url,
            "threshold": cfg.threshold,
            "timeout": cfg.timeout,
            "max_chunk_tokens": cfg.max_chunk_tokens,
            "openai_api_key_env": cfg.openai_api_key_env or "OPENAI_API_KEY",
        }
        target_path = _resolve_embeddings_config_path(for_write=True)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(yaml.safe_dump(yaml_data, sort_keys=False), encoding="utf-8")

        return {
            "saved": True,
            "settings": _embeddings_public_dict(cfg),
            "config_path": str(target_path),
        }

    @app.post("/api/settings/embeddings/test")
    async def test_embeddings_settings(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}

        try:
            cfg = _parse_embeddings_payload(payload) if payload else _load_active_embeddings_config()
        except Exception as exc:
            return {
                "ok": False,
                "provider": str(payload.get("provider") or ""),
                "base_url": str(payload.get("base_url") or ""),
                "model": str(payload.get("model") or ""),
                "message": f"Invalid embeddings config: {exc}",
            }

        timeout = min(float(cfg.timeout or 5.0), 5.0)
        base = (cfg.base_url or "").strip().rstrip("/")
        if not base:
            return {
                "ok": False,
                "provider": cfg.provider,
                "base_url": "",
                "model": cfg.model,
                "message": "Base URL is required to test embeddings connection.",
            }

        try:
            with httpx.Client(timeout=timeout) as client:
                if cfg.provider == "ollama":
                    ollama_base = base[:-3] if base.endswith("/v1") else base
                    tags_url = f"{ollama_base}/api/tags"
                    resp = client.get(tags_url)
                    if resp.status_code < 400:
                        return {
                            "ok": True,
                            "provider": cfg.provider,
                            "base_url": cfg.base_url,
                            "model": cfg.model,
                            "message": f"Connected ({resp.status_code}) to {tags_url}",
                        }
                    if resp.status_code in (404, 405):
                        emb_url = f"{ollama_base}/api/embeddings"
                        resp2 = client.post(
                            emb_url,
                            json={"model": cfg.model, "prompt": "ping"},
                        )
                        if resp2.status_code < 400:
                            return {
                                "ok": True,
                                "provider": cfg.provider,
                                "base_url": cfg.base_url,
                                "model": cfg.model,
                                "message": f"Connected ({resp2.status_code}) to {emb_url}",
                            }
                        return {
                            "ok": False,
                            "provider": cfg.provider,
                            "base_url": cfg.base_url,
                            "model": cfg.model,
                            "message": f"HTTP {resp2.status_code} from {emb_url}",
                        }
                    return {
                        "ok": False,
                        "provider": cfg.provider,
                        "base_url": cfg.base_url,
                        "model": cfg.model,
                        "message": f"HTTP {resp.status_code} from {tags_url}",
                    }

                headers: dict[str, str] = {}
                if cfg.provider == "openai":
                    env_name = cfg.openai_api_key_env or "OPENAI_API_KEY"
                    api_key = os.environ.get(env_name, "").strip()
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"

                probe_url = base if base.endswith("/models") else f"{base}/models"
                resp = client.get(probe_url, headers=headers)
                if resp.status_code == 404 and not base.endswith("/v1") and not base.endswith("/models"):
                    probe_url = f"{base}/v1/models"
                    resp = client.get(probe_url, headers=headers)

                if resp.status_code < 400:
                    return {
                        "ok": True,
                        "provider": cfg.provider,
                        "base_url": cfg.base_url,
                        "model": cfg.model,
                        "message": f"Connected ({resp.status_code}) to {probe_url}",
                    }
                if resp.status_code in (401, 403) and cfg.provider == "openai":
                    env_name = cfg.openai_api_key_env or "OPENAI_API_KEY"
                    return {
                        "ok": False,
                        "provider": cfg.provider,
                        "base_url": cfg.base_url,
                        "model": cfg.model,
                        "message": f"Unauthorized (HTTP {resp.status_code}) - set {env_name} environment variable",
                    }
                return {
                    "ok": False,
                    "provider": cfg.provider,
                    "base_url": cfg.base_url,
                    "model": cfg.model,
                    "message": f"HTTP {resp.status_code} from {probe_url}",
                }
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError, OSError, httpx.HTTPError) as exc:
            hint = (
                f" Start Ollama and run 'ollama pull {cfg.model}'."
                if cfg.provider == "ollama"
                else ""
            )
            return {
                "ok": False,
                "provider": cfg.provider,
                "base_url": cfg.base_url,
                "model": cfg.model,
                "message": f"Embeddings provider '{cfg.provider}' not reachable at {cfg.base_url}: {exc}.{hint}".strip(),
            }

    @app.post("/api/agent/propose")
    async def agent_propose(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        if "jira" in payload and isinstance(payload["jira"], dict):
            user_input: str | dict[str, Any] = payload["jira"]
        elif "prompt" in payload:
            user_input = str(payload.get("prompt") or "")
        elif "fields" in payload or "key" in payload:
            user_input = payload
        else:
            user_input = str(payload.get("input") or "")

        cfg = _load_active_llm_config()
        agent = DocGraphAgent(repo_path=resolved_repo, db_path=resolved_db, llm_config=cfg)
        proposal = agent.propose_change(user_input)
        return proposal.model_dump(mode="json")

    @app.post("/api/agent/classify")
    async def agent_classify(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        topic_type = str(payload.get("topic_type") or "")
        element_tag = str(payload.get("element_tag") or "")
        surrounding_text = str(payload.get("surrounding_text") or "")
        intent_summary = str(payload.get("intent_summary") or "")

        cfg = _load_active_llm_config()
        agent = DocGraphAgent(repo_path=resolved_repo, db_path=resolved_db, llm_config=cfg)
        result = agent.classify_edge_case(
            topic_type=topic_type,
            element_tag=element_tag,
            surrounding_text=surrounding_text,
            intent_summary=intent_summary,
        )
        return result.model_dump(mode="json")

    @app.get("/api/changes/presets")
    def list_change_presets() -> dict[str, Any]:
        presets: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        for base in [resolved_repo, Path("examples")]:
            if not base.exists():
                continue
            for yaml_file in sorted(base.glob("*.y*ml")):
                try:
                    text = yaml_file.read_text(encoding="utf-8")
                    intent = parse_change_yaml(text)
                    if intent.change_id in seen_ids:
                        continue
                    seen_ids.add(intent.change_id)
                    presets.append(
                        {
                            "change_id": intent.change_id,
                            "type": intent.change_type,
                            "filename": yaml_file.name,
                            "yaml": text,
                        }
                    )
                except Exception:
                    continue
        return {"presets": presets}

    def _authorize_refactor(payload: dict[str, Any], request: Request) -> JSONResponse | None:
        if payload.get("approval") is not True:
            return JSONResponse(
                status_code=403,
                content={"detail": "Human approval required (approval=true)"},
            )
        role = str(
            payload.get("role") or request.headers.get("x-docgraph-role") or "lead"
        ).strip().lower()
        if role not in {"lead", "admin"}:
            return JSONResponse(
                status_code=403,
                content={"detail": "Lead approval required for split/merge"},
            )
        return None

    @app.post("/api/split")
    async def post_split(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        auth_err = _authorize_refactor(payload, request)
        if auth_err is not None:
            return auth_err

        raw_plan = payload.get("plan")
        if raw_plan is None:
            raw_plan = payload.get("plan_yaml") if payload.get("plan_yaml") is not None else payload.get("yaml")
        if raw_plan is None and any(
            k in payload for k in ("targets", "new_topics", "source_topic")
        ):
            raw_plan = payload
        if raw_plan is None:
            raise HTTPException(
                status_code=400,
                detail="Request body must include 'plan' (object or YAML) or 'plan_yaml'.",
            )

        dry_run = bool(payload.get("dry_run", False))
        create_pr = bool(payload.get("create_pr", True))
        source_topic = payload.get("source_topic")
        source_override = str(source_topic).strip() if isinstance(source_topic, str) and source_topic.strip() else None

        before_snapshots = (
            _snapshot_translation_files([source_override] if source_override else [])
            if not dry_run
            else {}
        )

        try:
            result = split_topic(
                resolved_repo,
                raw_plan,
                source_topic=source_override,
                dry_run=dry_run,
                approved=True,
                create_pr=create_pr,
            )
        except ApprovalRequiredError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (InvalidSplitPlanError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        result_dict = result.to_dict()
        if not dry_run:
            split_cid = f"split-{Path(result.source_topic).stem}"
            trans_impact = _run_translation_impact_hook(
                split_cid,
                before_snapshots,
                modified_files=result_dict.get("modified_files", []),
                deleted_files=result_dict.get("deleted_files", []),
            )
            if trans_impact is not None:
                result_dict["translation_impact"] = trans_impact
            _record_activity(
                resolved_db,
                action="split_topic",
                change_id=f"split-{Path(result.source_topic).stem}",
                actor=str(payload.get("actor") or payload.get("role") or "lead"),
                approved=True,
                ai_suggestion=f"Split {result.source_topic} into {len(result.new_topics)} topics",
                human_override=str(payload.get("human_override") or ""),
                details={
                    "source_topic": result.source_topic,
                    "new_topics": [t["file_path"] for t in result_dict.get("new_topics", [])],
                    "prs": [p.get("branch_name") for p in result_dict.get("prs", [])],
                },
            )
        return JSONResponse(status_code=200, content=result_dict)

    @app.post("/api/merge")
    async def post_merge(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        auth_err = _authorize_refactor(payload, request)
        if auth_err is not None:
            return auth_err

        raw_plan = payload.get("plan")
        if raw_plan is None:
            raw_plan = payload.get("plan_yaml") if payload.get("plan_yaml") is not None else payload.get("yaml")
        if raw_plan is None and any(
            k in payload for k in ("canonical_topic", "deprecated_topics")
        ):
            raw_plan = payload
        if raw_plan is None:
            raise HTTPException(
                status_code=400,
                detail="Request body must include 'plan' (object or YAML) or 'plan_yaml'.",
            )

        dry_run = bool(payload.get("dry_run", False))
        create_pr = bool(payload.get("create_pr", True))

        before_snapshots = _snapshot_translation_files() if not dry_run else {}

        try:
            result = merge_topics(
                resolved_repo,
                raw_plan,
                dry_run=dry_run,
                approved=True,
                create_pr=create_pr,
            )
        except ApprovalRequiredError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except MergeBlockedError as exc:
            return JSONResponse(
                status_code=409,
                content={
                    "detail": str(exc),
                    "blocked": True,
                    "missing_conrefs": exc.missing_conrefs,
                },
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        result_dict = result.to_dict()
        if not dry_run:
            merge_cid = f"merge-{Path(result.canonical_topic).stem}"
            trans_impact = _run_translation_impact_hook(
                merge_cid,
                before_snapshots,
                modified_files=result_dict.get("modified_files", []),
            )
            if trans_impact is not None:
                result_dict["translation_impact"] = trans_impact
            _record_activity(
                resolved_db,
                action="merge_topics",
                change_id=f"merge-{Path(result.canonical_topic).stem}",
                actor=str(payload.get("actor") or payload.get("role") or "lead"),
                approved=True,
                ai_suggestion=(
                    f"Merge {len(result.deprecated_topics)} topic(s) into {result.canonical_topic}"
                ),
                human_override=str(payload.get("human_override") or ""),
                details={
                    "canonical_topic": result.canonical_topic,
                    "deprecated_topics": result.deprecated_topics,
                    "prs": [p.get("branch_name") for p in result_dict.get("prs", [])],
                },
            )
        return JSONResponse(status_code=200, content=result_dict)

    @app.post("/api/build")
    async def post_build(
        request: Request,
        ditaval_profile_id: int | None = Query(default=None),
    ) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        eff_profile_id = ditaval_profile_id
        if eff_profile_id is None and payload.get("ditaval_profile_id") is not None:
            try:
                eff_profile_id = int(payload["ditaval_profile_id"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"Invalid ditaval_profile_id: {exc}") from exc

        ditaval_file_path: str | None = None
        if eff_profile_id is not None:
            profile = DitavalStore(resolved_db).get_profile(eff_profile_id)
            if profile is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"DITAVAL profile {eff_profile_id} not found.",
                )
            ditaval_file_path = profile.file_path

        cfg = load_dita_ot_config(repo_path=resolved_repo)
        raw_fmt = payload.get("format") or cfg.default_format or "html5"
        fmt = str(raw_fmt).strip().lower()
        if fmt not in cfg.allowed_formats():
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported output format '{fmt}'. Allowed: {cfg.allowed_formats()}",
            )

        raw_mock = payload.get("mock")
        mock_flag: bool | None = bool(raw_mock) if raw_mock is not None else None
        raw_timeout = payload.get("timeout_seconds")
        timeout_val: float | None = None
        if raw_timeout is not None:
            try:
                timeout_val = float(raw_timeout)
                if timeout_val <= 0:
                    raise ValueError("timeout_seconds must be > 0")
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"Invalid timeout_seconds: {exc}") from exc

        map_arg = payload.get("map")
        changed_files_arg = payload.get("changed_files")
        rebuild_impacted = bool(payload.get("rebuild_impacted", False))

        if map_arg is not None and str(map_arg).strip():
            map_str = str(map_arg).strip()
            candidate = Path(map_str)
            full_map = candidate if candidate.is_absolute() else (resolved_repo / candidate)
            if not full_map.exists() or not full_map.is_file():
                raise HTTPException(status_code=404, detail=f"DITA map not found: '{map_str}'")
            report = run_dita_ot_build(
                map_str,
                repo_path=resolved_repo,
                output_format=fmt,
                timeout_seconds=timeout_val,
                config=cfg,
                mock=mock_flag,
                db_path=resolved_db,
                persist=True,
                ditaval_file=ditaval_file_path,
            )
            data = report.to_dict()
            data["builds"] = [report.to_dict()]
            data["impacted_maps"] = [report.map]
            data["summary"] = format_build_summary([report], output_format=fmt)
            return JSONResponse(status_code=200, content=data)

        if changed_files_arg is not None:
            if not isinstance(changed_files_arg, list) or not [
                str(f).strip() for f in changed_files_arg if str(f).strip()
            ]:
                raise HTTPException(
                    status_code=400,
                    detail="'changed_files' must be a non-empty list of file paths.",
                )
            clean_files = [str(f).strip() for f in changed_files_arg if str(f).strip()]
            batch = build_impacted_maps(
                clean_files,
                resolved_db,
                repo_path=resolved_repo,
                output_format=fmt,
                timeout_seconds=timeout_val,
                config=cfg,
                mock=mock_flag,
                persist=True,
                ditaval_file=ditaval_file_path,
            )
        elif rebuild_impacted:
            from docgraph.bot.webhook import BotRunStore

            target_files: list[str] = []
            recent_runs = BotRunStore(resolved_db).list_runs(limit=1)
            if recent_runs and recent_runs[0].changed_files:
                target_files = list(recent_runs[0].changed_files)
            else:
                store = _get_store()
                try:
                    target_files = sorted(
                        {
                            str(m["file_path"])
                            for m in store.get_maps()
                            if m.get("file_path")
                        }
                    )
                finally:
                    store.close()
            if not target_files:
                return JSONResponse(
                    status_code=200,
                    content={
                        "build_id": "",
                        "map": "",
                        "format": fmt,
                        "status": "skipped",
                        "warnings": [],
                        "warning_details": [],
                        "errors": [],
                        "broken_links": [],
                        "missing_keys": [],
                        "duration": 0.0,
                        "message": "No impacted DITA maps found to build.",
                        "builds": [],
                        "impacted_maps": [],
                        "summary": format_build_summary([], output_format=fmt),
                    },
                )
            batch = build_impacted_maps(
                target_files,
                resolved_db,
                repo_path=resolved_repo,
                output_format=fmt,
                timeout_seconds=timeout_val,
                config=cfg,
                mock=mock_flag,
                persist=True,
                ditaval_file=ditaval_file_path,
            )
        else:
            raise HTTPException(
                status_code=400,
                detail="Request body must include 'map' or 'changed_files'.",
            )

        builds_dicts = [b.to_dict() for b in batch.builds]
        all_warnings = [w for b in batch.builds for w in b.warnings]
        all_warning_details = [wd for b in batch.builds for wd in b.warning_details]
        all_errors = [e for b in batch.builds for e in b.errors]
        all_broken = [bl for b in batch.builds for bl in b.broken_links]
        all_missing_keys = [mk for b in batch.builds for mk in b.missing_keys]
        primary = batch.builds[0] if batch.builds else None
        return JSONResponse(
            status_code=200,
            content={
                "build_id": primary.build_id if primary else "",
                "map": primary.map if primary else "",
                "format": batch.format,
                "status": batch.status,
                "warnings": all_warnings,
                "warning_details": all_warning_details,
                "errors": all_errors,
                "broken_links": all_broken,
                "missing_keys": all_missing_keys,
                "duration": batch.duration,
                "message": (
                    primary.message
                    if len(batch.builds) == 1 and primary is not None
                    else batch.summary
                ),
                "output_dir": primary.output_dir if primary else "",
                "ditaval_file": primary.ditaval_file if primary else (ditaval_file_path or ""),
                "command": primary.command if primary else [],
                "created_at": primary.created_at if primary else "",
                "builds": builds_dicts,
                "impacted_maps": batch.impacted_maps,
                "summary": batch.summary,
            },
        )

    @app.get("/api/build/{build_id}")
    def get_build(build_id: str) -> dict[str, Any]:
        report = BuildReportStore(resolved_db).get_report(build_id)
        if report is None:
            raise HTTPException(status_code=404, detail=f"Build '{build_id}' not found.")
        return report.to_dict()

    @app.get("/api/builds")
    def list_builds(
        limit: int = Query(default=50, ge=1, le=500),
        map: str | None = Query(default=None),
        status: str | None = Query(default=None),
    ) -> dict[str, Any]:
        reports = BuildReportStore(resolved_db).list_reports(
            limit=limit,
            map_path=map or None,
            status=status or None,
        )
        return {
            "builds": [r.to_dict() for r in reports],
            "total": len(reports),
        }

    @app.get("/api/translation-impact")
    def api_get_translation_impact(change_id: str | None = Query(default=None)) -> dict[str, Any]:
        return get_translation_impact(
            resolved_repo,
            resolved_db,
            change_id=change_id.strip() if change_id and change_id.strip() else None,
        )

    @app.get("/api/translation-status")
    def api_get_translation_status(topic_id: str | None = Query(default=None)) -> dict[str, Any]:
        return get_translation_status(
            resolved_repo,
            resolved_db,
            topic_id=topic_id.strip() if topic_id and topic_id.strip() else None,
            sync=True,
        )

    @app.post("/api/translation-impact/record")
    async def api_post_translation_impact_record(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        cid = str(payload.get("change_id") or "").strip()
        if not cid:
            raise HTTPException(status_code=400, detail="'change_id' is required.")

        changed_elements = payload.get("changed_elements")
        if changed_elements is not None and not isinstance(changed_elements, list):
            raise HTTPException(status_code=400, detail="'changed_elements' must be a list of element IDs.")

        report = record_translation_impact(
            change_id=cid,
            repo_path=resolved_repo,
            db_path=resolved_db,
            changed_elements=[str(e) for e in changed_elements] if changed_elements else None,
            before_xml=payload.get("before_xml"),
            after_xml=payload.get("after_xml"),
            before_after_files=payload.get("before_after_files"),
            file_path=str(payload.get("file_path") or ""),
            topic_id=str(payload.get("topic_id") or ""),
            languages=payload.get("languages"),
            write_report=bool(payload.get("write_report", True)),
        )
        return JSONResponse(status_code=200, content=report.to_dict())

    @app.get("/api/translation-export")
    def api_get_translation_export(
        status: str | None = Query(default=None),
        language: str | None = Query(default=None),
        change_id: str | None = Query(default=None),
        format: str = Query(default="json"),
    ) -> Any:
        sync_xliff_translations(resolved_repo, resolved_db)
        return export_xliff_list(
            resolved_db,
            status=status,
            language=language,
            change_id=change_id,
            fmt=format,
        )

    @app.post("/api/approve")
    async def post_approve(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        change_id = str(payload.get("change_id") or "").strip()
        if not change_id:
            raise HTTPException(status_code=400, detail="'change_id' is required.")

        approver = str(
            payload.get("approver")
            or payload.get("actor")
            or payload.get("user")
            or request.headers.get("x-docgraph-user")
            or ""
        ).strip()
        role = str(
            payload.get("role")
            or request.headers.get("x-docgraph-role")
            or ""
        ).strip().lower() or None
        proposer = str(payload.get("proposer") or "").strip()
        action_type = str(payload.get("action_type") or payload.get("type") or "edit").strip().lower()

        raw_files = payload.get("files")
        if payload.get("file_count") is not None:
            file_count = int(payload.get("file_count") or 0)
        elif isinstance(raw_files, list):
            file_count = len(raw_files)
        else:
            file_count = 0

        res = submit_approval(
            resolved_db,
            change_id=change_id,
            approver=approver or (role or "writer"),
            role=role,
            proposer=proposer,
            action_type=action_type,
            file_count=file_count,
            summary=str(payload.get("summary") or ""),
            reason=str(payload.get("reason") or ""),
            repo_path=resolved_repo,
        )
        _record_activity(
            resolved_db,
            action="rbac_approve",
            change_id=change_id,
            actor=res.approver,
            approved=res.allowed,
            ai_suggestion=f"{action_type} ({file_count} files)",
            human_override="" if res.allowed else res.detail,
            details={
                "role": res.role,
                "status": res.status,
                "chain": res.chain,
                "allowed": res.allowed,
                "detail": res.detail,
            },
        )
        return JSONResponse(status_code=res.status_code, content=res.to_dict())

    @app.post("/api/reject")
    async def post_reject(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        change_id = str(payload.get("change_id") or "").strip()
        if not change_id:
            raise HTTPException(status_code=400, detail="'change_id' is required.")

        approver = str(
            payload.get("approver")
            or payload.get("actor")
            or payload.get("user")
            or payload.get("rejector")
            or request.headers.get("x-docgraph-user")
            or ""
        ).strip()
        role = str(
            payload.get("role")
            or request.headers.get("x-docgraph-role")
            or ""
        ).strip().lower() or None
        proposer = str(payload.get("proposer") or "").strip()
        action_type = str(payload.get("action_type") or payload.get("type") or "edit").strip().lower()
        raw_files = payload.get("files")
        file_count = (
            int(payload.get("file_count") or 0)
            if payload.get("file_count") is not None
            else (len(raw_files) if isinstance(raw_files, list) else 0)
        )
        reason = str(payload.get("reason") or "Rejected by reviewer").strip()

        res = submit_rejection(
            resolved_db,
            change_id=change_id,
            approver=approver or (role or "writer"),
            role=role,
            proposer=proposer,
            action_type=action_type,
            file_count=file_count,
            reason=reason,
            repo_path=resolved_repo,
        )
        _record_activity(
            resolved_db,
            action="rbac_reject",
            change_id=change_id,
            actor=res.approver,
            approved=False,
            ai_suggestion=f"{action_type} ({file_count} files)",
            human_override=reason,
            details={"role": res.role, "status": res.status, "chain": res.chain, "reason": reason},
        )
        return JSONResponse(status_code=200, content=res.to_dict())

    @app.get("/api/approvals")
    def api_get_approvals(change_id: str | None = Query(default=None)) -> dict[str, Any]:
        return get_approval_chain(
            resolved_db,
            change_id=change_id.strip() if change_id and change_id.strip() else None,
            repo_path=resolved_repo,
        )

    @app.get("/api/federation/repos")
    def api_federation_repos() -> dict[str, Any]:
        injected_reg = getattr(app.state, "federation_registry", None)
        if isinstance(injected_reg, FederationRegistry) and injected_reg.repos:
            return {"repos": [r.to_dict() for r in injected_reg.repos]}

        cfg_path = _resolve_federation_config_path()
        if cfg_path is None:
            return {"repos": []}
        try:
            repos = load_repos_config(cfg_path, repo_root=resolved_repo)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"repos": [r.to_dict() for r in repos]}

    @app.get("/api/federation/graph")
    def api_federation_graph(
        topic_id: str | None = Query(default=None),
        repo: str | None = Query(default=None),
        depth: int = Query(default=2, ge=0, le=10),
    ) -> dict[str, Any]:
        try:
            registry = _get_federation_registry()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return registry.get_graph(
            topic_id=topic_id.strip() if topic_id and topic_id.strip() else None,
            repo=repo.strip() if repo and repo.strip() else None,
            depth=depth,
        )

    @app.post("/api/federation/plan")
    async def api_federation_plan(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        spec: Any = payload
        if "change_yaml" in payload and payload["change_yaml"] is not None:
            spec = str(payload["change_yaml"])
        elif "change" in payload and isinstance(payload["change"], dict):
            spec = payload["change"]

        try:
            registry = _get_federation_registry()
            plan = plan_multi_repo_pr(spec, registry=registry)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        federation_plans[plan.plan_id] = plan
        return JSONResponse(status_code=200, content=plan.to_dict())

    @app.post("/api/federation/execute")
    async def api_federation_execute(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        if payload.get("approval") is not True:
            return JSONResponse(
                status_code=403,
                content={"detail": "Human approval required (approval=true)"},
            )

        repo_name = str(payload.get("repo_name") or payload.get("repo") or "").strip()
        if not repo_name:
            raise HTTPException(status_code=400, detail="'repo_name' is required.")

        plan_id = str(payload.get("plan_id") or "").strip()
        plan: MultiRepoPRPlan | None = federation_plans.get(plan_id) if plan_id else None
        if plan is None and isinstance(payload.get("plan"), dict):
            try:
                plan = MultiRepoPRPlan.model_validate(payload["plan"])
                federation_plans[plan.plan_id] = plan
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid 'plan' object: {exc}") from exc
        if plan is None:
            raise HTTPException(status_code=404, detail=f"Federation plan '{plan_id}' not found.")

        dry_run = bool(payload.get("dry_run", False))
        mark_merged = bool(payload.get("mark_merged", False))
        simulate_failure = bool(payload.get("simulate_failure", False))

        executor = getattr(app.state, "federation_executor", None)
        if simulate_failure and executor is None:
            def _failing_executor(*_args: Any, **_kwargs: Any) -> None:
                raise RuntimeError(f"Simulated PR failure for repository '{repo_name}'")
            executor = _failing_executor

        try:
            registry = _get_federation_registry()
            result = execute_multi_repo_pr_step(
                plan,
                repo_name=repo_name,
                approval=True,
                executor=executor,
                dry_run=dry_run,
                registry=registry,
                mark_merged=mark_merged,
            )
        except ApprovalRequiredError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        result_dict = result.to_dict()
        if not dry_run:
            _record_activity(
                resolved_db,
                action="federation_pr_step",
                change_id=plan.change_id or plan.plan_id,
                actor=str(payload.get("actor") or "human"),
                approved=True,
                ai_suggestion=f"PR step {result.step_number} for {repo_name} ({result.file_count} files)",
                human_override=result.warning or result.error or "",
                details=result_dict,
            )
        return JSONResponse(status_code=200, content=result_dict)

    def _resolve_safe_repo_file(file_path: str) -> Path:
        raw = str(file_path or "").strip()
        if not raw:
            raise HTTPException(status_code=400, detail="'file_path' is required.")
        root_resolved = resolved_repo.resolve()
        candidate = (root_resolved / raw).resolve()
        if not candidate.is_relative_to(root_resolved):
            raise HTTPException(status_code=403, detail="Path escapes repository root.")
        return candidate

    @app.get("/api/topic/content")
    def get_topic_content(file_path: str = Query(...)) -> dict[str, Any]:
        target = _resolve_safe_repo_file(file_path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"Topic file not found: '{file_path}'")
        rel = target.relative_to(resolved_repo.resolve()).as_posix()
        content = target.read_text(encoding="utf-8", errors="replace")
        return {
            "file_path": rel,
            "content": content,
            "size_bytes": len(content.encode("utf-8")),
        }

    @app.put("/api/topic")
    async def put_topic_content(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        if payload.get("approval") is not True:
            return JSONResponse(status_code=403, content={"detail": "Human approval required (approval=true)"})

        file_path = str(payload.get("file_path") or "").strip()
        content = payload.get("content")
        if not isinstance(content, str):
            raise HTTPException(status_code=400, detail="'content' string is required.")

        target = _resolve_safe_repo_file(file_path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"Topic file not found: '{file_path}'")

        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)
        try:
            etree.fromstring(content.encode("utf-8"), parser=parser)
        except etree.XMLSyntaxError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid DITA XML: {exc}") from exc

        rel = target.relative_to(resolved_repo.resolve()).as_posix()
        before_xml = target.read_text(encoding="utf-8", errors="replace")
        target.write_text(content, encoding="utf-8")

        indexer = RepoIndexer(resolved_repo, resolved_db)
        indexer.update_files([rel])

        actor = str(payload.get("actor") or "human")
        change_id = str(payload.get("change_id") or f"EDIT-{rel}")
        _run_translation_impact_hook(change_id=change_id, modified_files=[rel], before_snapshots={rel: before_xml})
        _record_activity(
            resolved_db,
            action="edit_topic",
            change_id=change_id,
            actor=actor,
            approved=True,
            ai_suggestion=f"Updated DITA source for {rel}",
            details={"file_path": rel},
        )
        return JSONResponse(status_code=200, content={"saved": True, "file_path": rel})

    _pkg_root = Path(__file__).resolve().parent.parent.parent

    @app.get("/api/onboarding/status")
    def get_onboarding_status() -> dict[str, Any]:
        store = _get_store()
        try:
            topics = store.get_topics()
            maps = store.get_maps()
            edges = store.get_edges()
            keys = store.get_keys()
        finally:
            store.close()
        return {
            "repo_path": str(resolved_repo),
            "db_path": str(resolved_db),
            "indexed": len(topics) > 0 or len(maps) > 0,
            "stats": {
                "topics": len(topics),
                "maps": len(maps),
                "edges": len(edges),
                "keys": len(keys),
            },
            "features": {
                "pr_bot": (resolved_repo / "config" / "bot.yaml").is_file() or (_pkg_root / "config" / "bot.yaml.example").is_file(),
                "dita_ot": (resolved_repo / "config" / "dita_ot.yaml").is_file() or (_pkg_root / "config" / "dita_ot.yaml").is_file(),
                "federation": (resolved_repo / "config" / "repos.yaml").is_file() or (_pkg_root / "config" / "repos.yaml").is_file(),
                "embeddings": (resolved_repo / "config" / "embeddings.yaml").is_file() or (_pkg_root / "config" / "embeddings.yaml").is_file(),
            },
        }

    def _resolve_local_dir(raw_path: str) -> Path:
        candidate_raw = str(raw_path or "").strip()
        if not candidate_raw:
            raise HTTPException(status_code=400, detail="Select a folder first.")
        if ".." in Path(candidate_raw).parts:
            raise HTTPException(status_code=400, detail="Invalid path: traversal '..' is not allowed.")
        p = Path(candidate_raw).expanduser()
        if not p.is_absolute():
            pkg_rel = (_pkg_root / p).resolve()
            repo_rel = (resolved_repo / p).resolve()
            p = pkg_rel if pkg_rel.exists() else repo_rel
        else:
            p = p.resolve()
        if p.exists() and p.is_file():
            raise HTTPException(status_code=400, detail=f"Path points to a file, not a folder: {candidate_raw}")
        if not p.exists() or not p.is_dir():
            raise HTTPException(status_code=400, detail=f"Folder does not exist: {candidate_raw}")
        return p

    def _redact_remote_urls(text: str) -> str:
        return re.sub(r"(?:https?|git|ssh|file)://[^\s'\"]+|git@[^\s'\"]+", "<redacted-url>", text or "")

    def _normalize_remote_url(provider: str, raw_url: str) -> str:
        text = str(raw_url or "").strip()
        if not text:
            raise HTTPException(
                status_code=400,
                detail=f"Enter a {provider.capitalize()} repository URL or owner/repo, or choose Open from local.",
            )
        if text.startswith("-") or any(ch.isspace() for ch in text):
            raise HTTPException(status_code=400, detail="Invalid repository URL.")

        lower = text.lower()
        for forbidden_scheme in ("git://", "ssh://", "file://", "http://"):
            if lower.startswith(forbidden_scheme):
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported repository transport. Only https://github.com, https://gitlab.com, git@github.com:, and git@gitlab.com: are allowed.",
                )

        if re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", text):
            if ".." in text.split("/"):
                raise HTTPException(status_code=400, detail="Invalid repository URL.")
            host = "github.com" if provider == "github" else "gitlab.com"
            slug = text[:-4] if text.endswith(".git") else text
            return f"https://{host}/{slug}.git"

        if lower.startswith("https://"):
            parsed = urlsplit(text)
            if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
                raise HTTPException(
                    status_code=400,
                    detail="Repository URL must not embed credentials or tokens.",
                )
            hostname = (parsed.hostname or "").lower()
            if hostname not in {"github.com", "gitlab.com"} or parsed.port is not None:
                raise HTTPException(
                    status_code=400,
                    detail="Only github.com and gitlab.com repository URLs are allowed.",
                )
            if parsed.query or parsed.fragment:
                raise HTTPException(status_code=400, detail="Invalid repository URL.")
            parts = [part for part in parsed.path.split("/") if part]
            if (
                len(parts) < 2
                or ".." in parts
                or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts)
            ):
                raise HTTPException(status_code=400, detail="Invalid repository path in URL.")
            slug = "/".join(parts)
            slug = slug[:-4] if slug.endswith(".git") else slug
            return f"https://{hostname}/{slug}.git"

        ssh_match = re.fullmatch(
            r"git@(github\.com|gitlab\.com):([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+?)(?:\.git)?",
            text,
        )
        if ssh_match:
            ssh_host, ssh_path = ssh_match.groups()
            if ".." in ssh_path.split("/"):
                raise HTTPException(status_code=400, detail="Invalid repository path in URL.")
            return f"git@{ssh_host}:{ssh_path}.git"

        raise HTTPException(
            status_code=400,
            detail="Only https://github.com, https://gitlab.com, git@github.com:, and git@gitlab.com: URLs (or owner/repo) are allowed.",
        )

    def _browse_directory(target: Path) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        raw_children: list[Path] = []
        try:
            for c in target.iterdir():
                try:
                    if (
                        c.is_dir()
                        and not c.name.startswith(".")
                        and c.name not in {"node_modules", "$RECYCLE.BIN", "System Volume Information"}
                    ):
                        raw_children.append(c)
                        if len(raw_children) >= 500:
                            break
                except (PermissionError, OSError):
                    continue
        except (PermissionError, OSError) as exc:
            raise HTTPException(status_code=400, detail=f"Cannot read directory {target}: {exc}") from exc

        children = sorted(raw_children, key=lambda c: c.name.lower())[:500]
        for child in children:
            try:
                dita_count = sum(
                    1
                    for f in child.iterdir()
                    if f.is_file() and f.suffix.lower() in {".dita", ".ditamap", ".bookmap"}
                )
                has_git = (child / ".git").exists()
            except (PermissionError, OSError):
                dita_count = 0
                has_git = False
            entries.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "has_git": has_git,
                    "dita_count": dita_count,
                }
            )
        parent = str(target.parent) if target.parent != target else None
        drives: list[str] = []
        if os.name == "nt":
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
                drive = f"{letter}:\\"
                if Path(drive).exists():
                    drives.append(drive)
        return {
            "current_path": str(target),
            "parent_path": parent,
            "workspace_root": str(_pkg_root),
            "drives": drives,
            "entries": entries,
        }

    @app.get("/api/onboarding/browse")
    async def get_onboarding_browse(path: str = Query(default="")) -> dict[str, Any]:
        raw = str(path or "").strip()
        if raw:
            if ".." in Path(raw).parts:
                raise HTTPException(status_code=400, detail="Invalid path: traversal '..' is not allowed.")
            p = Path(raw).expanduser()
            target = p.resolve() if p.is_absolute() else (_pkg_root / p).resolve()
            if not target.exists() or not target.is_dir():
                target = resolved_repo if resolved_repo.is_dir() else _pkg_root
        else:
            target = resolved_repo if resolved_repo.is_dir() else _pkg_root
        return await run_in_threadpool(_browse_directory, target)

    async def _connect_with_payload(payload: Any) -> dict[str, Any]:
        nonlocal resolved_repo, resolved_db
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        provider = str(payload.get("provider") or "local").strip().lower()
        if provider not in {"local", "github", "gitlab"}:
            raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")

        local_path_raw = str(payload.get("local_path") or "").strip()
        repo_url_raw = str(payload.get("repo_url") or "").strip()
        branch_name = str(payload.get("branch") or "main").strip() or "main"
        docs_sub = str(payload.get("docs_folder") or "").strip().strip("/\\")

        repo_slug = ""
        if provider == "local":
            chosen_root = _resolve_local_dir(local_path_raw)
            repo_url_raw = ""
        else:
            normalized_url = _normalize_remote_url(provider, repo_url_raw)
            repo_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", normalized_url.rstrip("/").split("/")[-1].removesuffix(".git")).strip("-") or "repo"
            imports_base = (_pkg_root / ".docgraph" / "imported" / provider).resolve()
            imports_base.mkdir(parents=True, exist_ok=True)
            dest_dir = imports_base / repo_slug
            if not (dest_dir / ".git").exists():
                if dest_dir.exists() and any(dest_dir.iterdir()):
                    raise HTTPException(status_code=400, detail=f"Target directory already exists and is not empty: {dest_dir}")
                env = os.environ.copy()
                env["GIT_TERMINAL_PROMPT"] = "0"
                cmd = ["git", "clone", "--depth", "1"]
                if branch_name and not branch_name.startswith("-"):
                    cmd.extend(["--branch", branch_name])
                cmd.extend(["--", normalized_url, str(dest_dir)])
                try:
                    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
                except subprocess.TimeoutExpired as exc:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Timed out cloning {provider.capitalize()} repository '{repo_slug}' after 30s.",
                    ) from exc
                if proc.returncode != 0:
                    err_msg = (proc.stderr or proc.stdout or "git clone failed").strip().splitlines()[-1]
                    safe_err = _redact_remote_urls(err_msg)
                    raise HTTPException(
                        status_code=400,
                        detail=f"Failed to connect {provider.capitalize()} repo '{repo_slug}': {safe_err}",
                    )
            chosen_root = dest_dir
            repo_url_raw = ""

        target_dir = chosen_root
        if docs_sub and docs_sub not in {".", "docs"}:
            sub_candidate = (chosen_root / docs_sub).resolve()
            if sub_candidate.is_relative_to(chosen_root.resolve()) and sub_candidate.is_dir():
                target_dir = sub_candidate

        has_dita_files = any(
            p.is_file() and p.suffix.lower() in {".dita", ".ditamap", ".bookmap"}
            for p in target_dir.rglob("*")
            if ".git" not in p.parts and "node_modules" not in p.parts
        )
        if not has_dita_files:
            return {
                "connected": False,
                "empty_dita": True,
                "warning": f"No DITA files found in {target_dir}. Choose a folder containing .dita or .ditamap files.",
                "provider": provider,
                "repo_url": repo_url_raw,
                "repo_path": str(target_dir),
                "db_path": str(resolved_db),
                "files_scanned": 0,
                "topics_count": 0,
                "maps_count": 0,
                "edges_count": 0,
            }

        next_db = (target_dir / ".docgraph" / "docgraph.db").resolve()
        summary = await run_in_threadpool(index_repo, target_dir, db_path=next_db)
        resolved_repo = target_dir
        resolved_db = next_db
        summary_dict = asdict(summary)
        _record_activity(
            resolved_db,
            action="connect_repo",
            change_id=provider.upper(),
            actor=str(payload.get("actor") or "human"),
            approved=True,
            ai_suggestion=f"Connected {provider} workspace ({summary.topics_count} topics, {summary.maps_count} maps)",
            details={"provider": provider, "repo_path": str(target_dir), "repo_slug": repo_slug, **summary_dict},
        )
        return {
            "connected": True,
            "empty_dita": False,
            "warning": "",
            "provider": provider,
            "repo_url": repo_url_raw,
            "repo_path": str(target_dir),
            "db_path": str(resolved_db),
            **summary_dict,
        }

    @app.post("/api/connect")
    async def post_connect_alias(request: Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="Request body must be valid JSON.")
        if not isinstance(body, dict) or not body:
            raise HTTPException(status_code=422, detail="Request body cannot be empty; provide local_path or repo_url.")
        return await _connect_with_payload(body)

    @app.post("/api/onboarding/connect")
    async def post_onboarding_connect(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        return await _connect_with_payload(payload)

    @app.post("/api/repo/index")
    async def post_repo_index(request: Request) -> dict[str, Any]:
        nonlocal resolved_repo, resolved_db
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        next_repo = resolved_repo
        next_db = resolved_db
        local_override = str(payload.get("local_path") or "").strip()
        repo_sel = str(payload.get("repo") or "").strip()
        if local_override:
            next_repo = _resolve_local_dir(local_override)
            next_db = (next_repo / ".docgraph" / "docgraph.db").resolve()
        elif repo_sel and repo_sel not in {"active-workspace"}:
            candidate_repo = (_pkg_root / repo_sel).resolve() if not Path(repo_sel).is_absolute() else Path(repo_sel).resolve()
            if candidate_repo.is_dir():
                next_repo = candidate_repo
                next_db = (next_repo / ".docgraph" / "docgraph.db").resolve()
        docs_sub = str(payload.get("docs_folder") or "").strip().strip("/\\")
        if docs_sub and docs_sub not in {".", "docs"}:
            candidate = (next_repo / docs_sub).resolve()
            if candidate.is_relative_to(next_repo.resolve()) and candidate.is_dir():
                next_repo = candidate
                next_db = (next_repo / ".docgraph" / "docgraph.db").resolve()
        try:
            summary = await run_in_threadpool(index_repo, next_repo, db_path=next_db)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Indexing failed: {exc}") from exc

        resolved_repo = next_repo
        resolved_db = next_db
        summary_dict = asdict(summary)
        _record_activity(
            resolved_db,
            action="index_repo",
            change_id="INDEX",
            actor=str(payload.get("actor") or "human"),
            approved=True,
            ai_suggestion=f"Indexed {summary.topics_count} topics and {summary.maps_count} maps",
            details=summary_dict,
        )
        return {"indexed": True, "repo_path": str(resolved_repo), **summary_dict}

    def _config_target(filename: str, *, for_write: bool = False) -> Path:
        repo_cfg = resolved_repo / "config" / filename
        root_cfg = _pkg_root / "config" / filename
        if for_write:
            if resolved_repo.resolve() != _pkg_root.resolve():
                return repo_cfg
            return root_cfg
        return repo_cfg if repo_cfg.is_file() else root_cfg

    @app.get("/api/settings/rbac")
    def get_rbac_settings() -> dict[str, Any]:
        cfg_path = _config_target("rbac.yaml")
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
        if not isinstance(raw, dict):
            raw = {}
        users = raw.get("users") if isinstance(raw.get("users"), dict) else load_rbac_config(repo_path=resolved_repo)
        return {
            "users": users,
            "block_self_approval": bool(raw.get("block_self_approval", True)),
            "config_path": str(cfg_path),
        }

    @app.post("/api/settings/rbac")
    async def post_rbac_settings(request: Request) -> dict[str, Any]:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        users = payload.get("users") if isinstance(payload.get("users"), dict) else load_rbac_config(repo_path=resolved_repo)
        cleaned_users = {str(k).strip(): str(v).strip().lower() for k, v in users.items() if str(k).strip()}
        data = {"users": cleaned_users, "block_self_approval": bool(payload.get("block_self_approval", True))}
        target = _config_target("rbac.yaml", for_write=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return {"saved": True, "settings": data, "config_path": str(target)}

    @app.get("/api/settings/bot")
    def get_bot_settings() -> dict[str, Any]:
        cfg = load_bot_config(repo_path=resolved_repo)
        return {
            "github_app_id": cfg.github_app_id,
            "webhook_secret_env": cfg.webhook_secret_env,
            "gitlab_token_env": cfg.gitlab_token_env,
            "github_token_env": cfg.github_token_env,
            "dashboard_base_url": cfg.dashboard_base_url,
            "max_pr_files": cfg.max_pr_files,
            "timeout_seconds": cfg.timeout_seconds,
        }

    @app.post("/api/settings/bot")
    async def post_bot_settings(request: Request) -> dict[str, Any]:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        cfg = load_bot_config(repo_path=resolved_repo)
        data = {
            "github_app_id": int(payload.get("github_app_id", cfg.github_app_id)),
            "webhook_secret_env": str(payload.get("webhook_secret_env") or cfg.webhook_secret_env),
            "gitlab_token_env": str(payload.get("gitlab_token_env") or cfg.gitlab_token_env),
            "github_token_env": str(payload.get("github_token_env") or cfg.github_token_env),
            "dashboard_base_url": str(payload.get("dashboard_base_url") or cfg.dashboard_base_url),
            "max_pr_files": int(payload.get("max_pr_files", cfg.max_pr_files)),
            "timeout_seconds": float(payload.get("timeout_seconds", cfg.timeout_seconds)),
        }
        target = _config_target("bot.yaml", for_write=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        app.state.bot_config = load_bot_config(repo_path=resolved_repo)
        return {"saved": True, "settings": data, "config_path": str(target)}

    @app.get("/api/settings/dita-ot")
    def get_dita_ot_settings() -> dict[str, Any]:
        cfg_file = _config_target("dita_ot.yaml")
        cfg = load_dita_ot_config(cfg_file if cfg_file.is_file() else None)
        return {
            "dita_ot_path_env": cfg.dita_ot_path_env,
            "dita_ot_path": cfg.dita_ot_path,
            "default_format": cfg.default_format,
            "timeout_seconds": cfg.timeout_seconds,
            "max_parallel_builds": cfg.max_parallel_builds,
        }

    @app.post("/api/settings/dita-ot")
    async def post_dita_ot_settings(request: Request) -> dict[str, Any]:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        cfg = load_dita_ot_config()
        data = {
            "dita_ot_path_env": str(payload.get("dita_ot_path_env") or cfg.dita_ot_path_env),
            "dita_ot_path": str(payload.get("dita_ot_path") or cfg.dita_ot_path or ""),
            "default_format": str(payload.get("default_format") or cfg.default_format),
            "formats": cfg.formats,
            "optional_formats": cfg.optional_formats,
            "timeout_seconds": float(payload.get("timeout_seconds", cfg.timeout_seconds)),
            "max_parallel_builds": int(payload.get("max_parallel_builds", cfg.max_parallel_builds)),
        }
        target = _config_target("dita_ot.yaml", for_write=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return {"saved": True, "settings": data, "config_path": str(target)}

    def _resolve_repo_for_id(repo_id_val: int | str = 1) -> tuple[int, Path, Path]:
        try:
            numeric_id = int(repo_id_val)
        except (TypeError, ValueError):
            numeric_id = 1
        if numeric_id <= 1:
            return (max(1, numeric_id), resolved_repo, resolved_db)
        reg = _get_federation_registry()
        repos = reg.list_repos()
        idx = numeric_id - 1
        if 0 <= idx < len(repos):
            entry = repos[idx]
            rpath = entry.resolved_path()
            return (numeric_id, rpath, rpath / ".docgraph" / "docgraph.db")
        return (numeric_id, resolved_repo, resolved_db)

    @app.post("/api/ditaval/parse")
    async def post_ditaval_parse(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        repo_id, target_repo, _ = _resolve_repo_for_id(payload.get("repo_id", 1))
        raw_fp = str(payload.get("file_path") or "").strip()
        if not raw_fp:
            raise HTTPException(status_code=400, detail="'file_path' is required.")

        root_resolved = target_repo.resolve()
        candidate = Path(raw_fp)
        target = (candidate if candidate.is_absolute() else (root_resolved / candidate)).resolve()
        if not target.is_relative_to(root_resolved):
            raise HTTPException(status_code=403, detail="Path escapes repository root.")
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"DITAVAL file not found: '{raw_fp}'")

        rel_fp = target.relative_to(root_resolved).as_posix()
        try:
            parsed = parse_ditaval(
                target,
                repo_path=root_resolved,
                name=str(payload.get("name") or "").strip() or None,
            )
        except DitavalParseError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        parsed.file_path = rel_fp
        saved = DitavalStore(resolved_db).save_profile(repo_id, parsed)
        return JSONResponse(
            status_code=200,
            content={
                "profile_id": saved.id,
                "id": saved.id,
                "repo_id": saved.repo_id,
                "name": saved.name,
                "file_path": saved.file_path,
                "conditions": saved.conditions,
                "rules": [r.to_dict() for r in saved.rules],
            },
        )

    @app.get("/api/ditaval/profiles")
    def get_ditaval_profiles(repo_id: int = Query(default=1)) -> list[dict[str, Any]]:
        profiles = DitavalStore(resolved_db).list_profiles(repo_id=repo_id)
        return [
            {
                "id": p.id,
                "name": p.name,
                "file_path": p.file_path,
                "conditions": p.conditions,
            }
            for p in profiles
        ]

    @app.post("/api/taxonomy/validate")
    async def post_taxonomy_validate(request: Request) -> JSONResponse:
        repo_id_raw: int | str = 1
        try:
            payload = await request.json()
            if isinstance(payload, dict) and payload.get("repo_id") is not None:
                repo_id_raw = payload["repo_id"]
        except Exception:
            pass
        repo_id, target_repo, _ = _resolve_repo_for_id(repo_id_raw)
        report = validate_taxonomy(
            target_repo,
            db_path=resolved_db,
            repo_id=repo_id,
        )
        return JSONResponse(status_code=200, content=report.to_dict())

    def _resolve_diff_asset_path(raw_path: str, base_repo: Path) -> Path:
        raw = str(raw_path or "").strip()
        if not raw:
            raise HTTPException(status_code=400, detail="File path is required.")
        cand = Path(raw)
        if cand.is_absolute():
            return cand.resolve()
        resolved_base = base_repo.resolve()
        target = (resolved_base / cand).resolve()
        if not target.is_relative_to(resolved_base):
            raise HTTPException(status_code=403, detail="Path escapes repository root.")
        return target

    # --- Visual Diff endpoints ---
    @app.post("/api/diff/baseline")
    async def post_diff_baseline(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        repo_id, target_repo, _ = _resolve_repo_for_id(payload.get("repo_id", 1))
        topic_id = str(payload.get("topic_id") or "").strip()
        if not topic_id:
            raise HTTPException(status_code=400, detail="'topic_id' is required.")
        viewport = format_viewport(payload.get("viewport") or "1280x800")

        image_raw = payload.get("image_path")
        html_raw = payload.get("html_path")
        if image_raw:
            img_path = _resolve_diff_asset_path(str(image_raw), target_repo)
            if not img_path.is_file():
                raise HTTPException(status_code=404, detail=f"Baseline image not found: '{image_raw}'")
        elif html_raw:
            html_path = _resolve_diff_asset_path(str(html_raw), target_repo)
            out_png = resolved_repo / ".docgraph" / "baselines" / f"{topic_id}_{viewport}.png"
            try:
                img_path = render_html_to_png(html_path, out_png, viewport=viewport)
            except RendererNotAvailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        else:
            raise HTTPException(status_code=400, detail="'image_path' or 'html_path' is required.")

        saved = save_baseline(
            resolved_db,
            repo_id=repo_id,
            topic_id=topic_id,
            viewport=viewport,
            image_path=str(img_path),
        )
        return JSONResponse(status_code=200, content={"baseline": saved, **saved})

    @app.get("/api/diff/baselines")
    def get_diff_baselines(
        repo_id: int | None = Query(default=None),
        topic_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return {
            "baselines": list_baselines(
                resolved_db,
                repo_id=repo_id,
                topic_id=topic_id,
            )
        }

    @app.post("/api/diff/compare")
    async def post_diff_compare(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        repo_id, target_repo, _ = _resolve_repo_for_id(payload.get("repo_id", 1))
        topic_id = str(payload.get("topic_id") or "").strip()
        if not topic_id:
            raise HTTPException(status_code=400, detail="'topic_id' is required.")
        viewport = format_viewport(payload.get("viewport") or "1280x800")
        threshold = float(payload.get("threshold", 0.1))

        baseline = get_baseline(
            resolved_db,
            repo_id=repo_id,
            topic_id=topic_id,
            viewport=viewport,
        )
        if baseline is None:
            return JSONResponse(
                status_code=200,
                content={
                    "passed": False,
                    "error": "no_baseline",
                    "repo_id": repo_id,
                    "topic_id": topic_id,
                    "viewport": viewport,
                    "diff_score": None,
                    "diff_pixels": 0,
                    "diff_image_path": "",
                },
            )

        current_raw = payload.get("current_path") or payload.get("image_path")
        html_raw = payload.get("html_path")
        if current_raw:
            curr_path = _resolve_diff_asset_path(str(current_raw), target_repo)
            if not curr_path.is_file():
                raise HTTPException(status_code=404, detail=f"Current image not found: '{current_raw}'")
        elif html_raw:
            html_path = _resolve_diff_asset_path(str(html_raw), target_repo)
            out_png = resolved_repo / ".docgraph" / "diffs" / f"{topic_id}_{viewport}_current.png"
            try:
                curr_path = render_html_to_png(html_path, out_png, viewport=viewport)
            except RendererNotAvailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        else:
            raise HTTPException(status_code=400, detail="'current_path' or 'html_path' is required.")

        diff_out = resolved_repo / ".docgraph" / "diffs" / f"{topic_id}_{viewport}_diff.png"
        cmp_res = compare_images(
            baseline["image_path"],
            curr_path,
            threshold=threshold,
            diff_image_path=diff_out,
        )
        saved = record_diff_result(
            resolved_db,
            repo_id=repo_id,
            topic_id=topic_id,
            viewport=viewport,
            baseline_id=int(baseline["id"]),
            current_path=str(curr_path),
            diff_image_path=cmp_res["diff_image_path"],
            diff_score=cmp_res["diff_score"],
            diff_pixels=cmp_res["diff_pixels"],
            total_pixels=cmp_res["total_pixels"],
            threshold=cmp_res["threshold"],
            passed=cmp_res["passed"],
        )
        return JSONResponse(status_code=200, content=saved)

    @app.get("/api/diff/results")
    def get_diff_results(
        repo_id: int | None = Query(default=None),
        topic_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
    ) -> dict[str, Any]:
        return {
            "results": list_diff_results(
                resolved_db,
                repo_id=repo_id,
                topic_id=topic_id,
                limit=limit,
            )
        }

    @app.post("/api/diff/approve")
    async def post_diff_approve(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict) or payload.get("diff_id") is None:
            raise HTTPException(status_code=400, detail="'diff_id' is required.")
        approved = approve_diff(
            resolved_db,
            diff_id=int(payload["diff_id"]),
            approved_by=str(payload.get("actor") or payload.get("approved_by") or "human"),
        )
        if approved is None:
            raise HTTPException(status_code=404, detail=f"Visual diff {payload['diff_id']} not found.")
        return JSONResponse(status_code=200, content=approved)

    # --- Auto-Fix endpoints ---
    @app.post("/api/autofix/preview")
    async def post_autofix_preview(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        file_path = str(payload.get("file_path") or "").strip()
        if not file_path:
            raise HTTPException(status_code=400, detail="'file_path' is required.")
        target = _resolve_safe_repo_file(file_path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: '{file_path}'")
        rel_fp = target.relative_to(resolved_repo.resolve()).as_posix()
        threshold = float(payload.get("threshold", 0.85))
        broken_href = str(payload.get("broken_href") or "").strip()

        out: dict[str, Any] = {"file_path": rel_fp, "threshold": threshold}
        store = _get_store()
        try:
            if broken_href:
                out["broken_link_fix"] = fix_broken_link(
                    resolved_repo,
                    rel_fp,
                    broken_href,
                    store=store,
                    threshold=threshold,
                    apply=False,
                )
        finally:
            store.close()

        if payload.get("normalize", False):
            ws = normalize_whitespace(target, write=False)
            hh = fix_heading_hierarchy(ws["xml"], write=False)
            et = fix_empty_topics(hh["xml"], write=False)
            out["normalization"] = {
                "whitespace_changes": ws["changes"],
                "heading_fixes": hh["fixes"],
                "empty_topic_fixes": et["fixes"],
                "preview_xml": et["xml"],
            }
        return JSONResponse(status_code=200, content=out)

    @app.post("/api/autofix/apply")
    async def post_autofix_apply(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        file_path = str(payload.get("file_path") or "").strip()
        if not file_path:
            raise HTTPException(status_code=400, detail="'file_path' is required.")
        target = _resolve_safe_repo_file(file_path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: '{file_path}'")
        rel_fp = target.relative_to(resolved_repo.resolve()).as_posix()
        threshold = float(payload.get("threshold", 0.85))
        actor = str(payload.get("actor") or "autofix")
        repo_id = int(payload.get("repo_id", 1))
        broken_href = str(payload.get("broken_href") or "").strip()

        out: dict[str, Any] = {"file_path": rel_fp, "applied": False}
        if broken_href:
            store = _get_store()
            try:
                res = fix_broken_link(
                    resolved_repo,
                    rel_fp,
                    broken_href,
                    store=store,
                    db_path=resolved_db,
                    threshold=threshold,
                    apply=True,
                    actor=actor,
                    repo_id=repo_id,
                )
            finally:
                store.close()
            out["broken_link_fix"] = res
            out["applied"] = bool(res.get("applied"))

        if payload.get("normalize", False):
            ws = normalize_whitespace(target, write=True)
            hh = fix_heading_hierarchy(target, write=True)
            et = fix_empty_topics(target, write=True)
            out["normalization"] = {
                "whitespace_changes": ws["changes"],
                "heading_fixes": hh["fixes"],
                "empty_topic_fixes": et["fixes"],
            }
            if ws["modified"] or hh["modified"] or et["modified"]:
                out["applied"] = True
        return JSONResponse(status_code=200, content=out)

    @app.get("/api/autofix/history")
    def get_autofix_history(
        repo_id: int | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        return {
            "history": list_autofix_history(resolved_db, repo_id=repo_id, limit=limit)
        }

    # --- Collab endpoints ---
    @app.post("/api/collab/comments")
    async def post_collab_comment(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        try:
            created = add_comment(
                resolved_db,
                topic_id=str(payload.get("topic_id") or ""),
                author=str(payload.get("author") or ""),
                body=str(payload.get("body") or ""),
                anchor=str(payload.get("anchor") or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(status_code=200, content=created)

    @app.get("/api/collab/comments")
    def get_collab_comments(
        topic_id: str | None = Query(default=None),
        include_resolved: bool = Query(default=True),
    ) -> dict[str, Any]:
        return {
            "comments": list_comments(
                resolved_db,
                topic_id=topic_id,
                include_resolved=include_resolved,
            )
        }

    @app.post("/api/collab/comments/resolve")
    async def post_collab_comment_resolve(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict) or payload.get("comment_id") is None:
            raise HTTPException(status_code=400, detail="'comment_id' is required.")
        resolved = resolve_comment(
            resolved_db,
            comment_id=int(payload["comment_id"]),
            resolved_by=str(payload.get("resolved_by") or payload.get("actor") or "human"),
        )
        if resolved is None:
            raise HTTPException(status_code=404, detail=f"Comment {payload['comment_id']} not found.")
        return JSONResponse(status_code=200, content=resolved)

    @app.get("/api/collab/presence")
    def get_collab_presence(
        topic_id: str | None = Query(default=None),
        user: str | None = Query(default=None),
        status: str = Query(default="viewing"),
    ) -> dict[str, Any]:
        if topic_id and user:
            set_presence(topic_id, user, status=status)
        return {"presence": get_presence(topic_id=topic_id)}

    @app.post("/api/collab/lock")
    async def post_collab_lock(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        try:
            res = acquire_lock(
                resolved_db,
                topic_id=str(payload.get("topic_id") or ""),
                user=str(payload.get("user") or ""),
                ttl_seconds=int(payload.get("ttl_seconds", 900)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not res["acquired"]:
            return JSONResponse(status_code=409, content=res)
        return JSONResponse(status_code=200, content=res)

    @app.post("/api/collab/unlock")
    async def post_collab_unlock(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        topic_id = str(payload.get("topic_id") or "").strip()
        if not topic_id:
            raise HTTPException(status_code=400, detail="'topic_id' is required.")
        res = release_lock(
            resolved_db,
            topic_id=topic_id,
            user=str(payload.get("user") or "") or None,
        )
        if not res["released"] and res.get("reason") == "owned_by_another_user":
            return JSONResponse(status_code=403, content=res)
        return JSONResponse(status_code=200, content=res)

    # --- Atomic TXN endpoints ---
    @app.post("/api/txn/ingest")
    async def post_txn_ingest(request: Request) -> JSONResponse:
        files: list[str] | None = None
        try:
            payload = await request.json()
            if isinstance(payload, dict) and payload.get("files") is not None:
                files = [str(f) for f in payload["files"]]
        except Exception:
            pass
        res = atomic_ingest(resolved_repo, resolved_db, files=files)
        status_code = 200 if res.get("committed") else 400
        return JSONResponse(status_code=status_code, content=res)

    @app.post("/api/txn/snapshot")
    async def post_txn_snapshot(request: Request) -> JSONResponse:
        label = ""
        repo_id = 1
        try:
            payload = await request.json()
            if isinstance(payload, dict):
                label = str(payload.get("label") or "")
                repo_id = int(payload.get("repo_id", 1))
        except Exception:
            pass
        snap = create_snapshot(resolved_db, repo_id=repo_id, label=label)
        return JSONResponse(status_code=200, content=snap)

    @app.post("/api/txn/restore")
    async def post_txn_restore(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict) or payload.get("snapshot_id") is None:
            raise HTTPException(status_code=400, detail="'snapshot_id' is required.")
        try:
            res = restore_snapshot(resolved_db, snapshot_id=int(payload["snapshot_id"]))
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return JSONResponse(status_code=200, content=res)

    # --- GraphRAG endpoints ---
    @app.post("/api/rag/index")
    async def post_rag_index(request: Request) -> JSONResponse:
        force_like = False
        try:
            payload = await request.json()
            if isinstance(payload, dict):
                force_like = bool(payload.get("force_like", False))
        except Exception:
            pass
        res = await run_in_threadpool(build_rag_index, resolved_repo, resolved_db, force_like=force_like)
        return JSONResponse(status_code=200, content=res)

    @app.get("/api/rag/search")
    def get_rag_search(
        q: str = Query(..., min_length=1),
        top_k: int = Query(default=5, ge=1, le=50),
        product: str | None = Query(default=None),
        version: str | None = Query(default=None),
        audience: str | None = Query(default=None),
    ) -> dict[str, Any]:
        results = rag_retrieve(
            q,
            resolved_db,
            top_k=top_k,
            product=product,
            version=version,
            audience=audience,
        )
        return {"query": q, "results": results, "count": len(results)}

    @app.post("/api/rag/ask")
    async def post_rag_ask(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")
        query = str(payload.get("query") or payload.get("q") or "").strip()
        if not query:
            raise HTTPException(status_code=400, detail="'query' is required.")
        res = rag_answer(
            query,
            resolved_db,
            top_k=int(payload.get("top_k", 5)),
            product=payload.get("product"),
            version=payload.get("version"),
            audience=payload.get("audience"),
        )
        return JSONResponse(status_code=200, content=res)

    # --- Smart Review endpoints ---
    @app.get("/api/review/readability")
    def get_review_readability() -> dict[str, Any]:
        return analyze_repo_readability(resolved_repo)

    @app.get("/api/review/stale")
    def get_review_stale(days: int = Query(default=180, ge=0)) -> dict[str, Any]:
        items = find_stale_topics(resolved_repo, days=days)
        return {"stale_topics": items, "count": len(items), "days": days}

    @app.get("/api/review/duplicates")
    def get_review_duplicates(
        threshold: float = Query(default=0.8, ge=0.0, le=1.0),
    ) -> dict[str, Any]:
        pairs = find_review_duplicates(resolved_repo, threshold=threshold)
        return {"duplicates": pairs, "count": len(pairs), "threshold": threshold}

    @app.get("/api/review/suggestions")
    def get_review_suggestions(
        stale_days: int = Query(default=180, ge=0),
        readability_min: float = Query(default=50.0),
    ) -> dict[str, Any]:
        items = suggest_fixes(
            resolved_repo,
            db_path=resolved_db,
            stale_days=stale_days,
            readability_min=readability_min,
        )
        return {"suggestions": items, "count": len(items)}

    # --- Guardrails endpoints ---
    @app.get("/api/guardrails")
    async def get_guardrails_endpoint() -> dict[str, Any]:
        rules = load_guardrail_rules(resolved_repo)
        audit = load_guardrail_audit(resolved_repo)
        if audit is None:
            audit = await run_in_threadpool(scan_repo_guardrails, resolved_repo, rules)
        llm_cfg = _load_active_llm_config()
        provider_val = llm_cfg.provider.value if hasattr(llm_cfg.provider, "value") else str(llm_cfg.provider)
        return {
            "rules": rules,
            "audit": audit,
            "provider": provider_val,
        }

    @app.post("/api/guardrails/save-audit")
    async def post_guardrails_save_audit(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("rules"), list):
            raise HTTPException(status_code=400, detail="Request body must contain a 'rules' list.")
        try:
            saved_rules = save_guardrail_rules(resolved_repo, payload["rules"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        audit = await run_in_threadpool(scan_repo_guardrails, resolved_repo, saved_rules)
        actor = str(payload.get("actor") or "human")
        _record_activity(
            resolved_db,
            action="Policy Updated",
            change_id="GUARDRAILS",
            actor=actor,
            approved=True,
            ai_suggestion=(
                f"Guardrail ruleset saved ({len(saved_rules)} rules) and audited "
                f"{audit['topics_scanned']} topics: gate={audit['pr_gate_status']} "
                f"({audit['block_count']} block, {audit['warn_count']} warn)"
            ),
            details={
                "rules_total": len(saved_rules),
                "topics_scanned": audit["topics_scanned"],
                "block_count": audit["block_count"],
                "warn_count": audit["warn_count"],
                "pr_gate_status": audit["pr_gate_status"],
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "saved": True,
                "rules": saved_rules,
                "audit": audit,
                "pr_gate_status": audit["pr_gate_status"],
            },
        )

    @app.post("/api/guardrails/extract")
    async def post_guardrails_extract(request: Request) -> JSONResponse:
        llm_cfg = _load_active_llm_config()
        provider_val = llm_cfg.provider.value if hasattr(llm_cfg.provider, "value") else str(llm_cfg.provider)
        if provider_val in {"rule_based", "rule-based", "rule-based-offline"}:
            raise HTTPException(
                status_code=400,
                detail="Styleguide extraction is disabled when Settings.provider is 'rule-based-offline'.",
            )

        content_type = (request.headers.get("content-type") or "").lower()
        filename = "styleguide.md"
        raw_bytes: bytes = b""

        if "multipart/form-data" in content_type:
            raw_ct = request.headers.get("content-type") or ""
            raw_body = await request.body()
            msg = BytesParser(policy=email_default_policy).parsebytes(
                f"Content-Type: {raw_ct}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + raw_body
            )
            found_part = None
            for part in msg.iter_parts():
                if part.get_param("name", header="content-disposition") == "file":
                    found_part = part
                    break
            if found_part is None:
                raise HTTPException(status_code=400, detail="Missing 'file' upload in multipart form.")
            filename = found_part.get_filename() or filename
            payload_bytes = found_part.get_payload(decode=True)
            if payload_bytes is None:
                text_payload = found_part.get_content()
                raw_bytes = text_payload.encode("utf-8") if isinstance(text_payload, str) else bytes(text_payload)
            else:
                raw_bytes = payload_bytes
        else:
            try:
                body = await request.json()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid request body: {exc}") from exc
            if not isinstance(body, dict) or "content" not in body:
                raise HTTPException(status_code=400, detail="Request must be multipart file upload or JSON with 'content'.")
            filename = str(body.get("filename") or filename)
            raw_bytes = str(body.get("content") or "").encode("utf-8")

        ext = Path(filename).suffix.lower()
        if ext not in {".pdf", ".md"}:
            raise HTTPException(status_code=400, detail="Only .pdf and .md styleguide files are supported.")

        decoded_text = raw_bytes.decode("utf-8", errors="ignore")
        if ext == ".pdf":
            # Extract printable text segments from PDF stream if uncompressed/text-bearing.
            printable = re.findall(r"[A-Za-z0-9`'\".:,;/_\- ]{6,}", decoded_text)
            if printable:
                decoded_text = "\n".join(printable)

        extracted = await run_in_threadpool(extract_rules_from_styleguide_text, decoded_text, filename)
        return JSONResponse(
            status_code=200,
            content={
                "rules": extracted,
                "source_file": filename,
                "provider": provider_val,
                "requires_approval": True,
            },
        )

    app.state.bot_config = load_bot_config(repo_path=resolved_repo)
    app.include_router(create_bot_router(repo_path=resolved_repo, db_path=resolved_db))

    return app


app = create_app()
