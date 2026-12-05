"""FastAPI backend for DocGraph Dashboard and API."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from docgraph.editor import apply_change
from docgraph.graph.store import GraphStore
from docgraph.impact import analyze_impact
from docgraph.intent import IntentValidationError, parse_change_dict, parse_change_yaml
from docgraph.mcp import find_orphans as mcp_find_orphans
from docgraph.mcp import get_topic_graph
from docgraph.placement import compute_text_similarity, suggest_placement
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


def create_app(
    repo_path: Path | str | None = None,
    db_path: Path | str | None = None,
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

    def _get_store() -> GraphStore:
        return GraphStore(resolved_db)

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
            sliced = all_topics[offset : offset + limit]
            return {"total": total, "topics": sliced}
        finally:
            store.close()

    @app.get("/api/graph")
    def get_graph(
        topic_id: str | None = Query(default=None),
        hops: int = Query(default=2, ge=0, le=10),
        direction: str = Query(default="both"),
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> dict[str, Any]:
        if topic_id and topic_id.strip():
            return get_topic_graph(
                topic_id.strip(),
                repo_path=resolved_repo,
                db_path=resolved_db,
                hops=hops,
                direction=direction,
            )

        store = _get_store()
        try:
            topics = store.get_topics()[:limit]
            remaining = max(0, limit - len(topics))
            maps = store.get_maps()[:remaining] if remaining > 0 else []

            nodes: list[dict[str, Any]] = []
            node_keys: set[str] = set()

            for t in topics:
                node_keys.add(t["key"])
                nodes.append({"node_type": "topic", **t})
            for m in maps:
                node_keys.add(m["key"])
                nodes.append({"node_type": "map", **m})

            all_edges = store.get_edges()
            edges = [
                e
                for e in all_edges
                if e.get("source_key") in node_keys and e.get("target_key") in node_keys
            ]

            return {
                "start_keys": [],
                "visited_keys": sorted(node_keys),
                "nodes": nodes,
                "edges": edges,
            }
        finally:
            store.close()

    @app.post("/api/impact")
    async def post_impact(request: Request) -> JSONResponse:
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

        store = _get_store()
        try:
            report = analyze_impact(store, intent, repo_path=resolved_repo)
        finally:
            store.close()

        result = apply_change(
            resolved_repo,
            intent,
            report,
            dry_run=dry_run,
            create_pr=create_pr,
            approve_conref_sources=approve_conref_sources,
        )
        return JSONResponse(status_code=200, content=result.to_dict())

    @app.get("/api/health")
    def get_health() -> dict[str, Any]:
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

            topics = store.get_topics()
            duplicates: list[dict[str, Any]] = []
            for i in range(len(topics)):
                t1 = topics[i]
                text1 = f"{t1.get('title', '')} {t1.get('shortdesc', '')}".strip()
                if not text1:
                    continue
                for j in range(i + 1, len(topics)):
                    t2 = topics[j]
                    text2 = f"{t2.get('title', '')} {t2.get('shortdesc', '')}".strip()
                    if not text2:
                        continue
                    sim = compute_text_similarity(text1, text2)
                    if sim > 0.85:
                        duplicates.append(
                            {
                                "topic_a": t1.get("key"),
                                "topic_b": t2.get("key"),
                                "similarity": round(sim, 4),
                            }
                        )

            all_keys = store.get_keys()
            keyref_edges = store.get_edges(edge_type="KEYREFS")
            referenced_keys: set[str] = set()
            for edge in keyref_edges:
                target = edge.get("target_key") or ""
                if target:
                    referenced_keys.add(target)
                meta = edge.get("metadata") or {}
                if isinstance(meta, dict) and meta.get("keyname"):
                    referenced_keys.add(str(meta["keyname"]))

            unused_keys = [
                k
                for k in all_keys
                if k.get("keyname") not in referenced_keys
                and f"key:{k.get('keyname')}" not in referenced_keys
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

    @app.get("/api/placement")
    def get_placement(new_topic: str = Query(...)) -> dict[str, Any]:
        store = _get_store()
        try:
            proposal = suggest_placement(store, new_topic, repo_path=resolved_repo)
            return proposal.to_dict()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            store.close()

    return app


app = create_app()
