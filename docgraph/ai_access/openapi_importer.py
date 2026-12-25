"""OpenAPI 3.x / Swagger 2.x parser and approval-gated DITA/MDX documentation generator."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import uuid

from lxml import etree
import yaml

from docgraph.graph.models import normalize_path
from docgraph.placement.models import ApprovalRequiredError

_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "options", "head"})
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(value: str, fallback: str = "endpoint") -> str:
    slug = _SLUG_RE.sub("-", (value or "").strip().lower()).strip("-")
    return slug[:64] or fallback


def parse_openapi_spec(spec_text: str, spec_format: str | None = None) -> dict[str, Any]:
    """Parse an OpenAPI 3.x or Swagger 2.x YAML/JSON specification into a normalized dict."""
    raw = str(spec_text or "").strip()
    if not raw:
        raise ValueError("OpenAPI specification text is empty.")

    fmt = (spec_format or "").strip().lower()
    parsed: Any
    if fmt == "json":
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid OpenAPI JSON: {exc}") from exc
    elif fmt in {"yaml", "yml"}:
        try:
            parsed = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid OpenAPI YAML: {exc}") from exc
    else:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            try:
                parsed = yaml.safe_load(raw)
            except yaml.YAMLError as exc:
                raise ValueError(f"Invalid OpenAPI specification (JSON/YAML): {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("OpenAPI specification root must be a JSON/YAML object.")

    spec_version = str(parsed.get("openapi") or parsed.get("swagger") or "").strip()
    if not spec_version:
        raise ValueError("Specification missing required 'openapi' or 'swagger' version field.")

    info = parsed.get("info") if isinstance(parsed.get("info"), dict) else {}
    title = str(info.get("title") or "API Reference").strip()
    version = str(info.get("version") or "1.0.0").strip()
    description = str(info.get("description") or "").strip()

    servers: list[str] = []
    if isinstance(parsed.get("servers"), list):
        for srv in parsed["servers"]:
            if isinstance(srv, dict) and srv.get("url"):
                servers.append(str(srv["url"]).strip())
    elif parsed.get("host"):
        schemes = parsed.get("schemes") if isinstance(parsed.get("schemes"), list) else ["https"]
        scheme = str(schemes[0] if schemes else "https").strip()
        host = str(parsed.get("host") or "").strip()
        base_path = str(parsed.get("basePath") or "").strip()
        servers.append(f"{scheme}://{host}{base_path}")

    paths = parsed.get("paths")
    if not isinstance(paths, dict):
        paths = {}

    operations: list[dict[str, Any]] = []
    for path_key, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        shared_params = (
            path_item.get("parameters") if isinstance(path_item.get("parameters"), list) else []
        )
        for method_key, op in path_item.items():
            m_low = str(method_key).strip().lower()
            if m_low not in _HTTP_METHODS or not isinstance(op, dict):
                continue

            raw_params = list(shared_params)
            if isinstance(op.get("parameters"), list):
                raw_params.extend(op["parameters"])

            norm_params: list[dict[str, Any]] = []
            swagger_body: dict[str, Any] | None = None
            for p in raw_params:
                if not isinstance(p, dict):
                    continue
                p_in = str(p.get("in") or "").strip()
                if p_in == "body":
                    swagger_body = {
                        "required": bool(p.get("required", False)),
                        "description": str(p.get("description") or "").strip(),
                        "content_types": ["application/json"],
                        "schema": p.get("schema") if isinstance(p.get("schema"), dict) else {},
                    }
                    continue
                schema_obj = p.get("schema") if isinstance(p.get("schema"), dict) else {}
                norm_params.append(
                    {
                        "name": str(p.get("name") or "").strip(),
                        "in": p_in,
                        "required": bool(p.get("required", False)),
                        "description": str(p.get("description") or "").strip(),
                        "type": str(schema_obj.get("type") or p.get("type") or "string"),
                    }
                )

            request_body: dict[str, Any] | None = swagger_body
            if isinstance(op.get("requestBody"), dict):
                rb = op["requestBody"]
                content = rb.get("content") if isinstance(rb.get("content"), dict) else {}
                ctypes = [str(k) for k in content.keys()]
                first_schema: dict[str, Any] = {}
                if ctypes and isinstance(content.get(ctypes[0]), dict):
                    sc = content[ctypes[0]].get("schema")
                    if isinstance(sc, dict):
                        first_schema = sc
                request_body = {
                    "required": bool(rb.get("required", False)),
                    "description": str(rb.get("description") or "").strip(),
                    "content_types": ctypes,
                    "schema": first_schema,
                }

            norm_responses: list[dict[str, Any]] = []
            resp_map = op.get("responses") if isinstance(op.get("responses"), dict) else {}
            for status_code, r_obj in resp_map.items():
                if not isinstance(r_obj, dict):
                    continue
                r_content = r_obj.get("content") if isinstance(r_obj.get("content"), dict) else {}
                norm_responses.append(
                    {
                        "status": str(status_code),
                        "description": str(r_obj.get("description") or "").strip(),
                        "content_types": [str(k) for k in r_content.keys()],
                    }
                )

            tags = [str(t).strip() for t in op.get("tags", []) if str(t).strip()] if isinstance(op.get("tags"), list) else []
            summary = str(op.get("summary") or f"{m_low.upper()} {path_key}").strip()
            op_desc = str(op.get("description") or "").strip()
            op_id = str(op.get("operationId") or "").strip() or _slugify(f"{m_low}-{path_key}")

            operations.append(
                {
                    "operation_id": op_id,
                    "method": m_low.upper(),
                    "path": str(path_key),
                    "summary": summary,
                    "description": op_desc,
                    "tags": tags,
                    "parameters": norm_params,
                    "request_body": request_body,
                    "responses": norm_responses,
                }
            )

    return {
        "spec_version": spec_version,
        "title": title,
        "version": version,
        "description": description,
        "servers": servers,
        "operations": operations,
    }


def _render_operation_dita(op: dict[str, Any], spec_title: str, spec_version: str) -> bytes:
    ref_id = _slugify(op.get("operation_id") or f"{op['method']}-{op['path']}", fallback="api-op")
    root = etree.Element("reference", id=f"api-{ref_id}")

    title_el = etree.SubElement(root, "title")
    title_el.text = f"{op['method']} {op['path']} - {op.get('summary') or op['path']}"

    shortdesc = etree.SubElement(root, "shortdesc")
    shortdesc.text = op.get("description") or op.get("summary") or f"{op['method']} {op['path']}"

    prolog = etree.SubElement(root, "prolog")
    metadata = etree.SubElement(prolog, "metadata")
    prodinfo = etree.SubElement(metadata, "prodinfo")
    prodname = etree.SubElement(prodinfo, "prodname")
    prodname.text = spec_title
    vrmlist = etree.SubElement(prodinfo, "vrmlist")
    etree.SubElement(vrmlist, "vrm", version=spec_version)

    refbody = etree.SubElement(root, "refbody")

    ep_sec = etree.SubElement(refbody, "section", id="endpoint")
    ep_title = etree.SubElement(ep_sec, "title")
    ep_title.text = "Endpoint"
    cb = etree.SubElement(ep_sec, "codeblock")
    cb.text = f"{op['method']} {op['path']}"

    params = op.get("parameters") or []
    if params:
        p_sec = etree.SubElement(refbody, "section", id="parameters")
        p_title = etree.SubElement(p_sec, "title")
        p_title.text = "Parameters"
        tbl = etree.SubElement(p_sec, "simpletable")
        sthead = etree.SubElement(tbl, "sthead")
        for col in ("Name", "In", "Type", "Required", "Description"):
            c = etree.SubElement(sthead, "stentry")
            c.text = col
        for p in params:
            row = etree.SubElement(tbl, "strow")
            for val in (
                str(p.get("name") or ""),
                str(p.get("in") or ""),
                str(p.get("type") or "string"),
                "yes" if p.get("required") else "no",
                str(p.get("description") or ""),
            ):
                cell = etree.SubElement(row, "stentry")
                cell.text = val

    rb = op.get("request_body")
    if isinstance(rb, dict):
        rb_sec = etree.SubElement(refbody, "section", id="request-body")
        rb_title = etree.SubElement(rb_sec, "title")
        rb_title.text = "Request Body"
        if rb.get("description"):
            p_el = etree.SubElement(rb_sec, "p")
            p_el.text = str(rb["description"])
        rb_cb = etree.SubElement(rb_sec, "codeblock", outputclass="language-json")
        rb_cb.text = json.dumps(rb.get("schema") or {}, indent=2)

    responses = op.get("responses") or []
    if responses:
        r_sec = etree.SubElement(refbody, "section", id="responses")
        r_title = etree.SubElement(r_sec, "title")
        r_title.text = "Responses"
        rtbl = etree.SubElement(r_sec, "simpletable")
        rhead = etree.SubElement(rtbl, "sthead")
        for col in ("Status", "Description", "Content Types"):
            c = etree.SubElement(rhead, "stentry")
            c.text = col
        for r in responses:
            row = etree.SubElement(rtbl, "strow")
            for val in (
                str(r.get("status") or ""),
                str(r.get("description") or ""),
                ", ".join(r.get("content_types") or []),
            ):
                cell = etree.SubElement(row, "stentry")
                cell.text = val

    return etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)


def _render_operation_mdx(op: dict[str, Any], spec_title: str, spec_version: str, *, is_mdx: bool) -> str:
    tag = (op.get("tags") or ["General"])[0]
    lines = [
        "---",
        f'title: "{op["method"]} {op["path"]}"',
        f'api: "{spec_title} {spec_version}"',
        f'tag: "{tag}"',
        f'method: "{op["method"]}"',
        f'path: "{op["path"]}"',
        "---",
        "",
        f"# {op['method']} `{op['path']}`",
        "",
        op.get("description") or op.get("summary") or "",
        "",
    ]
    params = op.get("parameters") or []
    if params:
        lines.extend(
            [
                "## Parameters",
                "",
                "| Name | In | Type | Required | Description |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for p in params:
            lines.append(
                f"| `{p.get('name', '')}` | {p.get('in', '')} | {p.get('type', 'string')} | "
                f"{'yes' if p.get('required') else 'no'} | {p.get('description', '')} |"
            )
        lines.append("")

    rb = op.get("request_body")
    if isinstance(rb, dict):
        lines.extend(["## Request Body", ""])
        if rb.get("description"):
            lines.extend([str(rb["description"]), ""])
        lines.extend(["```json", json.dumps(rb.get("schema") or {}, indent=2), "```", ""])

    responses = op.get("responses") or []
    if responses:
        lines.extend(["## Responses", "", "| Status | Description | Content Types |", "| --- | --- | --- |"])
        for r in responses:
            ctypes = ", ".join(r.get("content_types") or [])
            lines.append(f"| `{r.get('status', '')}` | {r.get('description', '')} | {ctypes} |")
        lines.append("")

    if is_mdx:
        lines.extend([f'<ApiPlayground method="{op["method"]}" path="{op["path"]}" />', ""])
    return "\n".join(lines).rstrip() + "\n"


def generate_docs_from_openapi(
    spec_dict: dict[str, Any],
    output_dir: str | Path,
    *,
    repo_path: str | Path,
    fmt: str = "dita",
    approval: bool = False,
) -> dict[str, Any]:
    """Generate DITA <reference> XML or MDX documentation files from a parsed OpenAPI spec.

    Strictly requires approval=True and rejects any output path escaping repo_path.
    """
    if approval is not True:
        raise ApprovalRequiredError(
            "Human approval required (approval=True) before generating docs from OpenAPI."
        )

    eff_fmt = (fmt or "dita").strip().lower()
    if eff_fmt not in {"dita", "mdx", "md"}:
        raise ValueError(f"Unsupported format '{fmt}'. Expected 'dita', 'mdx', or 'md'.")

    repo_root = Path(repo_path).resolve()
    raw_out = str(output_dir or "").strip()
    if not raw_out or "\x00" in raw_out:
        raise ValueError("Output directory must be a non-empty valid path within the repository.")

    out_candidate = Path(raw_out)
    target_dir = (out_candidate if out_candidate.is_absolute() else (repo_root / out_candidate)).resolve()
    if not target_dir.is_relative_to(repo_root):
        raise ValueError("Output directory escapes repository root (path traversal blocked).")

    if not isinstance(spec_dict, dict):
        raise ValueError("spec_dict must be a dictionary.")

    operations = spec_dict.get("operations")
    if not isinstance(operations, list):
        raise ValueError("spec_dict must contain an 'operations' list.")

    spec_title = str(spec_dict.get("title") or "API Reference").strip()
    spec_version = str(spec_dict.get("version") or "1.0.0").strip()

    target_dir.mkdir(parents=True, exist_ok=True)
    generated_files: list[str] = []
    used_names: set[str] = set()

    for op in operations:
        if not isinstance(op, dict):
            continue
        base_slug = _slugify(
            op.get("operation_id") or f"{op.get('method', 'get')}-{op.get('path', 'op')}",
            fallback="endpoint",
        )
        slug = base_slug
        counter = 2
        while slug in used_names:
            slug = f"{base_slug}-{counter}"
            counter += 1
        used_names.add(slug)

        ext = ".dita" if eff_fmt == "dita" else (".mdx" if eff_fmt == "mdx" else ".md")
        file_path = (target_dir / f"{slug}{ext}").resolve()
        if not file_path.is_relative_to(target_dir):
            raise ValueError("Generated file path escapes target output directory.")

        if eff_fmt == "dita":
            file_path.write_bytes(_render_operation_dita(op, spec_title, spec_version))
        else:
            file_path.write_text(
                _render_operation_mdx(op, spec_title, spec_version, is_mdx=(eff_fmt == "mdx")),
                encoding="utf-8",
            )
        generated_files.append(normalize_path(file_path.relative_to(repo_root).as_posix()))

    if eff_fmt == "dita" and generated_files:
        map_path = (target_dir / "api-reference.ditamap").resolve()
        if not map_path.is_relative_to(target_dir):
            raise ValueError("Generated map path escapes target output directory.")
        map_root = etree.Element("map", id=_slugify(f"api-{spec_title}", fallback="api-map"))
        title_el = etree.SubElement(map_root, "title")
        title_el.text = f"{spec_title} ({spec_version})"
        for rel in generated_files:
            etree.SubElement(map_root, "topicref", href=Path(rel).name)
        map_path.write_bytes(
            etree.tostring(map_root, encoding="utf-8", xml_declaration=True, pretty_print=True)
        )
        generated_files.append(normalize_path(map_path.relative_to(repo_root).as_posix()))

    return {
        "title": spec_title,
        "version": spec_version,
        "format": eff_fmt,
        "output_dir": normalize_path(target_dir.relative_to(repo_root).as_posix())
        if target_dir != repo_root
        else ".",
        "operations_count": len(operations),
        "generated_files": generated_files,
    }


def _ensure_openapi_table(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS openapi_specs (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                version TEXT NOT NULL DEFAULT '1.0.0',
                spec_format TEXT NOT NULL DEFAULT 'json',
                raw_spec TEXT NOT NULL,
                generated_files_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            )
            """
        )


def save_openapi_spec(
    db_path: Path | str,
    spec_dict: dict[str, Any],
    raw_spec: str,
    spec_format: str = "yaml",
    spec_id: str | None = None,
) -> dict[str, Any]:
    """Persist an imported OpenAPI specification in SQLite."""
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    ops = spec_dict.get("operations") if isinstance(spec_dict.get("operations"), list) else []
    title = str(spec_dict.get("title") or "API Reference")
    version = str(spec_dict.get("version") or "1.0.0")
    eff_id = (spec_id or "").strip() or f"oas-{uuid.uuid4().hex[:12]}"
    conn = sqlite3.connect(str(db), check_same_thread=False)
    try:
        _ensure_openapi_table(conn)
        with conn:
            conn.execute(
                """
                INSERT INTO openapi_specs (
                    id, title, version, spec_format, raw_spec, generated_files_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eff_id,
                    title,
                    version,
                    spec_format,
                    raw_spec,
                    "[]",
                    ts,
                ),
            )
    finally:
        conn.close()
    return {
        "id": eff_id,
        "title": title,
        "version": version,
        "spec_format": spec_format,
        "operations_count": len(ops),
        "servers": spec_dict.get("servers") or [],
        "operations": ops,
        "generated_files": [],
        "created_at": ts,
    }


def record_openapi_generated_files(
    db_path: Path | str,
    spec_id: str,
    generated_files: list[str],
) -> None:
    """Update generated_files_json for an OpenAPI spec after approved doc generation."""
    db = Path(db_path)
    if not db.exists():
        return
    conn = sqlite3.connect(str(db), check_same_thread=False)
    try:
        _ensure_openapi_table(conn)
        with conn:
            conn.execute(
                "UPDATE openapi_specs SET generated_files_json = ? WHERE id = ?",
                (json.dumps(generated_files), str(spec_id)),
            )
    finally:
        conn.close()


def list_openapi_specs(db_path: Path | str) -> list[dict[str, Any]]:
    """List imported OpenAPI specifications ordered newest first."""
    db = Path(db_path)
    if not db.exists():
        return []
    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_openapi_table(conn)
        rows = conn.execute(
            """
            SELECT id, title, version, spec_format, raw_spec, generated_files_json, created_at
            FROM openapi_specs ORDER BY created_at DESC, rowid DESC
            """
        ).fetchall()
        items: list[dict[str, Any]] = []
        for r in rows:
            try:
                parsed = parse_openapi_spec(str(r["raw_spec"] or ""), spec_format=str(r["spec_format"] or ""))
            except ValueError:
                parsed = {"servers": [], "operations": []}
            try:
                gen_files = json.loads(r["generated_files_json"] or "[]")
            except json.JSONDecodeError:
                gen_files = []
            ops = parsed.get("operations") or []
            items.append(
                {
                    "id": str(r["id"]),
                    "title": str(r["title"]),
                    "version": str(r["version"]),
                    "spec_format": str(r["spec_format"]),
                    "operations_count": len(ops),
                    "servers": parsed.get("servers") or [],
                    "operations": ops,
                    "generated_files": gen_files,
                    "created_at": str(r["created_at"]),
                }
            )
        return items
    finally:
        conn.close()


def get_openapi_spec(db_path: Path | str, spec_id: str | int) -> dict[str, Any] | None:
    """Fetch one imported OpenAPI specification including parsed dict."""
    db = Path(db_path)
    if not db.exists():
        return None
    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_openapi_table(conn)
        row = conn.execute(
            "SELECT * FROM openapi_specs WHERE id = ?",
            (str(spec_id),),
        ).fetchone()
        if row is None:
            return None
        try:
            parsed = parse_openapi_spec(
                str(row["raw_spec"] or ""),
                spec_format=str(row["spec_format"] or ""),
            )
        except ValueError:
            parsed = {"title": str(row["title"]), "version": str(row["version"]), "servers": [], "operations": []}
        try:
            gen_files = json.loads(row["generated_files_json"] or "[]")
        except json.JSONDecodeError:
            gen_files = []
        ops = parsed.get("operations") or []
        return {
            "id": str(row["id"]),
            "title": str(row["title"]),
            "version": str(row["version"]),
            "spec_format": str(row["spec_format"]),
            "operations_count": len(ops),
            "generated_files": gen_files,
            "parsed": parsed,
            "created_at": str(row["created_at"]),
        }
    finally:
        conn.close()
