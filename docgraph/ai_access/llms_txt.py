"""Generate concise llms.txt and full llms-full.txt projections from indexed DocGraph docs."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

from lxml import etree

from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore
from docgraph.parser.dita_parser import localname, make_secure_xml_parser

_SKIP_STATUSES = frozenset({"deprecated", "archived"})
_FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$", re.MULTILINE)


def _normalize_ws(text: str) -> str:
    return " ".join((text or "").split())


def _truncate(text: str, max_len: int = 160) -> str:
    clean = _normalize_ws(text)
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip() + "..."


def _matches_filter(
    item: dict[str, Any],
    *,
    product: str | None,
    version: str | None,
) -> bool:
    status = str(item.get("status") or "").strip().lower()
    if status in _SKIP_STATUSES:
        return False
    if product and str(item.get("product") or "").strip().lower() != product.strip().lower():
        return False
    if version and str(item.get("version") or "").strip().lower() != version.strip().lower():
        return False
    return True


def _try_rust_llms(
    repo_path: Path,
    db_path: Path,
    *,
    product: str | None = None,
    version: str | None = None,
) -> str | None:
    """Invoke optional docgraph-mcp-rs binary for llms.txt generation if present on PATH."""
    binary = shutil.which("docgraph-mcp-rs")
    if not binary:
        return None
    cmd = [binary, "llms", "--repo", str(repo_path), "--db", str(db_path)]
    if product:
        cmd.extend(["--product", product])
    if version:
        cmd.extend(["--version", version])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout if proc.stdout.endswith("\n") else proc.stdout + "\n"
    return None


def _extract_dita_snippet(full_path: Path) -> str:
    try:
        raw = full_path.read_bytes()
        if not raw.strip():
            return ""
        root = etree.fromstring(raw, parser=make_secure_xml_parser())
    except (OSError, etree.XMLSyntaxError, ValueError):
        return ""

    for el in root:
        if isinstance(el.tag, str) and localname(el) == "shortdesc":
            txt = _normalize_ws("".join(el.itertext()))
            if txt:
                return _truncate(txt)

    for el in root.iter():
        if isinstance(el.tag, str) and localname(el) == "p":
            txt = _normalize_ws("".join(el.itertext()))
            if txt:
                return _truncate(txt)

    return ""


def _extract_md_title_and_snippet(full_path: Path) -> tuple[str, str]:
    try:
        text = full_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return full_path.stem, ""
    body = _FRONTMATTER_RE.sub("", text).strip()
    title = full_path.stem
    m = _HEADING_RE.search(body)
    if m:
        title = m.group(1).strip()
    snippet = ""
    for para in re.split(r"\n\s*\n", body):
        stripped = para.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("```"):
            continue
        snippet = _truncate(stripped)
        break
    return title, snippet


def _element_to_markdown(el: etree._Element, heading_level: int = 2) -> str:
    """Convert a DITA body/section element subtree into clean LLM-friendly Markdown."""
    if not isinstance(el.tag, str):
        return ""
    tag = localname(el)

    if tag in {"prolog", "titlealts"}:
        return ""
    if tag == "title":
        txt = _normalize_ws("".join(el.itertext()))
        if not txt:
            return ""
        return f"{'#' * min(6, max(1, heading_level))} {txt}"
    if tag == "shortdesc":
        txt = _normalize_ws("".join(el.itertext()))
        return txt
    if tag == "codeblock":
        lang = (el.attrib.get("outputclass") or "").strip().replace("language-", "")
        code_text = "".join(el.itertext()).strip("\n")
        return f"```{lang}\n{code_text}\n```" if code_text else ""
    if tag in {"ul", "ol"}:
        items: list[str] = []
        for idx, child in enumerate(el, start=1):
            if not isinstance(child.tag, str) or localname(child) != "li":
                continue
            prefix = f"{idx}." if tag == "ol" else "-"
            txt = _normalize_ws("".join(child.itertext()))
            if txt:
                items.append(f"{prefix} {txt}")
        return "\n".join(items)
    if tag == "steps":
        items = []
        for idx, child in enumerate(el, start=1):
            if not isinstance(child.tag, str) or localname(child) != "step":
                continue
            txt = _normalize_ws("".join(child.itertext()))
            if txt:
                items.append(f"{idx}. {txt}")
        return "\n".join(items)
    if tag in {"simpletable", "table"}:
        rows_md: list[str] = []
        for row_el in el.iter():
            if not isinstance(row_el.tag, str):
                continue
            rtag = localname(row_el)
            if rtag in {"sthead", "strow", "row"}:
                cells = [
                    _normalize_ws("".join(c.itertext()))
                    for c in row_el
                    if isinstance(c.tag, str) and localname(c) in {"stentry", "entry"}
                ]
                if cells:
                    rows_md.append("| " + " | ".join(cells) + " |")
                    if rtag == "sthead":
                        rows_md.append("| " + " | ".join("---" for _ in cells) + " |")
        return "\n".join(rows_md)
    if tag == "note":
        note_type = (el.attrib.get("type") or "note").strip().upper()
        txt = _normalize_ws("".join(el.itertext()))
        return f"> **{note_type}:** {txt}" if txt else ""
    if tag == "p":
        parts: list[str] = []
        if el.text:
            parts.append(el.text)
        for child in el:
            if isinstance(child.tag, str):
                ctag = localname(child)
                ctxt = _normalize_ws("".join(child.itertext()))
                if ctag == "xref" and child.attrib.get("href"):
                    label = ctxt or child.attrib["href"]
                    parts.append(f"[{label}]({child.attrib['href']})")
                elif ctag in {"codeph", "cmdname", "parmname", "option"}:
                    parts.append(f"`{ctxt}`" if ctxt else "")
                elif ctag in {"b", "uicontrol", "wintitle"}:
                    parts.append(f"**{ctxt}**" if ctxt else "")
                else:
                    parts.append(ctxt)
            if child.tail:
                parts.append(child.tail)
        return _normalize_ws("".join(parts))
    if tag in {"body", "conbody", "taskbody", "refbody", "section", "example", "context", "prereq", "result"}:
        blocks: list[str] = []
        next_level = heading_level + 1 if tag == "section" else heading_level
        for child in el:
            md = _element_to_markdown(child, heading_level=next_level)
            if md:
                blocks.append(md)
        return "\n\n".join(blocks)

    fallback = _normalize_ws("".join(el.itertext()))
    return fallback


def _dita_file_to_markdown(full_path: Path, topic_meta: dict[str, Any]) -> str:
    try:
        raw = full_path.read_bytes()
        if not raw.strip():
            return ""
        root = etree.fromstring(raw, parser=make_secure_xml_parser())
    except (OSError, etree.XMLSyntaxError, ValueError):
        return ""

    title = str(topic_meta.get("title") or "").strip()
    if not title:
        for el in root:
            if isinstance(el.tag, str) and localname(el) == "title":
                title = _normalize_ws("".join(el.itertext()))
                break
    title = title or full_path.stem

    fp = normalize_path(str(topic_meta.get("file_path") or full_path.name))
    tid = str(topic_meta.get("id") or root.attrib.get("id") or "")
    product = str(topic_meta.get("product") or "")
    version = str(topic_meta.get("version") or "")

    meta_parts = [f"Source: `{fp}`"]
    if tid:
        meta_parts.append(f"ID: `{tid}`")
    if product:
        meta_parts.append(f"Product: `{product}`")
    if version:
        meta_parts.append(f"Version: `{version}`")

    sections: list[str] = [f"# {title}", " | ".join(meta_parts)]
    for child in root:
        if not isinstance(child.tag, str):
            continue
        if localname(child) in {"title", "prolog", "titlealts"}:
            continue
        md = _element_to_markdown(child, heading_level=2)
        if md:
            sections.append(md)
    return "\n\n".join(sections).strip()


def _load_topics_and_maps(
    repo: Path,
    db: Path,
    *,
    product: str | None,
    version: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]]:
    topics: list[dict[str, Any]] = []
    maps: list[dict[str, Any]] = []
    map_to_topics: dict[str, list[str]] = {}

    if db.exists():
        with GraphStore(db) as store:
            all_topics = store.get_topics(product=product or None, version=version or None)
            topics = [t for t in all_topics if _matches_filter(t, product=product, version=version)]
            maps = store.get_maps(product=product or None, version=version or None)
            active_topic_keys = {str(t.get("node_key") or "") for t in topics}
            topic_key_to_fp = {
                str(t.get("node_key") or ""): normalize_path(str(t.get("file_path") or ""))
                for t in topics
            }
            for edge in store.get_edges(edge_type="INCLUDES"):
                src = str(edge.get("source") or "")
                tgt = str(edge.get("target") or "")
                if tgt in active_topic_keys:
                    map_to_topics.setdefault(src, [])
                    fp = topic_key_to_fp[tgt]
                    if fp and fp not in map_to_topics[src]:
                        map_to_topics[src].append(fp)

    # Include any standalone Markdown/MDX documentation files inside repo.
    existing_fps = {normalize_path(str(t.get("file_path") or "")) for t in topics}
    for ext in ("*.md", "*.mdx"):
        for md_file in sorted(repo.rglob(ext)):
            rel_parts = md_file.relative_to(repo).parts
            if any(p.startswith(".") or p in {"node_modules", "__pycache__"} for p in rel_parts):
                continue
            rel = normalize_path(md_file.relative_to(repo).as_posix())
            if rel in existing_fps or rel.lower().startswith(("readme", "agents", "changelog")):
                continue
            title, _ = _extract_md_title_and_snippet(md_file)
            topics.append(
                {
                    "node_key": f"{rel}||",
                    "id": md_file.stem,
                    "title": title,
                    "file_path": rel,
                    "product": product or "",
                    "version": version or "",
                    "status": "active",
                    "topic_type": "markdown",
                }
            )
            existing_fps.add(rel)

    topics.sort(key=lambda t: str(t.get("file_path") or ""))
    return topics, maps, map_to_topics


def generate_llms_txt(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    product: str | None = None,
    version: str | None = None,
) -> str:
    """Generate a concise llms.txt navigation index for LLM agents."""
    repo = Path(repo_path).resolve()
    db = Path(db_path)

    rust_out = _try_rust_llms(repo, db, product=product, version=version)
    if rust_out is not None:
        return rust_out

    topics, maps, map_to_topics = _load_topics_and_maps(
        repo,
        db,
        product=product,
        version=version,
    )

    project_name = (
        (product or "").strip()
        or next((str(t.get("product") or "").strip() for t in topics if t.get("product")), "")
        or next((str(m.get("title") or "").strip() for m in maps if m.get("title")), "")
        or repo.name
    )

    summary_bits = [f"{len(topics)} indexed documentation topic(s)"]
    if maps:
        summary_bits.append(f"across {len(maps)} map(s)")
    if product:
        summary_bits.append(f"for product {product}")
    if version:
        summary_bits.append(f"version {version}")
    lines = [
        f"# {project_name}",
        "",
        f"> Documentation index generated by DocGraph: {' '.join(summary_bits)}.",
        "",
    ]

    topic_by_fp = {normalize_path(str(t.get("file_path") or "")): t for t in topics}
    placed_fps: set[str] = set()

    def _format_entry(t: dict[str, Any]) -> str:
        fp = normalize_path(str(t.get("file_path") or ""))
        full = repo / fp
        title = str(t.get("title") or "").strip() or full.stem
        if fp.lower().endswith((".md", ".mdx")):
            md_title, snippet = _extract_md_title_and_snippet(full)
            if not t.get("title"):
                title = md_title
        else:
            snippet = _extract_dita_snippet(full)
        if snippet:
            return f"- [{title}]({fp}): {snippet}"
        return f"- [{title}]({fp})"

    for m in sorted(maps, key=lambda x: str(x.get("file_path") or "")):
        m_key = str(m.get("node_key") or "")
        fps = [fp for fp in map_to_topics.get(m_key, []) if fp in topic_by_fp]
        if not fps:
            continue
        map_title = str(m.get("title") or "").strip() or str(m.get("file_path") or "Map")
        lines.append(f"## {map_title}")
        for fp in fps:
            lines.append(_format_entry(topic_by_fp[fp]))
            placed_fps.add(fp)
        lines.append("")

    remaining = [t for t in topics if normalize_path(str(t.get("file_path") or "")) not in placed_fps]
    if remaining:
        lines.append("## Topics")
        for t in remaining:
            lines.append(_format_entry(t))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def generate_llms_full_txt(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    product: str | None = None,
    version: str | None = None,
) -> str:
    """Generate a full LLM-chunked Markdown projection from indexed documentation topics."""
    repo = Path(repo_path).resolve()
    db = Path(db_path)

    topics, _, _ = _load_topics_and_maps(
        repo,
        db,
        product=product,
        version=version,
    )

    chunks: list[str] = []
    for t in topics:
        fp = normalize_path(str(t.get("file_path") or ""))
        full = repo / fp
        if not full.is_file():
            continue
        if fp.lower().endswith((".md", ".mdx")):
            try:
                content = full.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            body = _FRONTMATTER_RE.sub("", content).strip()
            title = str(t.get("title") or "").strip() or full.stem
            if not body.startswith("#"):
                body = f"# {title}\n\n{body}"
            chunks.append(f"Source: `{fp}`\n\n{body}".strip())
        else:
            md = _dita_file_to_markdown(full, t)
            if md:
                chunks.append(md)

    if not chunks:
        return "# Documentation\n\n> No indexed topics available.\n"

    return "\n\n---\n\n".join(chunks).rstrip() + "\n"
