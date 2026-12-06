"""FastAPI GitHub & GitLab webhook PR bot, RBAC enforcement, and SQLite bot_runs store."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import hmac
import inspect
import json
from pathlib import Path
import posixpath
import re
import shlex
import sqlite3
import threading
from typing import Any, Callable
import urllib.parse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
import httpx

from docgraph.auth import submit_approval
from docgraph.bot.config import BotConfig, load_bot_config
from docgraph.bot.models import BotCommentCommand, BotImpactSummary, BotRunRecord, BotRunStatus
from docgraph.graph.models import EdgeType, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.indexer.indexer import DITA_EXTENSIONS, RepoIndexer
from docgraph.parser.dita_parser import safe_parse_dita_file
from docgraph.parser.models import ParsedMap, ParsedTopic
from docgraph.publish import build_impacted_maps
from docgraph.validator.models import IssueCode
from docgraph.validator.validator import DitaValidator

_SUPPORTED_PR_ACTIONS_GITHUB: frozenset[str] = frozenset({"opened", "synchronize", "reopened"})
_SUPPORTED_MR_ACTIONS_GITLAB: frozenset[str] = frozenset({"open", "update", "reopen"})
_COMMAND_RE = re.compile(r"^\s*/docgraph\s+(approve|reject)(?:\s+(.*))?$", re.IGNORECASE)


def verify_github_signature(
    raw_body: bytes,
    signature_header: str | None,
    secret: str,
) -> bool:
    """Verify GitHub X-Hub-Signature-256 HMAC-SHA256 digest using constant-time compare."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if not provided.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(provided, expected)


def verify_gitlab_token(
    token_header: str | None,
    expected_token: str,
) -> bool:
    """Verify GitLab X-Gitlab-Token header using constant-time compare."""
    if not expected_token or not token_header:
        return False
    return hmac.compare_digest(token_header, expected_token)


def parse_bot_command(comment_body: str) -> BotCommentCommand | None:
    """Parse `/docgraph approve` or `/docgraph reject <topic>` from a PR/MR comment."""
    if not comment_body:
        return None
    for line in comment_body.splitlines():
        match = _COMMAND_RE.match(line.strip())
        if not match:
            continue
        cmd = match.group(1).lower()
        rest = (match.group(2) or "").strip()
        if cmd == "approve":
            approve_conrefs = "--conrefs" in rest.lower() or "conrefs" in rest.lower().split()
            return BotCommentCommand(command="approve", approve_conrefs=approve_conrefs)
        if cmd == "reject":
            if not rest:
                return None
            try:
                tokens = shlex.split(rest)
            except ValueError:
                tokens = rest.split()
            if not tokens:
                return None
            topic = tokens[0].strip("`\"'")
            if not topic:
                return None
            return BotCommentCommand(command="reject", topic=topic)
    return None


def format_impact_comment(
    summary: BotImpactSummary | dict[str, Any],
    pr_number: int,
    dashboard_base_url: str = "http://localhost:5173",
    *,
    approved_impact: bool = False,
    approved_conrefs: bool = False,
) -> str:
    """Render the canonical DocGraph Impact markdown checklist comment for a PR/MR."""
    parsed = (
        summary
        if isinstance(summary, BotImpactSummary)
        else BotImpactSummary.model_validate(summary or {})
    )
    impact_box = "x" if approved_impact else " "
    conref_box = "x" if approved_conrefs else " "
    base = (dashboard_base_url or "http://localhost:5173").rstrip("/")
    lines = [
        "DocGraph Impact",
        f"- Impacted: {parsed.impacted_topics} topics, {parsed.impacted_links} links",
        f"- Broken links: {parsed.broken_links}",
        f"- Deprecated in active map: {parsed.deprecated_in_active_map}",
        f"- Conrefs need review: {parsed.conrefs_need_review}",
    ]
    if parsed.build_summary:
        lines.append(f"- {parsed.build_summary}")
    lines.extend(
        [
            f"- [{impact_box}] Approve Impact",
            f"- [{conref_box}] Approve Conrefs",
            f"[View Graph in Dashboard]({base}/?pr={pr_number})",
        ]
    )
    return "\n".join(lines)


def _is_dita_file(path_str: str) -> bool:
    return Path(path_str).suffix.lower() in DITA_EXTENSIONS


def _is_external_href(href: str, scope: str | None) -> bool:
    if (scope or "").strip().lower() == "external":
        return True
    lower = (href or "").strip().lower()
    if "://" in lower:
        return True
    return lower.startswith(("mailto:", "tel:", "javascript:", "urn:"))


def _is_active_map_file(file_path: str, status: str) -> bool:
    if posixpath.basename(file_path).lower().startswith("archive-"):
        return False
    return (status or "").strip().lower() != "archived"


def _is_within_repo(repo: Path, rel_target: str) -> bool:
    if not rel_target or rel_target.startswith(".."):
        return False
    candidate = (repo / rel_target).resolve()
    try:
        candidate.relative_to(repo.resolve())
    except ValueError:
        return False
    return candidate.is_file()


def _topic_has_target_id(topic: ParsedTopic, target_id: str) -> bool:
    if "/" in target_id:
        req_topic_id, req_elem_id = target_id.split("/", 1)
        if req_topic_id and req_topic_id != ".":
            if topic.id != req_topic_id and req_topic_id not in topic.element_ids:
                return False
        if req_elem_id:
            return req_elem_id in topic.element_ids
        return True
    return target_id == topic.id or target_id in topic.element_ids


def analyze_changed_files_targeted(
    repo_path: Path | str,
    db_path: Path | str,
    changed_files: list[str],
) -> BotImpactSummary:
    """Incrementally index ONLY changed DITA files and compute targeted impact + validation."""
    repo = Path(repo_path).resolve()
    db = Path(db_path).resolve()

    normalized_changed: list[str] = []
    seen_changed: set[str] = set()
    for raw in changed_files:
        norm = normalize_path(raw)
        if not norm or norm == "." or norm.startswith(".."):
            continue
        if _is_dita_file(norm) and norm not in seen_changed:
            seen_changed.add(norm)
            normalized_changed.append(norm)
    normalized_changed.sort()

    if not normalized_changed:
        return BotImpactSummary()

    # Targeted incremental indexing on ONLY the changed DITA files (never full repo scan).
    indexer = RepoIndexer(repo_path=repo, db_path=db)
    index_result = indexer.update_files(normalized_changed)

    malformed_files: set[str] = set(index_result.skipped_files)
    parse_errors: list[dict[str, Any]] = [
        {"file_path": e.file_path, "error": e.error} for e in index_result.errors
    ]

    changed_topics: dict[str, ParsedTopic] = {}
    changed_maps: dict[str, ParsedMap] = {}
    direct_targets: set[str] = set()
    for rel_path in normalized_changed:
        if rel_path in malformed_files:
            continue
        full = repo / rel_path
        if not full.is_file():
            continue
        parsed, err = safe_parse_dita_file(full, root_dir=repo)
        if err is not None or parsed is None:
            malformed_files.add(rel_path)
            continue
        if isinstance(parsed, ParsedTopic):
            changed_topics[rel_path] = parsed
            for xref in parsed.xrefs:
                if xref.target_file and not _is_external_href(xref.href, xref.scope):
                    direct_targets.add(_resolve_target_path(rel_path, xref.target_file))
            for conref in parsed.conrefs:
                if conref.target_file:
                    direct_targets.add(_resolve_target_path(rel_path, conref.target_file))
        elif isinstance(parsed, ParsedMap):
            changed_maps[rel_path] = parsed
            for ref in parsed.topicrefs:
                if ref.href and not _is_external_href(ref.href, ref.scope):
                    href_file = ref.href.split("#", 1)[0]
                    if href_file:
                        direct_targets.add(_resolve_target_path(rel_path, href_file))

    changed_set = set(normalized_changed)
    broken_link_details: list[dict[str, Any]] = []
    seen_broken: set[tuple[str, str, int, str]] = set()

    def _add_broken(code: str, file_path: str, line: int, message: str, target: str) -> None:
        key = (code, file_path, line, target)
        if key not in seen_broken:
            seen_broken.add(key)
            broken_link_details.append(
                {
                    "code": code,
                    "file_path": file_path,
                    "line": line,
                    "message": message,
                    "target": target,
                }
            )

    for err in index_result.errors:
        _add_broken("invalid_xml", err.file_path, 0, err.error, err.file_path)

    deprecated_details: list[dict[str, Any]] = []
    seen_deprecated: set[tuple[str, str]] = set()
    conref_items: set[tuple[str, str, str, int]] = set()
    conref_files: set[str] = set()

    _broken_codes = {
        IssueCode.INVALID_XML.value,
        IssueCode.BROKEN_XREF.value,
        IssueCode.UNDEFINED_KEYREF.value,
        IssueCode.MISSING_CONREF_ID.value,
    }

    with GraphStore(db) as store:
        neighbor_files = store.get_1hop_neighbor_files(normalized_changed)
        scoped_files = sorted(
            {
                f
                for f in (changed_set | neighbor_files | direct_targets)
                if f and not f.startswith("..") and _is_dita_file(f) and (repo / f).is_file()
            }
        )

        validator = DitaValidator(repo, store=store)
        validator.discover_files = lambda: scoped_files  # type: ignore[method-assign]
        val_report = validator.validate()

        for issue in val_report.issues:
            norm_fp = normalize_path(issue.file_path)
            norm_tgt = normalize_path(issue.target) if issue.target else ""
            if issue.code in _broken_codes:
                if norm_fp in changed_set:
                    _add_broken(
                        issue.code,
                        norm_fp,
                        int(issue.line or 0),
                        issue.message,
                        issue.target,
                    )
            elif issue.code == IssueCode.DEPRECATED_IN_ACTIVE_MAP.value:
                if norm_fp in changed_set or norm_tgt in changed_set:
                    dep_key = (norm_fp, norm_tgt)
                    if dep_key not in seen_deprecated:
                        seen_deprecated.add(dep_key)
                        deprecated_details.append(
                            {
                                "map_file": norm_fp,
                                "target_file": norm_tgt,
                                "line": int(issue.line or 0),
                                "message": issue.message,
                            }
                        )

        # Flag outgoing conrefs on changed topics and incoming CONREFS edges targeting changed files
        for topic in changed_topics.values():
            for conref in topic.conrefs:
                conref_files.add(topic.file_path)
                resolved_target = (
                    _resolve_target_path(topic.file_path, conref.target_file)
                    if conref.target_file
                    else topic.file_path
                )
                conref_items.add(
                    (
                        topic.file_path,
                        resolved_target,
                        conref.conref_target_id or "",
                        conref.line,
                    )
                )

        for edge in store.get_edges(edge_type=EdgeType.CONREFS):
            tgt_file = GraphStore._extract_file_path_from_key(str(edge.get("target") or ""))
            src_file = normalize_path(
                str(edge.get("source_file") or "")
                or GraphStore._extract_file_path_from_key(str(edge.get("source") or ""))
            )
            if tgt_file in changed_set or src_file in changed_set:
                conref_files.add(src_file or tgt_file)
                conref_items.add(
                    (
                        src_file,
                        tgt_file,
                        str(edge.get("target_element_id") or ""),
                        int(edge.get("line") or 0),
                    )
                )

        # Compute impacted_topics & impacted_links via GraphStore.traverse from changed nodes
        seed_keys: set[str] = set()
        changed_map_keys: set[str] = set()
        all_maps_by_fp: dict[str, list[dict[str, Any]]] = {}
        for m in store.get_maps():
            mfp = normalize_path(str(m.get("file_path") or ""))
            if mfp:
                all_maps_by_fp.setdefault(mfp, []).append(m)

        for fp in normalized_changed:
            for t in store.get_topics(file_path=fp):
                seed_keys.add(str(t["node_key"]))
            for m in all_maps_by_fp.get(fp, []):
                mk = str(m["node_key"])
                seed_keys.add(mk)
                changed_map_keys.add(mk)

        impacted_topic_files: set[str] = set(changed_topics.keys())
        impacted_edge_ids: set[int] = set()

        for sk in sorted(seed_keys):
            in_res = store.traverse(sk, max_hops=5, direction="in")
            for edge in in_res["edges"]:
                impacted_edge_ids.add(int(edge["id"]))
            for node in in_res["nodes"]:
                if node.get("node_type") == "topic" and node.get("file_path"):
                    impacted_topic_files.add(normalize_path(str(node["file_path"])))

            out_res = store.traverse(sk, max_hops=1, direction="out")
            for edge in out_res["edges"]:
                impacted_edge_ids.add(int(edge["id"]))
            for node in out_res["nodes"]:
                if node.get("node_type") == "topic" and node.get("file_path"):
                    impacted_topic_files.add(normalize_path(str(node["file_path"])))

        if changed_map_keys:
            defined_in_changed = {
                str(k["key_name"]).strip()
                for k in store.get_keys()
                if str(k.get("map_node_key") or "") in changed_map_keys
            }
            if defined_in_changed:
                for edge in store.get_edges(edge_type=EdgeType.KEYREFS):
                    kr_base = str(edge.get("target") or "").split("/", 1)[0].strip()
                    if kr_base in defined_in_changed:
                        impacted_edge_ids.add(int(edge["id"]))
                        src_fp = normalize_path(
                            str(edge.get("source_file") or "")
                            or GraphStore._extract_file_path_from_key(str(edge.get("source") or ""))
                        )
                        if src_fp and src_fp.endswith(".dita"):
                            impacted_topic_files.add(src_fp)

        all_edges = store.get_edges()
        for edge in all_edges:
            if edge.get("edge_type") == EdgeType.KEYREFS.value:
                continue
            tgt_fp = GraphStore._extract_file_path_from_key(str(edge.get("target") or ""))
            src_fp = normalize_path(
                str(edge.get("source_file") or "")
                or GraphStore._extract_file_path_from_key(str(edge.get("source") or ""))
            )
            if tgt_fp in changed_set or src_fp in changed_set:
                impacted_edge_ids.add(int(edge["id"]))
                if src_fp.endswith(".dita"):
                    impacted_topic_files.add(src_fp)
                if tgt_fp.endswith(".dita"):
                    impacted_topic_files.add(tgt_fp)

    return BotImpactSummary(
        impacted_topics=len(impacted_topic_files),
        impacted_links=len(impacted_edge_ids),
        broken_links=len(broken_link_details),
        deprecated_in_active_map=len(deprecated_details),
        conrefs_need_review=len(conref_items),
        changed_dita_files=normalized_changed,
        impacted_topic_files=sorted(impacted_topic_files),
        conref_files=sorted(f for f in conref_files if f),
        broken_link_details=broken_link_details,
        deprecated_details=deprecated_details,
        parse_errors=parse_errors,
    )


class GitProviderClient:
    """Async httpx client for GitHub and GitLab PR/MR file lists and comments."""

    def __init__(
        self,
        config: BotConfig | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or load_bot_config()
        self._http_client = http_client
        self._transport = transport

    def _github_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "DocGraph-PR-Bot/2.0",
        }
        token = self.config.get_github_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _gitlab_headers(self) -> dict[str, str]:
        headers = {"User-Agent": "DocGraph-PR-Bot/2.0"}
        token = self.config.get_gitlab_api_token()
        if token:
            headers["PRIVATE-TOKEN"] = token
        return headers

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        async def _send(client: httpx.AsyncClient) -> httpx.Response:
            if method.upper() == "GET":
                return await client.get(url, headers=headers, params=params)
            if method.upper() == "POST":
                return await client.post(url, headers=headers, json=json_body)
            return await client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
            )

        if self._http_client is not None:
            resp = await _send(self._http_client)
            resp.raise_for_status()
            return resp
        async with httpx.AsyncClient(transport=self._transport, timeout=30.0) as client:
            resp = await _send(client)
            resp.raise_for_status()
            return resp

    async def fetch_github_pr_files(self, repo: str, pr_number: int) -> list[str]:
        """Fetch changed file paths from GitHub `/repos/{owner}/{repo}/pulls/{number}/files`."""
        base = self.config.get_github_api_base()
        url = f"{base}/repos/{repo}/pulls/{pr_number}/files"
        collected: list[str] = []
        seen: set[str] = set()
        page = 1
        while page <= 20:
            resp = await self._request(
                "GET",
                url,
                headers=self._github_headers(),
                params={"per_page": 100, "page": page},
            )
            items = resp.json()
            if not isinstance(items, list) or not items:
                break
            page_files: list[str] = []
            for item in items:
                if isinstance(item, dict):
                    fn = str(item.get("filename") or item.get("path") or "").strip()
                    if fn:
                        page_files.append(fn)
                elif isinstance(item, str) and item.strip():
                    page_files.append(item.strip())
            new_in_page = [f for f in page_files if f not in seen]
            if not new_in_page:
                break
            for f in new_in_page:
                seen.add(f)
                collected.append(f)
            if len(items) < 100 or len(items) > 100:
                break
            page += 1
        return collected

    async def post_github_pr_comment(
        self,
        repo: str,
        pr_number: int,
        body: str,
    ) -> dict[str, Any]:
        """Post a comment on a GitHub PR via `/repos/{owner}/{repo}/issues/{number}/comments`."""
        base = self.config.get_github_api_base()
        url = f"{base}/repos/{repo}/issues/{pr_number}/comments"
        resp = await self._request(
            "POST",
            url,
            headers=self._github_headers(),
            json_body={"body": body},
        )
        data = resp.json()
        return data if isinstance(data, dict) else {"status": "posted"}

    async def fetch_gitlab_mr_changes(self, project_id: str | int, mr_iid: int) -> list[str]:
        """Fetch changed file paths from GitLab `/projects/{id}/merge_requests/{iid}/changes`."""
        base = self.config.get_gitlab_api_base()
        encoded_id = urllib.parse.quote(str(project_id), safe="")
        url = f"{base}/projects/{encoded_id}/merge_requests/{mr_iid}/changes"
        resp = await self._request("GET", url, headers=self._gitlab_headers())
        data = resp.json()
        changes = data.get("changes", []) if isinstance(data, dict) else []
        collected: list[str] = []
        seen: set[str] = set()
        for item in changes:
            if not isinstance(item, dict):
                continue
            path = str(item.get("new_path") or item.get("old_path") or "").strip()
            if path and path not in seen:
                seen.add(path)
                collected.append(path)
        return collected

    async def post_gitlab_mr_comment(
        self,
        project_id: str | int,
        mr_iid: int,
        body: str,
    ) -> dict[str, Any]:
        """Post a note on a GitLab MR via `/projects/{id}/merge_requests/{iid}/notes`."""
        base = self.config.get_gitlab_api_base()
        encoded_id = urllib.parse.quote(str(project_id), safe="")
        url = f"{base}/projects/{encoded_id}/merge_requests/{mr_iid}/notes"
        resp = await self._request(
            "POST",
            url,
            headers=self._gitlab_headers(),
            json_body={"body": body},
        )
        data = resp.json()
        return data if isinstance(data, dict) else {"status": "posted"}

    async def get_changed_files(
        self,
        provider: str,
        repo: str,
        pr_number: int,
        *,
        project_id: str | int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> list[str]:
        """Fetch changed files for GitHub PR or GitLab MR (with optional configured payload fallback)."""
        if self.config.allow_payload_fallback and isinstance(payload, dict):
            raw_files = payload.get("changed_files") or payload.get("files")
            if isinstance(raw_files, list) and raw_files:
                return [str(f).strip() for f in raw_files if str(f).strip()]
        if provider == "gitlab":
            return await self.fetch_gitlab_mr_changes(project_id or repo, pr_number)
        return await self.fetch_github_pr_files(repo, pr_number)

    async def post_comment(
        self,
        provider: str,
        repo: str,
        pr_number: int,
        body: str,
        *,
        project_id: str | int | None = None,
    ) -> dict[str, Any]:
        """Post a markdown comment to a GitHub PR or GitLab MR."""
        if provider == "gitlab":
            return await self.post_gitlab_mr_comment(project_id or repo, pr_number, body)
        return await self.post_github_pr_comment(repo, pr_number, body)


class BotRunStore:
    """SQLite persistence helper for the `bot_runs` table inside docgraph.db."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        self._ensure_schema(conn)
        return conn

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    pr_number INTEGER NOT NULL,
                    title TEXT DEFAULT '',
                    author TEXT DEFAULT '',
                    changed_files_json TEXT DEFAULT '[]',
                    excluded_topics_json TEXT DEFAULT '[]',
                    impact_summary_json TEXT DEFAULT '{}',
                    comment_markdown TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'analyzed',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_bot_runs_pr ON bot_runs(provider, repo, pr_number)"
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> BotRunRecord:
        d = dict(row)
        try:
            changed_files = json.loads(d.get("changed_files_json") or "[]")
        except json.JSONDecodeError:
            changed_files = []
        try:
            excluded_topics = json.loads(d.get("excluded_topics_json") or "[]")
        except json.JSONDecodeError:
            excluded_topics = []
        try:
            impact_summary = json.loads(d.get("impact_summary_json") or "{}")
        except json.JSONDecodeError:
            impact_summary = {}

        return BotRunRecord(
            id=int(d["id"]),
            provider=str(d["provider"]),
            repo=str(d["repo"]),
            pr_number=int(d["pr_number"]),
            title=str(d.get("title") or ""),
            author=str(d.get("author") or ""),
            changed_files=changed_files if isinstance(changed_files, list) else [],
            excluded_topics=excluded_topics if isinstance(excluded_topics, list) else [],
            impact_summary=impact_summary if isinstance(impact_summary, dict) else {},
            comment_markdown=str(d.get("comment_markdown") or ""),
            status=str(d.get("status") or BotRunStatus.ANALYZED.value),
            created_at=str(d.get("created_at") or ""),
            updated_at=str(d.get("updated_at") or ""),
        )

    def upsert_run(
        self,
        *,
        provider: str,
        repo: str,
        pr_number: int,
        title: str = "",
        author: str = "",
        changed_files: list[str] | None = None,
        excluded_topics: list[str] | None = None,
        impact_summary: dict[str, Any] | None = None,
        comment_markdown: str = "",
        status: str = BotRunStatus.ANALYZED.value,
    ) -> BotRunRecord:
        """Insert or update the latest bot_runs entry for (provider, repo, pr_number)."""
        now = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            existing = conn.execute(
                """
                SELECT * FROM bot_runs
                WHERE provider = ? AND repo = ? AND pr_number = ?
                ORDER BY id DESC LIMIT 1
                """,
                (provider, repo, pr_number),
            ).fetchone()

            if existing is not None:
                prev = self._row_to_record(existing)
                eff_excluded = (
                    excluded_topics if excluded_topics is not None else prev.excluded_topics
                )
                eff_changed = changed_files if changed_files is not None else prev.changed_files
                eff_summary = impact_summary if impact_summary is not None else prev.impact_summary
                eff_title = title or prev.title
                eff_author = author or prev.author
                eff_comment = comment_markdown if comment_markdown else prev.comment_markdown
                with conn:
                    conn.execute(
                        """
                        UPDATE bot_runs
                        SET title = ?, author = ?, changed_files_json = ?,
                            excluded_topics_json = ?, impact_summary_json = ?,
                            comment_markdown = ?, status = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            eff_title,
                            eff_author,
                            json.dumps(eff_changed),
                            json.dumps(eff_excluded),
                            json.dumps(eff_summary),
                            eff_comment,
                            status,
                            now,
                            prev.id,
                        ),
                    )
                row = conn.execute("SELECT * FROM bot_runs WHERE id = ?", (prev.id,)).fetchone()
                assert row is not None
                return self._row_to_record(row)

            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO bot_runs (
                        provider, repo, pr_number, title, author,
                        changed_files_json, excluded_topics_json, impact_summary_json,
                        comment_markdown, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        provider,
                        repo,
                        pr_number,
                        title,
                        author,
                        json.dumps(changed_files or []),
                        json.dumps(excluded_topics or []),
                        json.dumps(impact_summary or {}),
                        comment_markdown,
                        status,
                        now,
                        now,
                    ),
                )
                run_id = cur.lastrowid
            row = conn.execute("SELECT * FROM bot_runs WHERE id = ?", (run_id,)).fetchone()
            assert row is not None
            return self._row_to_record(row)
        finally:
            conn.close()

    def get_run(
        self,
        pr_number: int,
        *,
        provider: str | None = None,
        repo: str | None = None,
    ) -> BotRunRecord | None:
        """Return the latest bot_runs entry matching pr_number (and optional provider/repo)."""
        if not self.db_path.exists():
            return None
        conn = self._connect()
        try:
            clauses = ["pr_number = ?"]
            params: list[Any] = [pr_number]
            if provider:
                clauses.append("provider = ?")
                params.append(provider)
            if repo:
                clauses.append("repo = ?")
                params.append(repo)
            where = " AND ".join(clauses)
            row = conn.execute(
                f"SELECT * FROM bot_runs WHERE {where} ORDER BY id DESC LIMIT 1",
                params,
            ).fetchone()
            return self._row_to_record(row) if row is not None else None
        finally:
            conn.close()

    def list_runs(
        self,
        *,
        limit: int = 100,
        provider: str | None = None,
        repo: str | None = None,
        status: str | None = None,
        pr_number: int | None = None,
    ) -> list[BotRunRecord]:
        """List recorded PR bot runs ordered newest first."""
        if not self.db_path.exists():
            return []
        conn = self._connect()
        try:
            clauses: list[str] = []
            params: list[Any] = []
            if provider:
                clauses.append("provider = ?")
                params.append(provider)
            if repo:
                clauses.append("repo = ?")
                params.append(repo)
            if status:
                clauses.append("status = ?")
                params.append(status)
            if pr_number is not None:
                clauses.append("pr_number = ?")
                params.append(pr_number)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(limit)
            rows = conn.execute(
                f"SELECT * FROM bot_runs {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_record(r) for r in rows]
        finally:
            conn.close()

    def add_excluded_topic(
        self,
        *,
        pr_number: int,
        topic: str,
        provider: str | None = None,
        repo: str | None = None,
    ) -> BotRunRecord:
        """Append topic to excluded_topics for a PR run (creating a stub run if absent)."""
        existing = self.get_run(pr_number, provider=provider, repo=repo)
        clean_topic = topic.strip()
        if existing is None:
            return self.upsert_run(
                provider=provider or "github",
                repo=repo or "unknown/repo",
                pr_number=pr_number,
                excluded_topics=[clean_topic] if clean_topic else [],
                status=BotRunStatus.ANALYZED.value,
            )
        excluded = list(existing.excluded_topics)
        if clean_topic and clean_topic not in excluded:
            excluded.append(clean_topic)
        return self.upsert_run(
            provider=existing.provider,
            repo=existing.repo,
            pr_number=existing.pr_number,
            excluded_topics=excluded,
            status=existing.status,
        )


def _record_bot_activity(
    db_path: Path,
    *,
    action: str,
    change_id: str,
    actor: str,
    approved: bool,
    ai_suggestion: str = "",
    human_override: str = "",
    details: dict[str, Any] | None = None,
) -> None:
    """Record a bot approval or rejection in the shared activity_log table."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    try:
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
            conn.execute(
                """
                INSERT INTO activity_log (
                    timestamp, action, change_id, actor, approved,
                    ai_suggestion, human_override, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(),
                    action,
                    change_id,
                    actor,
                    1 if approved else 0,
                    ai_suggestion,
                    human_override,
                    json.dumps(details or {}),
                ),
            )
    finally:
        conn.close()


def _topic_matches_excluded(file_path: str, excluded_topics: list[str]) -> bool:
    """Return True if file_path matches any excluded topic string."""
    norm_fp = normalize_path(file_path)
    base_fp = posixpath.basename(norm_fp)
    stem_fp = Path(norm_fp).stem
    for exc in excluded_topics:
        norm_exc = normalize_path(exc)
        if not norm_exc:
            continue
        if norm_exc == norm_fp or norm_exc == base_fp or exc.strip() == stem_fp:
            return True
    return False


def _default_safe_apply(
    repo_path: Path,
    db_path: Path,
    run: BotRunRecord,
    *,
    approve_conrefs: bool = False,
) -> dict[str, Any]:
    """Default safe post-approval apply handler: sync approved non-excluded DITA files."""
    approved_files: list[str] = []
    skipped_excluded: list[str] = []
    for f in run.changed_files:
        norm = normalize_path(f)
        if _topic_matches_excluded(norm, run.excluded_topics):
            skipped_excluded.append(norm)
            continue
        if _is_dita_file(norm):
            approved_files.append(norm)

    if approved_files and repo_path.exists():
        RepoIndexer(repo_path=repo_path, db_path=db_path).update_files(approved_files)

    return {
        "applied_files": approved_files,
        "excluded_files": skipped_excluded,
        "conrefs_approved": approve_conrefs,
    }


def get_git_client(request: Request) -> GitProviderClient:
    """FastAPI dependency returning the app's configured GitProviderClient."""
    client = getattr(request.app.state, "bot_git_client", None)
    if client is not None:
        return client
    cfg = getattr(request.app.state, "bot_config", None) or load_bot_config()
    return GitProviderClient(cfg)


def _resolve_repo_db_defaults(
    repo_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> tuple[Path, Path]:
    repo = Path(repo_path).resolve() if repo_path is not None else Path(".").resolve()
    db = Path(db_path).resolve() if db_path is not None else (repo / ".docgraph" / "docgraph.db")
    return repo, db


def create_bot_router(
    repo_path: Path | str | None = None,
    db_path: Path | str | None = None,
    *,
    config: BotConfig | None = None,
    git_client: GitProviderClient | None = None,
    rbac_resolver: Callable[[str], str] | None = None,
    analyzer: Callable[[Path, Path, list[str]], Any] | None = None,
    apply_handler: Callable[..., Any] | None = None,
) -> APIRouter:
    """Create the DocGraph PR bot APIRouter with webhook and dashboard endpoints."""
    resolved_repo, resolved_db = _resolve_repo_db_defaults(repo_path, db_path)
    active_config = config or load_bot_config(repo_path=resolved_repo)
    run_store = BotRunStore(resolved_db)
    repo_locks: dict[str, threading.Lock] = {}
    repo_locks_guard = threading.Lock()

    router = APIRouter()

    def _get_lock(key: str) -> threading.Lock:
        with repo_locks_guard:
            lock = repo_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                repo_locks[key] = lock
            return lock

    def _get_client(dep_client: GitProviderClient) -> GitProviderClient:
        if git_client is not None:
            return git_client
        return dep_client

    def _resolve_role(username: str | None) -> str:
        if rbac_resolver is not None:
            return str(rbac_resolver(username or "") or "unknown").strip().lower()
        return active_config.resolve_user_role(username, repo_path=resolved_repo)

    async def _run_analyzer(changed_files: list[str]) -> BotImpactSummary:
        fn = analyzer or analyze_changed_files_targeted
        if inspect.iscoroutinefunction(fn):
            res = await fn(resolved_repo, resolved_db, changed_files)
        else:
            res = await asyncio.to_thread(fn, resolved_repo, resolved_db, changed_files)
        if isinstance(res, BotImpactSummary):
            return res
        return BotImpactSummary.model_validate(res)

    async def _execute_apply(run: BotRunRecord, *, approve_conrefs: bool) -> dict[str, Any]:
        if apply_handler is not None:
            if inspect.iscoroutinefunction(apply_handler):
                res = await apply_handler(run, approve_conrefs=approve_conrefs)
            else:
                res = apply_handler(run, approve_conrefs=approve_conrefs)
            return res if isinstance(res, dict) else {"result": res}
        return _default_safe_apply(
            resolved_repo,
            resolved_db,
            run,
            approve_conrefs=approve_conrefs,
        )

    async def _handle_pr_event(
        *,
        provider: str,
        repo: str,
        pr_number: int,
        title: str,
        author: str,
        client: GitProviderClient,
        project_id: str | int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> JSONResponse:
        changed_files = await client.get_changed_files(
            provider,
            repo,
            pr_number,
            project_id=project_id,
            payload=payload,
        )

        # Large PR guard: > max_pr_files (default 50) -> comment + abort without indexing/impact
        if len(changed_files) > active_config.max_pr_files:
            msg = (
                f"PR touches {len(changed_files)} files (max {active_config.max_pr_files}). "
                "Too large, split PR before running DocGraph impact."
            )
            await client.post_comment(
                provider,
                repo,
                pr_number,
                msg,
                project_id=project_id,
            )
            record = run_store.upsert_run(
                provider=provider,
                repo=repo,
                pr_number=pr_number,
                title=title,
                author=author,
                changed_files=changed_files,
                impact_summary={},
                comment_markdown=msg,
                status=BotRunStatus.TOO_LARGE.value,
            )
            return JSONResponse(
                status_code=200,
                content={
                    "status": BotRunStatus.TOO_LARGE.value,
                    "pr_number": pr_number,
                    "repo": repo,
                    "changed_files_count": len(changed_files),
                    "run": record.model_dump(mode="json"),
                },
            )

        # Per-repo concurrency queue + timeout guard
        lock = _get_lock(f"{provider}:{repo}")
        timeout_sec = active_config.get_timeout_seconds()
        await asyncio.to_thread(lock.acquire)
        try:
            try:
                summary = await asyncio.wait_for(
                    _run_analyzer(changed_files),
                    timeout=timeout_sec,
                )
            except (asyncio.TimeoutError, TimeoutError):
                timeout_msg = (
                    f"DocGraph analysis timed out after {timeout_sec}s "
                    f"for PR #{pr_number}. Impact too large, run manually."
                )
                await client.post_comment(
                    provider,
                    repo,
                    pr_number,
                    timeout_msg,
                    project_id=project_id,
                )
                record = run_store.upsert_run(
                    provider=provider,
                    repo=repo,
                    pr_number=pr_number,
                    title=title,
                    author=author,
                    changed_files=changed_files,
                    impact_summary={},
                    comment_markdown=timeout_msg,
                    status=BotRunStatus.TIMEOUT.value,
                )
                return JSONResponse(
                    status_code=200,
                    content={
                        "status": BotRunStatus.TIMEOUT.value,
                        "pr_number": pr_number,
                        "repo": repo,
                        "run": record.model_dump(mode="json"),
                    },
                )
        finally:
            lock.release()

        target_dita_files = summary.changed_dita_files or [
            f for f in changed_files if _is_dita_file(f)
        ]
        if target_dita_files and resolved_db.exists():
            try:
                batch_build = await asyncio.to_thread(
                    build_impacted_maps,
                    target_dita_files,
                    resolved_db,
                    resolved_repo,
                )
                if batch_build.impacted_maps or batch_build.builds:
                    summary = summary.model_copy(
                        update={
                            "build_summary": batch_build.summary,
                            "build_reports": [b.to_dict() for b in batch_build.builds],
                        }
                    )
            except Exception:
                pass

        comment_md = format_impact_comment(
            summary,
            pr_number=pr_number,
            dashboard_base_url=active_config.dashboard_base_url,
        )
        await client.post_comment(
            provider,
            repo,
            pr_number,
            comment_md,
            project_id=project_id,
        )
        record = run_store.upsert_run(
            provider=provider,
            repo=repo,
            pr_number=pr_number,
            title=title,
            author=author,
            changed_files=changed_files,
            impact_summary=summary.model_dump(mode="json"),
            comment_markdown=comment_md,
            status=BotRunStatus.ANALYZED.value,
        )
        return JSONResponse(
            status_code=200,
            content={
                "status": BotRunStatus.ANALYZED.value,
                "pr_number": pr_number,
                "repo": repo,
                "impact_summary": summary.model_dump(mode="json"),
                "comment_markdown": comment_md,
                "run": record.model_dump(mode="json"),
            },
        )

    async def _handle_comment_event(
        *,
        provider: str,
        repo: str,
        pr_number: int,
        comment_body: str,
        commenter: str,
        client: GitProviderClient,
        project_id: str | int | None = None,
    ) -> JSONResponse:
        cmd = parse_bot_command(comment_body)
        if cmd is None:
            return JSONResponse(status_code=200, content={"status": "ignored", "reason": "no_command"})

        if cmd.command == "reject" and cmd.topic:
            record = run_store.add_excluded_topic(
                pr_number=pr_number,
                topic=cmd.topic,
                provider=provider,
                repo=repo,
            )
            reply = f"DocGraph: Excluded `{cmd.topic}` from PR #{pr_number} apply scope."
            await client.post_comment(
                provider,
                repo,
                pr_number,
                reply,
                project_id=project_id,
            )
            _record_bot_activity(
                resolved_db,
                action="bot_reject_topic",
                change_id=f"{provider}-{pr_number}",
                actor=commenter or "unknown",
                approved=False,
                human_override=f"Excluded {cmd.topic}",
                details={"provider": provider, "repo": repo, "pr_number": pr_number, "topic": cmd.topic},
            )
            return JSONResponse(
                status_code=200,
                content={
                    "status": "topic_excluded",
                    "excluded_topics": record.excluded_topics,
                    "run": record.model_dump(mode="json"),
                },
            )

        # /docgraph approve
        existing = run_store.get_run(pr_number, provider=provider, repo=repo)
        changed_count = len(existing.changed_files) if existing is not None else 0
        role = _resolve_role(commenter)
        pr_change_id = f"{provider}-{pr_number}"
        proposer = existing.author if existing is not None else ""
        approval_res = submit_approval(
            resolved_db,
            change_id=pr_change_id,
            approver=commenter or role,
            role=role,
            proposer=proposer,
            action_type="bot_pr",
            file_count=changed_count,
            repo_path=resolved_repo,
            require_lead_for_bot=True,
        )
        if not approval_res.allowed:
            if approval_res.requires_admin or approval_res.requires_lead:
                blocked_msg = (
                    f"Blocked: {approval_res.detail} before DocGraph can apply changes "
                    f"for PR #{pr_number} (user '{commenter}' has role '{role}'). "
                    f"Chain: {approval_res.chain}"
                )
            else:
                blocked_msg = (
                    f"Blocked: Need Lead approval ({approval_res.detail}) before DocGraph can apply changes "
                    f"for PR #{pr_number} (user '{commenter}' has role '{role}')."
                )
            await client.post_comment(
                provider,
                repo,
                pr_number,
                blocked_msg,
                project_id=project_id,
            )
            record = run_store.upsert_run(
                provider=provider,
                repo=repo,
                pr_number=pr_number,
                status=BotRunStatus.BLOCKED_RBAC.value,
            )
            return JSONResponse(
                status_code=200,
                content={
                    "status": BotRunStatus.BLOCKED_RBAC.value,
                    "role": role,
                    "message": blocked_msg,
                    "detail": approval_res.detail,
                    "chain": approval_res.chain,
                    "requires_admin": approval_res.requires_admin,
                    "requires_lead": approval_res.requires_lead,
                    "run": record.model_dump(mode="json"),
                },
            )

        summary_obj = BotImpactSummary.model_validate(existing.impact_summary) if (existing and existing.impact_summary) else BotImpactSummary()
        updated_md = format_impact_comment(
            summary_obj,
            pr_number=pr_number,
            dashboard_base_url=active_config.dashboard_base_url,
            approved_impact=True,
            approved_conrefs=cmd.approve_conrefs,
        )
        run_for_apply = existing or BotRunRecord(
            provider=provider,
            repo=repo,
            pr_number=pr_number,
            status=BotRunStatus.APPROVED.value,
        )
        apply_res = await _execute_apply(run_for_apply, approve_conrefs=cmd.approve_conrefs)
        record = run_store.upsert_run(
            provider=provider,
            repo=repo,
            pr_number=pr_number,
            comment_markdown=updated_md,
            status=BotRunStatus.APPROVED.value,
        )
        confirm_msg = (
            f"DocGraph: Approved by `{commenter}` ({role}) for PR #{pr_number}.\n\n"
            f"{updated_md}"
        )
        await client.post_comment(
            provider,
            repo,
            pr_number,
            confirm_msg,
            project_id=project_id,
        )
        _record_bot_activity(
            resolved_db,
            action="bot_approve",
            change_id=f"{provider}-{pr_number}",
            actor=commenter or role,
            approved=True,
            ai_suggestion=f"Impacted {summary_obj.impacted_topics} topics",
            details={"provider": provider, "repo": repo, "pr_number": pr_number, "apply": apply_res},
        )
        return JSONResponse(
            status_code=200,
            content={
                "status": BotRunStatus.APPROVED.value,
                "role": role,
                "apply": apply_res,
                "run": record.model_dump(mode="json"),
            },
        )

    @router.post("/webhook/github")
    async def github_webhook(
        request: Request,
        dep_client: GitProviderClient = Depends(get_git_client),
    ) -> JSONResponse:
        raw_body = await request.body()
        secret = active_config.get_github_webhook_secret()
        sig_header = request.headers.get("X-Hub-Signature-256")
        if not verify_github_signature(raw_body, sig_header, secret):
            return JSONResponse(status_code=401, content={"detail": "Invalid GitHub signature"})

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object.")

        event = (request.headers.get("X-GitHub-Event") or "").strip().lower()
        client = _get_client(dep_client)

        if event == "ping":
            return JSONResponse(status_code=200, content={"status": "pong"})

        if event == "pull_request":
            action = str(payload.get("action") or "").strip().lower()
            if action not in _SUPPORTED_PR_ACTIONS_GITHUB:
                return JSONResponse(
                    status_code=200,
                    content={"status": "ignored", "event": event, "action": action},
                )
            pr = payload.get("pull_request") or {}
            pr_number = int(payload.get("number") or pr.get("number") or 0)
            repo_obj = payload.get("repository") or {}
            repo_name = str(repo_obj.get("full_name") or repo_obj.get("name") or "")
            if not pr_number or not repo_name:
                raise HTTPException(status_code=400, detail="Missing PR number or repository full_name.")
            return await _handle_pr_event(
                provider="github",
                repo=repo_name,
                pr_number=pr_number,
                title=str(pr.get("title") or ""),
                author=str((pr.get("user") or {}).get("login") or ""),
                client=client,
                payload=payload,
            )

        if event == "issue_comment":
            action = str(payload.get("action") or "").strip().lower()
            issue = payload.get("issue") or {}
            if action != "created" or "pull_request" not in issue:
                return JSONResponse(
                    status_code=200,
                    content={"status": "ignored", "event": event, "action": action},
                )
            pr_number = int(issue.get("number") or 0)
            repo_obj = payload.get("repository") or {}
            repo_name = str(repo_obj.get("full_name") or repo_obj.get("name") or "")
            comment = payload.get("comment") or {}
            comment_body = str(comment.get("body") or "")
            commenter = str((comment.get("user") or {}).get("login") or "")
            return await _handle_comment_event(
                provider="github",
                repo=repo_name,
                pr_number=pr_number,
                comment_body=comment_body,
                commenter=commenter,
                client=client,
            )

        return JSONResponse(status_code=200, content={"status": "ignored", "event": event})

    @router.post("/webhook/gitlab")
    async def gitlab_webhook(
        request: Request,
        dep_client: GitProviderClient = Depends(get_git_client),
    ) -> JSONResponse:
        expected_token = active_config.get_gitlab_webhook_token()
        provided_token = request.headers.get("X-Gitlab-Token")
        if not verify_gitlab_token(provided_token, expected_token):
            return JSONResponse(status_code=401, content={"detail": "Invalid GitLab token"})

        raw_body = await request.body()
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object.")

        event_hdr = (request.headers.get("X-Gitlab-Event") or "").strip()
        object_kind = str(payload.get("object_kind") or "").strip().lower()
        client = _get_client(dep_client)

        if event_hdr == "Merge Request Hook" or object_kind == "merge_request":
            attrs = payload.get("object_attributes") or {}
            action = str(attrs.get("action") or "").strip().lower()
            if action and action not in _SUPPORTED_MR_ACTIONS_GITLAB:
                return JSONResponse(
                    status_code=200,
                    content={"status": "ignored", "event": "merge_request", "action": action},
                )
            project = payload.get("project") or {}
            project_id = project.get("id")
            repo_name = str(project.get("path_with_namespace") or project_id or "")
            mr_iid = int(attrs.get("iid") or 0)
            if not mr_iid or not repo_name:
                raise HTTPException(status_code=400, detail="Missing MR iid or project identifier.")
            return await _handle_pr_event(
                provider="gitlab",
                repo=repo_name,
                pr_number=mr_iid,
                title=str(attrs.get("title") or ""),
                author=str((payload.get("user") or {}).get("username") or ""),
                client=client,
                project_id=project_id if project_id is not None else repo_name,
                payload=payload,
            )

        if event_hdr == "Note Hook" or object_kind == "note":
            attrs = payload.get("object_attributes") or {}
            noteable_type = str(attrs.get("noteable_type") or "")
            mr = payload.get("merge_request") or {}
            if noteable_type and noteable_type != "MergeRequest" and not mr:
                return JSONResponse(
                    status_code=200,
                    content={"status": "ignored", "event": "note", "noteable_type": noteable_type},
                )
            project = payload.get("project") or {}
            project_id = project.get("id")
            repo_name = str(project.get("path_with_namespace") or project_id or "")
            mr_iid = int(mr.get("iid") or attrs.get("noteable_id") or 0)
            comment_body = str(attrs.get("note") or "")
            commenter = str((payload.get("user") or {}).get("username") or "")
            return await _handle_comment_event(
                provider="gitlab",
                repo=repo_name,
                pr_number=mr_iid,
                comment_body=comment_body,
                commenter=commenter,
                client=client,
                project_id=project_id if project_id is not None else repo_name,
            )

        return JSONResponse(
            status_code=200,
            content={"status": "ignored", "event": event_hdr or object_kind},
        )

    @router.get("/api/bot/prs")
    def list_bot_prs(
        limit: int = Query(default=100, ge=1, le=500),
        provider: str | None = Query(default=None),
        repo: str | None = Query(default=None),
        status: str | None = Query(default=None),
        pr_number: int | None = Query(default=None),
    ) -> dict[str, Any]:
        runs = run_store.list_runs(
            limit=limit,
            provider=provider or None,
            repo=repo or None,
            status=status or None,
            pr_number=pr_number,
        )
        return {
            "prs": [r.model_dump(mode="json") for r in runs],
            "total": len(runs),
        }

    @router.post("/api/bot/prs/{pr_number}/approve")
    async def approve_bot_pr(
        pr_number: int,
        request: Request,
        dep_client: GitProviderClient = Depends(get_git_client),
    ) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        provider = str(payload.get("provider") or "").strip() or None
        repo = str(payload.get("repo") or "").strip() or None
        existing = run_store.get_run(pr_number, provider=provider, repo=repo)

        actor = str(payload.get("actor") or payload.get("user") or "").strip()
        rbac_map = active_config.load_rbac_map(repo_path=resolved_repo)
        requested_role = str(
            payload.get("role") or request.headers.get("x-docgraph-role") or ""
        ).strip().lower()
        if actor and (rbac_resolver is not None or actor.lower() in rbac_map):
            effective_role = _resolve_role(actor)
        elif requested_role:
            effective_role = requested_role
        else:
            effective_role = "writer"

        changed_count = len(existing.changed_files) if existing is not None else 0
        if existing is None:
            if not active_config.is_role_authorized(effective_role, changed_file_count=changed_count):
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": f"Need Lead approval (current role: '{effective_role}').",
                        "status": BotRunStatus.BLOCKED_RBAC.value,
                        "role": effective_role,
                    },
                )
            raise HTTPException(status_code=404, detail=f"PR #{pr_number} not found in bot_runs.")

        pr_change_id = f"{existing.provider}-{existing.pr_number}"
        approval_res = submit_approval(
            resolved_db,
            change_id=pr_change_id,
            approver=actor or effective_role,
            role=effective_role,
            proposer=existing.author,
            action_type="bot_pr",
            file_count=changed_count,
            repo_path=resolved_repo,
            require_lead_for_bot=True,
        )
        if not approval_res.allowed:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": approval_res.detail,
                    "status": BotRunStatus.BLOCKED_RBAC.value,
                    "role": effective_role,
                    "chain": approval_res.chain,
                    "requires_admin": approval_res.requires_admin,
                    "requires_lead": approval_res.requires_lead,
                    "approvals": [a.model_dump(mode="json") for a in approval_res.approvals],
                },
            )

        approve_conrefs = bool(payload.get("approve_conrefs", False))
        summary_obj = (
            BotImpactSummary.model_validate(existing.impact_summary)
            if existing.impact_summary
            else BotImpactSummary()
        )
        updated_md = format_impact_comment(
            summary_obj,
            pr_number=existing.pr_number,
            dashboard_base_url=active_config.dashboard_base_url,
            approved_impact=True,
            approved_conrefs=approve_conrefs,
        )
        apply_res = await _execute_apply(existing, approve_conrefs=approve_conrefs)
        updated = run_store.upsert_run(
            provider=existing.provider,
            repo=existing.repo,
            pr_number=existing.pr_number,
            comment_markdown=updated_md,
            status=BotRunStatus.APPROVED.value,
        )

        # Best-effort PR comment notification if tokens/mock client configured
        client = _get_client(dep_client)
        try:
            has_token = bool(
                active_config.get_github_token()
                if existing.provider == "github"
                else active_config.get_gitlab_api_token()
            )
            if git_client is not None or has_token:
                await client.post_comment(
                    existing.provider,
                    existing.repo,
                    existing.pr_number,
                    f"DocGraph: Approved via Dashboard by `{actor or effective_role}` ({effective_role}).\n\n{updated_md}",
                )
        except Exception:
            pass

        _record_bot_activity(
            resolved_db,
            action="bot_dashboard_approve",
            change_id=f"{existing.provider}-{existing.pr_number}",
            actor=actor or effective_role,
            approved=True,
            ai_suggestion=f"Impacted {summary_obj.impacted_topics} topics",
            details={
                "provider": existing.provider,
                "repo": existing.repo,
                "pr_number": existing.pr_number,
                "role": effective_role,
                "apply": apply_res,
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "status": BotRunStatus.APPROVED.value,
                "role": effective_role,
                "chain": approval_res.chain,
                "approvals": [a.model_dump(mode="json") for a in approval_res.approvals],
                "apply": apply_res,
                "run": updated.model_dump(mode="json"),
            },
        )

    @router.post("/api/bot/prs/{pr_number}/reject")
    async def reject_bot_pr_topic(
        pr_number: int,
        request: Request,
    ) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        topic = str(payload.get("topic") or "").strip()
        if not topic:
            raise HTTPException(status_code=400, detail="'topic' is required.")

        provider = str(payload.get("provider") or "").strip() or None
        repo = str(payload.get("repo") or "").strip() or None
        existing = run_store.get_run(pr_number, provider=provider, repo=repo)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"PR #{pr_number} not found in bot_runs.")

        updated = run_store.add_excluded_topic(
            pr_number=existing.pr_number,
            topic=topic,
            provider=existing.provider,
            repo=existing.repo,
        )
        _record_bot_activity(
            resolved_db,
            action="bot_dashboard_reject",
            change_id=f"{existing.provider}-{existing.pr_number}",
            actor=str(payload.get("actor") or "human"),
            approved=False,
            human_override=f"Excluded {topic}",
            details={
                "provider": existing.provider,
                "repo": existing.repo,
                "pr_number": existing.pr_number,
                "topic": topic,
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "status": "topic_excluded",
                "excluded_topics": updated.excluded_topics,
                "run": updated.model_dump(mode="json"),
            },
        )

    return router


def create_bot_app(
    repo_path: Path | str | None = None,
    db_path: Path | str | None = None,
    *,
    config: BotConfig | None = None,
    git_client: GitProviderClient | None = None,
    rbac_resolver: Callable[[str], str] | None = None,
    analyzer: Callable[[Path, Path, list[str]], Any] | None = None,
    apply_handler: Callable[..., Any] | None = None,
) -> FastAPI:
    """Create a standalone FastAPI app hosting the DocGraph PR bot webhook & API."""
    resolved_repo, resolved_db = _resolve_repo_db_defaults(repo_path, db_path)
    active_config = config or load_bot_config(repo_path=resolved_repo)

    bot_app = FastAPI(
        title="DocGraph PR Bot",
        version="2.0.0",
        description="GitHub & GitLab Webhook PR Bot for DocGraph",
    )
    bot_app.state.bot_config = active_config
    bot_app.state.bot_git_client = git_client
    bot_app.include_router(
        create_bot_router(
            repo_path=resolved_repo,
            db_path=resolved_db,
            config=active_config,
            git_client=git_client,
            rbac_resolver=rbac_resolver,
            analyzer=analyzer,
            apply_handler=apply_handler,
        )
    )
    return bot_app


router = create_bot_router()
