"""DITA-OT publishing bridge: INCLUDES closure, targeted builds, log parsing, and SQLite store."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import posixpath
import re
import sqlite3
import subprocess
import tempfile
import time
from typing import Any

import yaml

from docgraph.graph.models import EdgeType, make_node_key, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.publish.models import (
    BatchBuildResult,
    BuildReport,
    BuildStatus,
    DitaOtConfig,
)

_MAP_EXTENSIONS: frozenset[str] = frozenset({".ditamap", ".bookmap"})
_DEPENDENCY_EDGE_TYPES: frozenset[str] = frozenset(
    {
        EdgeType.INCLUDES.value,
        EdgeType.CONREFS.value,
        EdgeType.XREFS.value,
    }
)

_DOT_CODE_RE = re.compile(r"\[(DOT[A-Z]\d{3}[IEWF])\]|\b(DOT[A-Z]\d{3}[IEWF])\b")
_TOPIC_PATH_RE = re.compile(
    r"(?:file:/{1,3})?((?:[A-Za-z]:)?[A-Za-z0-9_./\\-]+\.(?:dita|ditamap|bookmap))(?::(\d+))?",
    re.IGNORECASE,
)
_LINE_NUM_RE = re.compile(r"\bline\s+(\d+)\b", re.IGNORECASE)
_BROKEN_LINK_RE = re.compile(
    r"\b(?:broken\s+(?:xref|link)|missing\s+file|file\s+.*\s+not\s+(?:available|found)"
    r"|unable\s+to\s+(?:find|retrieve\s+link\s+text\s+from)\s+(?:file|target)|unresolved\s+xref)\b",
    re.IGNORECASE,
)
_BROKEN_LINK_CODES: frozenset[str] = frozenset(
    {"DOTX031E", "DOTX023W", "DOTX010E", "DOTX040I", "DOTX044E", "DOTJ013E"}
)
_MISSING_KEY_RE = re.compile(
    r"\b(?:missing\s+key|key\s+['\"`]?[^\s'\"`]+['\"`]?\s+(?:is\s+)?not\s+defined"
    r"|undefined\s+key|keydef\s+not\s+found|unresolved\s+keyref)\b",
    re.IGNORECASE,
)
_MISSING_KEY_CODES: frozenset[str] = frozenset({"DOTJ047I"})
_ERROR_LINE_RE = re.compile(
    r"(?:\[(?:ERROR|FATAL)\]|(?:^|\s)(?:ERROR|FATAL):|\bBUILD\s+FAILED\b)",
    re.IGNORECASE,
)
_WARN_LINE_RE = re.compile(
    r"(?:\[(?:WARN|WARNING)\]|(?:^|\s)(?:WARN|WARNING):)",
    re.IGNORECASE,
)


def load_dita_ot_config(
    config_path: Path | str | None = None,
    repo_path: Path | str | None = None,
) -> DitaOtConfig:
    """Load DitaOtConfig from YAML, falling back to config/dita_ot.yaml or defaults."""
    target: Path | None = None
    if config_path is not None:
        target = Path(config_path)
        if not target.exists():
            raise FileNotFoundError(f"DITA-OT config file not found: '{target}'")
    else:
        candidates: list[Path] = []
        if repo_path is not None:
            rp = Path(repo_path)
            candidates.append(rp / "config" / "dita_ot.yaml")
        candidates.append(Path("config") / "dita_ot.yaml")
        for candidate in candidates:
            if candidate.is_file():
                target = candidate
                break

    if target is None:
        return DitaOtConfig()

    loaded = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"DITA-OT config file '{target}' must contain a YAML mapping.")
    return DitaOtConfig.model_validate(loaded)


def resolve_dita_ot_executable(
    config: DitaOtConfig | None = None,
    dita_ot_home: str | Path | None = None,
) -> Path | None:
    """Resolve the DITA-OT `dita` CLI executable from env var or config."""
    cfg = config or load_dita_ot_config()
    override = str(dita_ot_home) if dita_ot_home is not None else None
    home_str = cfg.resolve_home_path(override=override)
    if not home_str:
        return None

    home = Path(home_str)
    if not home.exists():
        return None
    if home.is_file():
        return home

    if os.name == "nt":
        exe_names = ("dita.bat", "dita.cmd", "dita.exe", "dita")
    else:
        exe_names = ("dita", "dita.sh")

    for search_dir in (home / "bin", home):
        if not search_dir.is_dir():
            continue
        for name in exe_names:
            candidate = search_dir / name
            if candidate.is_file():
                return candidate
    return None


def _is_map_file(file_path: str) -> bool:
    return posixpath.splitext(file_path.lower())[1] in _MAP_EXTENSIONS


def _normalize_changed_file(raw_path: str | Path, repo_path: Path | None) -> str:
    text = str(raw_path).strip()
    if not text:
        return ""
    candidate = Path(text)
    if repo_path is not None and candidate.is_absolute():
        try:
            rel = candidate.resolve().relative_to(repo_path.resolve()).as_posix()
            return normalize_path(rel)
        except ValueError:
            pass
    norm = normalize_path(text)
    if norm.startswith("./"):
        norm = norm[2:]
    return "" if norm in {"", "."} else norm


def _split_node_key(key_str: str) -> tuple[str, str, str]:
    raw = (key_str or "").strip()
    if not raw or "://" in raw:
        return ("", "", "")
    if "|" in raw:
        parts = raw.split("|", 2)
        fp = normalize_path(parts[0]) if parts[0].strip() else ""
        prod = parts[1].strip() if len(parts) > 1 else ""
        ver = parts[2].strip() if len(parts) > 2 else ""
        return (fp, prod, ver)
    fp = GraphStore._extract_file_path_from_key(raw)
    return (fp, "", "")


def _prod_ver_compatible(prod_a: str, ver_a: str, prod_b: str, ver_b: str) -> bool:
    if (not prod_a and not ver_a) or (not prod_b and not ver_b):
        return True
    return prod_a == prod_b and ver_a == ver_b


def compute_includes_closure(
    changed_files: list[str] | tuple[str, ...] | set[str],
    store_or_db_path: GraphStore | Path | str,
    repo_path: Path | str | None = None,
) -> list[str]:
    """Return sorted DITA map paths impacted by changed_files via INCLUDES/CONREF/KEYREF/XREF closure."""
    resolved_repo = Path(repo_path).resolve() if repo_path is not None else None
    normalized_changed: list[str] = []
    seen_changed: set[str] = set()
    for raw in changed_files:
        norm = _normalize_changed_file(raw, resolved_repo)
        if norm and not norm.startswith("..") and norm not in seen_changed:
            seen_changed.add(norm)
            normalized_changed.append(norm)

    if not normalized_changed:
        return []

    owns_store = False
    if isinstance(store_or_db_path, GraphStore):
        store = store_or_db_path
    else:
        db_str = str(store_or_db_path)
        if db_str != ":memory:" and not Path(db_str).exists():
            return []
        store = GraphStore(db_str)
        owns_store = True

    try:
        topics = store.get_topics()
        maps = store.get_maps()
        all_keys = store.get_keys()
        all_edges = store.get_edges()
    finally:
        if owns_store:
            store.close()

    topic_by_key = {str(t["node_key"]): t for t in topics}
    map_by_key = {str(m["node_key"]): m for m in maps}
    all_known_keys = set(topic_by_key) | set(map_by_key)

    nodes_by_fp: dict[str, list[str]] = {}
    for nk, t in topic_by_key.items():
        fp = normalize_path(str(t.get("file_path") or ""))
        if fp:
            nodes_by_fp.setdefault(fp, []).append(nk)
    for nk, m in map_by_key.items():
        fp = normalize_path(str(m.get("file_path") or ""))
        if fp:
            nodes_by_fp.setdefault(fp, []).append(nk)

    keydefs_by_map: dict[str, list[dict[str, Any]]] = {}
    keydefs_by_target_fp: dict[str, list[dict[str, Any]]] = {}
    for kd in all_keys:
        map_nk = str(kd.get("map_node_key") or "")
        if map_nk:
            keydefs_by_map.setdefault(map_nk, []).append(kd)
        kd_href = str(kd.get("href") or "").split("#", 1)[0].strip()
        if kd_href and "://" not in kd_href:
            map_fp = _split_node_key(map_nk)[0]
            resolved_href = _resolve_target_path(map_fp, kd_href) if map_fp else normalize_path(kd_href)
            if resolved_href:
                keydefs_by_target_fp.setdefault(resolved_href, []).append(kd)

    keyref_edges_by_name: dict[str, list[dict[str, Any]]] = {}
    dep_edges: list[dict[str, Any]] = []
    for edge in all_edges:
        et = str(edge.get("edge_type") or "")
        if et == EdgeType.KEYREFS.value:
            key_name = str(edge.get("target") or "").split("/", 1)[0].strip()
            if key_name:
                keyref_edges_by_name.setdefault(key_name, []).append(edge)
        elif et in _DEPENDENCY_EDGE_TYPES:
            dep_edges.append(edge)

    def _target_matches_node(target_str: str, node_key: str) -> bool:
        if target_str == node_key:
            return True
        t_fp, t_prod, t_ver = _split_node_key(target_str)
        n_fp, n_prod, n_ver = _split_node_key(node_key)
        if not t_fp or t_fp != n_fp:
            return False
        if t_prod == n_prod and t_ver == n_ver:
            return True
        if not t_prod and not t_ver:
            return True
        if not n_prod and not n_ver and target_str not in all_known_keys:
            return True
        return False

    visited_nodes: set[str] = set()
    queue: deque[str] = deque()
    impacted_map_files: set[str] = set()
    processed_keys: set[tuple[str, str, str]] = set()

    def _enqueue(nk: str) -> None:
        if nk and nk not in visited_nodes:
            visited_nodes.add(nk)
            queue.append(nk)

    for fp in normalized_changed:
        matched = nodes_by_fp.get(fp, [])
        if matched:
            for nk in matched:
                _enqueue(nk)
        else:
            _enqueue(make_node_key(fp, "", ""))
        if _is_map_file(fp):
            if fp in nodes_by_fp or (resolved_repo is not None and (resolved_repo / fp).is_file()):
                impacted_map_files.add(fp)

    def _propagate_key(key_name: str, k_prod: str, k_ver: str) -> None:
        sig = (key_name, k_prod, k_ver)
        if not key_name or sig in processed_keys:
            return
        processed_keys.add(sig)
        for k_edge in keyref_edges_by_name.get(key_name, []):
            src_nk = str(k_edge.get("source") or "")
            if not src_nk:
                continue
            _, s_prod, s_ver = _split_node_key(src_nk)
            if _prod_ver_compatible(s_prod, s_ver, k_prod, k_ver):
                _enqueue(src_nk)

    while queue:
        current_nk = queue.popleft()
        c_fp, c_prod, c_ver = _split_node_key(current_nk)

        if current_nk in map_by_key:
            impacted_map_files.add(normalize_path(str(map_by_key[current_nk]["file_path"])))
        elif c_fp and _is_map_file(c_fp) and c_fp in nodes_by_fp:
            impacted_map_files.add(c_fp)

        # Follow reverse INCLUDES, CONREFS, and XREFS edges
        for edge in dep_edges:
            tgt = str(edge.get("target") or "")
            if _target_matches_node(tgt, current_nk):
                src = str(edge.get("source") or "")
                if src:
                    _enqueue(src)

        # If current node is a map, any keydef defined in it propagates to KEYREFS consumers
        for kd in keydefs_by_map.get(current_nk, []):
            _propagate_key(
                str(kd.get("key_name") or "").strip(),
                str(kd.get("product") or "").strip(),
                str(kd.get("version") or "").strip(),
            )

        # If current node is targeted by a <keydef href="...">, the defining map & key consumers are impacted
        if c_fp:
            for kd in keydefs_by_target_fp.get(c_fp, []):
                kd_prod = str(kd.get("product") or "").strip()
                kd_ver = str(kd.get("version") or "").strip()
                if _prod_ver_compatible(c_prod, c_ver, kd_prod, kd_ver):
                    map_nk = str(kd.get("map_node_key") or "")
                    if map_nk:
                        _enqueue(map_nk)
                    _propagate_key(str(kd.get("key_name") or "").strip(), kd_prod, kd_ver)

    return sorted(impacted_map_files)


def _extract_topic_and_line(
    line_text: str,
    repo_path: Path | None = None,
) -> tuple[str, int | None]:
    topic_path = ""
    line_num: int | None = None

    match = _TOPIC_PATH_RE.search(line_text)
    if match:
        raw_path = match.group(1).strip()
        if match.group(2):
            try:
                line_num = int(match.group(2))
            except ValueError:
                line_num = None
        if repo_path is not None:
            candidate = Path(raw_path)
            if candidate.is_absolute():
                try:
                    topic_path = normalize_path(
                        candidate.resolve().relative_to(repo_path.resolve()).as_posix()
                    )
                except ValueError:
                    topic_path = normalize_path(raw_path)
            else:
                topic_path = normalize_path(raw_path)
        else:
            topic_path = normalize_path(raw_path)

    if line_num is None:
        line_match = _LINE_NUM_RE.search(line_text)
        if line_match:
            try:
                line_num = int(line_match.group(1))
            except ValueError:
                line_num = None

    return topic_path, line_num


def parse_dita_ot_log(
    log_text: str,
    *,
    repo_path: Path | str | None = None,
) -> dict[str, Any]:
    """Parse DITA-OT stdout/stderr into structured warnings, errors, broken_links, and missing_keys."""
    resolved_repo = Path(repo_path).resolve() if repo_path is not None else None

    warnings: list[str] = []
    warning_details: list[dict[str, Any]] = []
    errors: list[str] = []
    broken_links: list[str] = []
    missing_keys: list[str] = []

    seen_warnings: set[str] = set()
    seen_errors: set[str] = set()
    seen_broken: set[str] = set()
    seen_missing_keys: set[str] = set()

    for raw_line in (log_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        code_match = _DOT_CODE_RE.search(line)
        dot_code = (code_match.group(1) or code_match.group(2) or "").upper() if code_match else ""
        code_suffix = dot_code[-1] if dot_code else ""

        topic_path, line_num = _extract_topic_and_line(line, repo_path=resolved_repo)

        is_broken_link = (dot_code in _BROKEN_LINK_CODES) or bool(_BROKEN_LINK_RE.search(line))
        is_missing_key = (dot_code in _MISSING_KEY_CODES) or bool(_MISSING_KEY_RE.search(line))
        is_error = code_suffix in {"E", "F"} or bool(_ERROR_LINE_RE.search(line))
        is_warning = (not is_error) and (
            code_suffix == "W" or bool(_WARN_LINE_RE.search(line))
        )

        if is_broken_link and line not in seen_broken:
            seen_broken.add(line)
            broken_links.append(line)

        if is_missing_key and line not in seen_missing_keys:
            seen_missing_keys.add(line)
            missing_keys.append(line)

        if is_error:
            if line not in seen_errors:
                seen_errors.add(line)
                errors.append(line)
        elif is_warning:
            if line not in seen_warnings:
                seen_warnings.add(line)
                warnings.append(line)
                warning_details.append(
                    {
                        "message": line,
                        "topic_path": topic_path,
                        "line": line_num,
                        "code": dot_code,
                        "raw": raw_line,
                    }
                )

    return {
        "warnings": warnings,
        "warning_details": warning_details,
        "errors": errors,
        "broken_links": broken_links,
        "missing_keys": missing_keys,
    }


class BuildReportStore:
    """SQLite persistence helper for DITA-OT `build_reports` inside docgraph.db."""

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
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS build_reports (
                    build_id TEXT PRIMARY KEY,
                    map TEXT NOT NULL,
                    format TEXT NOT NULL,
                    status TEXT NOT NULL,
                    warnings_json TEXT DEFAULT '[]',
                    warning_details_json TEXT DEFAULT '[]',
                    errors_json TEXT DEFAULT '[]',
                    broken_links_json TEXT DEFAULT '[]',
                    missing_keys_json TEXT DEFAULT '[]',
                    duration REAL DEFAULT 0.0,
                    message TEXT DEFAULT '',
                    output_dir TEXT DEFAULT '',
                    log_output TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_build_reports_created ON build_reports(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_build_reports_map ON build_reports(map);
                """
            )

    @staticmethod
    def _decode_json_list(raw: Any) -> list[Any]:
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []

    @classmethod
    def _row_to_report(cls, row: sqlite3.Row) -> BuildReport:
        d = dict(row)
        return BuildReport(
            build_id=str(d["build_id"]),
            map=str(d["map"]),
            format=str(d["format"]),
            status=str(d["status"]),
            warnings=cls._decode_json_list(d.get("warnings_json")),
            warning_details=cls._decode_json_list(d.get("warning_details_json")),
            errors=cls._decode_json_list(d.get("errors_json")),
            broken_links=cls._decode_json_list(d.get("broken_links_json")),
            missing_keys=cls._decode_json_list(d.get("missing_keys_json")),
            duration=float(d.get("duration") or 0.0),
            message=str(d.get("message") or ""),
            output_dir=str(d.get("output_dir") or ""),
            log_output=str(d.get("log_output") or ""),
            created_at=str(d.get("created_at") or ""),
        )

    def save_report(self, report: BuildReport) -> BuildReport:
        """Insert or update a BuildReport in SQLite."""
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO build_reports (
                        build_id, map, format, status,
                        warnings_json, warning_details_json, errors_json,
                        broken_links_json, missing_keys_json,
                        duration, message, output_dir, log_output, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(build_id) DO UPDATE SET
                        map = excluded.map,
                        format = excluded.format,
                        status = excluded.status,
                        warnings_json = excluded.warnings_json,
                        warning_details_json = excluded.warning_details_json,
                        errors_json = excluded.errors_json,
                        broken_links_json = excluded.broken_links_json,
                        missing_keys_json = excluded.missing_keys_json,
                        duration = excluded.duration,
                        message = excluded.message,
                        output_dir = excluded.output_dir,
                        log_output = excluded.log_output,
                        created_at = excluded.created_at
                    """,
                    (
                        report.build_id,
                        report.map,
                        report.format,
                        report.status,
                        json.dumps(report.warnings),
                        json.dumps(report.warning_details),
                        json.dumps(report.errors),
                        json.dumps(report.broken_links),
                        json.dumps(report.missing_keys),
                        float(report.duration),
                        report.message,
                        report.output_dir,
                        report.log_output,
                        report.created_at,
                    ),
                )
            return report
        finally:
            conn.close()

    def get_report(self, build_id: str) -> BuildReport | None:
        """Fetch a stored BuildReport by build_id."""
        if not self.db_path.exists():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM build_reports WHERE build_id = ?",
                (build_id,),
            ).fetchone()
            return self._row_to_report(row) if row is not None else None
        finally:
            conn.close()

    def list_reports(
        self,
        *,
        limit: int = 50,
        map_path: str | None = None,
        status: str | None = None,
    ) -> list[BuildReport]:
        """List stored BuildReports ordered newest first."""
        if not self.db_path.exists():
            return []
        conn = self._connect()
        try:
            clauses: list[str] = []
            params: list[Any] = []
            if map_path:
                clauses.append("map = ?")
                params.append(normalize_path(map_path))
            if status:
                clauses.append("status = ?")
                params.append(status.strip().lower())
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(limit)
            rows = conn.execute(
                f"SELECT * FROM build_reports {where} ORDER BY rowid DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_report(r) for r in rows]
        finally:
            conn.close()


def _maybe_persist_report(
    report: BuildReport,
    *,
    db_path: Path | str | None,
    repo_path: Path | None,
    persist: bool,
) -> None:
    if not persist:
        return
    target_db: Path | None = None
    if db_path is not None:
        if str(db_path) != ":memory:":
            target_db = Path(db_path)
    elif repo_path is not None and (repo_path / ".docgraph").exists():
        target_db = repo_path / ".docgraph" / "docgraph.db"
    if target_db is not None:
        BuildReportStore(target_db).save_report(report)


def _decode_subprocess_stream(data: str | bytes | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def run_dita_ot_build(
    map_path: str | Path,
    repo_path: str | Path | None = None,
    *,
    output_format: str | None = None,
    timeout_seconds: float | None = None,
    dita_ot_home: str | Path | None = None,
    config: DitaOtConfig | None = None,
    mock: bool | None = None,
    db_path: str | Path | None = None,
    persist: bool = True,
    ditaval_file: str | Path | None = None,
) -> BuildReport:
    """Execute a targeted DITA-OT build for a single map into a temporary directory."""
    start_ns = time.perf_counter_ns()
    resolved_repo = Path(repo_path).resolve() if repo_path is not None else None
    cfg = config or load_dita_ot_config(repo_path=resolved_repo)

    fmt = (output_format or cfg.default_format or "html5").strip().lower()
    allowed_formats = cfg.allowed_formats()
    if fmt not in allowed_formats:
        raise ValueError(
            f"Unsupported DITA-OT format '{fmt}'. Allowed formats: {allowed_formats}"
        )

    eff_timeout = float(timeout_seconds if timeout_seconds is not None else cfg.timeout_seconds)

    raw_map = Path(map_path)
    if resolved_repo is not None:
        full_map = raw_map if raw_map.is_absolute() else (resolved_repo / raw_map)
        try:
            norm_map = normalize_path(full_map.resolve().relative_to(resolved_repo).as_posix())
        except ValueError:
            norm_map = normalize_path(str(map_path))
    else:
        full_map = raw_map.resolve() if raw_map.exists() else raw_map
        norm_map = normalize_path(str(map_path))

    if not full_map.exists() or not full_map.is_file():
        duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
        report = BuildReport(
            map=norm_map,
            format=fmt,
            status=BuildStatus.FAILED.value,
            errors=[f"Map file not found: {norm_map}"],
            duration=duration,
            message=f"Map file not found: {norm_map}",
        )
        _maybe_persist_report(report, db_path=db_path, repo_path=resolved_repo, persist=persist)
        return report

    resolved_filter: Path | None = None
    filter_label = ""
    if ditaval_file is not None and str(ditaval_file).strip():
        raw_filter = Path(str(ditaval_file).strip())
        if resolved_repo is not None and not raw_filter.is_absolute():
            resolved_filter = (resolved_repo / raw_filter).resolve()
        else:
            resolved_filter = raw_filter.resolve() if raw_filter.exists() else raw_filter
        filter_label = normalize_path(str(resolved_filter))

    env_mock = os.environ.get("DITA_OT_MOCK", "").strip().lower() in {"1", "true", "yes"}
    is_mock = mock if mock is not None else env_mock
    if is_mock:
        out_dir = tempfile.mkdtemp(prefix="docgraph-dita-ot-mock-")
        mock_cmd = [
            "dita",
            f"--input={full_map}",
            f"--format={fmt}",
            f"--output={out_dir}",
        ]
        if resolved_filter is not None:
            mock_cmd.append(f"--filter={resolved_filter}")
        duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
        report = BuildReport(
            map=norm_map,
            format=fmt,
            status=BuildStatus.SUCCESS.value,
            duration=duration,
            output_dir=out_dir,
            ditaval_file=filter_label,
            command=mock_cmd,
            message=f"Simulated DITA-OT {fmt} build succeeded for {norm_map}",
        )
        _maybe_persist_report(report, db_path=db_path, repo_path=resolved_repo, persist=persist)
        return report

    exe = resolve_dita_ot_executable(cfg, dita_ot_home=dita_ot_home)
    if exe is None:
        duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
        report = BuildReport(
            map=norm_map,
            format=fmt,
            status=BuildStatus.SKIPPED.value,
            duration=duration,
            ditaval_file=filter_label,
            message="DITA-OT not found at $DITA_OT_HOME - Install or set path",
        )
        _maybe_persist_report(report, db_path=db_path, repo_path=resolved_repo, persist=persist)
        return report

    out_dir = tempfile.mkdtemp(prefix="docgraph-dita-ot-")
    cmd = [
        str(exe),
        f"--input={full_map}",
        f"--format={fmt}",
        f"--output={out_dir}",
    ]
    if resolved_filter is not None:
        cmd.append(f"--filter={resolved_filter}")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=eff_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
        combined = "\n".join(
            part
            for part in (
                _decode_subprocess_stream(exc.stdout),
                _decode_subprocess_stream(exc.stderr),
            )
            if part
        )
        parsed = parse_dita_ot_log(combined, repo_path=resolved_repo)
        timeout_err = f"DITA-OT build timed out after {eff_timeout:g}s for {norm_map}"
        errors = [*parsed["errors"], timeout_err]
        report = BuildReport(
            map=norm_map,
            format=fmt,
            status=BuildStatus.FAILED.value,
            warnings=parsed["warnings"],
            warning_details=parsed["warning_details"],
            errors=errors,
            broken_links=parsed["broken_links"],
            missing_keys=parsed["missing_keys"],
            duration=duration,
            message=timeout_err,
            output_dir=out_dir,
            log_output=combined,
            ditaval_file=filter_label,
            command=cmd,
        )
        _maybe_persist_report(report, db_path=db_path, repo_path=resolved_repo, persist=persist)
        return report
    except OSError as exc:
        duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
        err_msg = f"Failed to execute DITA-OT at '{exe}': {exc}"
        report = BuildReport(
            map=norm_map,
            format=fmt,
            status=BuildStatus.FAILED.value,
            errors=[err_msg],
            duration=duration,
            message=err_msg,
            output_dir=out_dir,
            ditaval_file=filter_label,
            command=cmd,
        )
        _maybe_persist_report(report, db_path=db_path, repo_path=resolved_repo, persist=persist)
        return report

    duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
    combined_log = "\n".join(part for part in (proc.stdout or "", proc.stderr or "") if part)
    parsed = parse_dita_ot_log(combined_log, repo_path=resolved_repo)

    errors = list(parsed["errors"])
    warnings = list(parsed["warnings"])
    broken_links = list(parsed["broken_links"])
    missing_keys = list(parsed["missing_keys"])

    if proc.returncode != 0 and not errors:
        errors.append(f"DITA-OT exited with code {proc.returncode}")

    if proc.returncode != 0 or errors:
        status = BuildStatus.FAILED.value
        message = f"DITA-OT {fmt} build failed ({len(errors)} error(s), {len(warnings)} warning(s))"
    elif warnings or broken_links or missing_keys:
        status = BuildStatus.WARNING.value
        message = (
            f"DITA-OT {fmt} build completed with {len(warnings)} warning(s)"
            + (f", {len(missing_keys)} missing key(s)" if missing_keys else "")
            + (f", {len(broken_links)} broken link(s)" if broken_links else "")
        )
    else:
        status = BuildStatus.SUCCESS.value
        message = f"DITA-OT {fmt} build succeeded"

    report = BuildReport(
        map=norm_map,
        format=fmt,
        status=status,
        warnings=warnings,
        warning_details=parsed["warning_details"],
        errors=errors,
        broken_links=broken_links,
        missing_keys=missing_keys,
        duration=duration,
        message=message,
        output_dir=out_dir,
        log_output=combined_log,
        ditaval_file=filter_label,
        command=cmd,
    )
    _maybe_persist_report(report, db_path=db_path, repo_path=resolved_repo, persist=persist)
    return report


def format_build_summary(
    builds: list[BuildReport],
    *,
    output_format: str = "html5",
) -> str:
    """Format a concise one-line PR/dashboard summary string for a batch of BuildReports."""
    fmt_label = (output_format or "html5").strip().upper()
    total = len(builds)
    if total == 0:
        return f"DITA-OT {fmt_label}: 0 impacted maps"

    skipped = sum(1 for b in builds if b.status == BuildStatus.SKIPPED.value)
    failed = sum(1 for b in builds if b.status == BuildStatus.FAILED.value)
    built = total - skipped - failed
    warn_count = sum(len(b.warnings) for b in builds)
    err_count = sum(len(b.errors) for b in builds)

    if skipped == total:
        noun = "map" if total == 1 else "maps"
        return f"DITA-OT {fmt_label}: ⏭️ {total} {noun} skipped (DITA-OT not found at $DITA_OT_HOME)"

    if failed > 0:
        map_noun = "map" if total == 1 else "maps"
        err_noun = "error" if err_count == 1 else "errors"
        warn_noun = "warning" if warn_count == 1 else "warnings"
        return (
            f"DITA-OT {fmt_label}: ❌ {failed}/{total} {map_noun} failed, "
            f"{err_count} {err_noun}, {warn_count} {warn_noun}"
        )

    map_noun = "map" if built == 1 else "maps"
    warn_noun = "warning" if warn_count == 1 else "warnings"
    return f"DITA-OT {fmt_label}: ✅ {built} {map_noun} built, {warn_count} {warn_noun}"


def build_impacted_maps(
    changed_files: list[str] | tuple[str, ...] | set[str],
    store_or_db_path: GraphStore | Path | str,
    repo_path: Path | str | None = None,
    *,
    output_format: str | None = None,
    timeout_seconds: float | None = None,
    dita_ot_home: str | Path | None = None,
    config: DitaOtConfig | None = None,
    mock: bool | None = None,
    max_workers: int | None = None,
    persist: bool = True,
    ditaval_file: str | Path | None = None,
) -> BatchBuildResult:
    """Compute INCLUDES closure for changed_files and run DITA-OT builds up to max_parallel_builds."""
    start_ns = time.perf_counter_ns()
    resolved_repo = Path(repo_path).resolve() if repo_path is not None else None
    cfg = config or load_dita_ot_config(repo_path=resolved_repo)
    fmt = (output_format or cfg.default_format or "html5").strip().lower()
    allowed_formats = cfg.allowed_formats()
    if fmt not in allowed_formats:
        raise ValueError(
            f"Unsupported DITA-OT format '{fmt}'. Allowed formats: {allowed_formats}"
        )

    impacted_maps = compute_includes_closure(
        changed_files,
        store_or_db_path,
        repo_path=resolved_repo,
    )

    if isinstance(store_or_db_path, GraphStore):
        db_target: Path | None = (
            None if store_or_db_path.db_path == ":memory:" else Path(store_or_db_path.db_path)
        )
    else:
        db_str = str(store_or_db_path)
        db_target = None if db_str == ":memory:" else Path(db_str)

    normalized_changed = [
        _normalize_changed_file(f, resolved_repo)
        for f in changed_files
        if _normalize_changed_file(f, resolved_repo)
    ]

    if not impacted_maps:
        duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
        return BatchBuildResult(
            changed_files=normalized_changed,
            impacted_maps=[],
            format=fmt,
            status=BuildStatus.SKIPPED.value,
            builds=[],
            total_maps=0,
            duration=duration,
            summary=format_build_summary([], output_format=fmt),
        )

    workers = max(1, min(int(max_workers or cfg.max_parallel_builds), len(impacted_maps)))

    def _build_one(map_fp: str) -> BuildReport:
        return run_dita_ot_build(
            map_fp,
            repo_path=resolved_repo,
            output_format=fmt,
            timeout_seconds=timeout_seconds,
            dita_ot_home=dita_ot_home,
            config=cfg,
            mock=mock,
            db_path=None,
            persist=False,
            ditaval_file=ditaval_file,
        )

    if workers == 1:
        builds = [_build_one(m) for m in impacted_maps]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            builds = list(pool.map(_build_one, impacted_maps))

    if persist and db_target is not None:
        report_store = BuildReportStore(db_target)
        for b in builds:
            report_store.save_report(b)

    total_warnings = sum(len(b.warnings) for b in builds)
    total_errors = sum(len(b.errors) for b in builds)
    total_broken = sum(len(b.broken_links) for b in builds)
    total_missing = sum(len(b.missing_keys) for b in builds)

    if any(b.status == BuildStatus.FAILED.value for b in builds):
        agg_status = BuildStatus.FAILED.value
    elif any(b.status == BuildStatus.WARNING.value for b in builds):
        agg_status = BuildStatus.WARNING.value
    elif all(b.status == BuildStatus.SKIPPED.value for b in builds):
        agg_status = BuildStatus.SKIPPED.value
    else:
        agg_status = BuildStatus.SUCCESS.value

    duration = round((time.perf_counter_ns() - start_ns) / 1_000_000_000, 4)
    return BatchBuildResult(
        changed_files=normalized_changed,
        impacted_maps=impacted_maps,
        format=fmt,
        status=agg_status,
        builds=builds,
        total_maps=len(builds),
        total_warnings=total_warnings,
        total_errors=total_errors,
        total_broken_links=total_broken,
        total_missing_keys=total_missing,
        duration=duration,
        summary=format_build_summary(builds, output_format=fmt),
    )
