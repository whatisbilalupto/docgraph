"""DocGraph v4 self-updating automation pipelines with strict approval gates.

Every pipeline is strictly draft-only: it NEVER mutates documentation files directly.
Applying any generated draft requires calling `approve_automation_run(..., approval=True)`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import difflib
from pathlib import Path, PurePosixPath
import re
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import yaml

from docgraph.agent.client import LLMClient
from docgraph.agent.config import LLMConfig, LLMProvider, parse_llm_config_dict
from docgraph.automations.code_graph import resolve_docs_for_symbols
from docgraph.automations.models import ApprovalRequiredError, AutomationRunResult
from docgraph.automations.store import AutomationStore
from docgraph.graph import GraphStore, normalize_path

_DOC_EXTENSIONS = frozenset({".dita", ".ditamap", ".bookmap", ".md", ".mdx"})
_SKIP_DIR_PARTS = frozenset({".git", ".docgraph", "node_modules", ".venv", "__pycache__"})
_HISTORICAL_MARKERS = ("changelog", "release-notes", "release_notes", "archive", "whats-new")

_COMMON_STOP_TOKENS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "none",
        "true",
        "false",
        "return",
        "import",
        "def",
        "class",
        "const",
        "function",
        "async",
        "await",
        "self",
        "args",
        "kwargs",
        "str",
        "int",
        "bool",
        "dict",
        "list",
        "init",
        "main",
        "test",
        "path",
        "file",
        "line",
        "true",
        "null",
        "void",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_resolve_under_repo(repo_path: Path | str, rel_path: str) -> Path:
    """Resolve `rel_path` strictly inside `repo_path`, blocking all traversal attempts."""
    raw = str(rel_path or "").strip()
    if not raw:
        raise ValueError("Path traversal blocked: empty file path.")
    if "\x00" in raw:
        raise ValueError(f"Path traversal blocked: null byte in '{raw}'.")

    normalized_slashes = raw.replace("\\", "/")
    if normalized_slashes.startswith("/") or re.match(r"^[A-Za-z]:", normalized_slashes):
        raise ValueError(f"Path traversal blocked: absolute path '{raw}' is not allowed.")

    posix = PurePosixPath(normalized_slashes)
    if ".." in posix.parts:
        raise ValueError(f"Path traversal blocked: parent reference in '{raw}'.")

    repo_root = Path(repo_path).resolve()
    candidate = (repo_root / normalized_slashes).resolve()
    try:
        candidate.relative_to(repo_root)
    except ValueError as exc:
        raise ValueError(
            f"Path traversal blocked: '{raw}' resolves outside repository root."
        ) from exc
    return candidate


def _coerce_llm_config(llm_config: LLMConfig | dict[str, Any] | None) -> LLMConfig | None:
    if llm_config is None:
        return None
    if isinstance(llm_config, LLMConfig):
        return llm_config
    if isinstance(llm_config, dict):
        try:
            return parse_llm_config_dict(llm_config)
        except Exception:
            return None
    return None


def _try_llm_summary(
    system_prompt: str,
    user_prompt: str,
    llm_config: LLMConfig | dict[str, Any] | None,
) -> tuple[str | None, str]:
    """Attempt an optional LLM call; return `(None, 'rule-based')` on any failure."""
    cfg = _coerce_llm_config(llm_config)
    if cfg is None or cfg.provider == LLMProvider.RULE_BASED:
        return None, "rule-based"
    try:
        text = LLMClient(cfg).chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=min(int(cfg.max_tokens), 800),
        )
        cleaned = text.strip()
        if cleaned:
            return cleaned, "llm"
    except Exception:
        pass
    return None, "rule-based"


def _iter_repo_doc_files(repo_root: Path) -> list[str]:
    """Discover safe doc files under `repo_root` without following escapes."""
    found: list[str] = []
    if not repo_root.exists():
        return found
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in _DOC_EXTENSIONS:
            continue
        try:
            rel = path.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            continue
        parts = rel.split("/")
        if any(part in _SKIP_DIR_PARTS for part in parts[:-1]):
            continue
        found.append(rel)
    return found


def _load_graph_topics(db_path: Path | str) -> list[dict[str, Any]]:
    db = Path(db_path)
    if not db.exists():
        return []
    try:
        store = GraphStore(db)
        try:
            return store.get_topics()
        finally:
            store.close()
    except Exception:
        return []


def _extract_diff_info(
    diff_text: str,
    pr_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract changed file paths, removed identifiers, and added identifiers from diff/PR."""
    changed_files: list[str] = []
    seen_files: set[str] = set()
    removed_ids: list[str] = []
    added_ids: list[str] = []
    seen_removed: set[str] = set()
    seen_added: set[str] = set()
    titles: list[str] = []

    def _add_file(fp: str) -> None:
        cleaned = fp.strip().replace("\\", "/")
        if cleaned.startswith(("a/", "b/")):
            cleaned = cleaned[2:]
        if not cleaned or cleaned == "/dev/null":
            return
        if cleaned not in seen_files:
            seen_files.add(cleaned)
            changed_files.append(cleaned)

    combined_diff = diff_text or ""
    if isinstance(pr_payload, dict):
        pr_obj = pr_payload.get("pull_request") or pr_payload.get("object_attributes")
        if isinstance(pr_obj, dict):
            title = str(pr_obj.get("title") or "").strip()
            if title:
                titles.append(title)
            if not combined_diff and isinstance(pr_obj.get("diff"), str):
                combined_diff = pr_obj["diff"]
        elif isinstance(pr_payload.get("title"), str) and pr_payload["title"].strip():
            titles.append(pr_payload["title"].strip())

        if not combined_diff and isinstance(pr_payload.get("diff"), str):
            combined_diff = pr_payload["diff"]

        for key in ("changed_files", "files"):
            raw_files = pr_payload.get(key)
            if isinstance(raw_files, list):
                for item in raw_files:
                    if isinstance(item, str):
                        _add_file(item)
                    elif isinstance(item, dict):
                        fn = str(item.get("filename") or item.get("path") or item.get("new_path") or "")
                        if fn:
                            _add_file(fn)
                        patch = item.get("patch")
                        if isinstance(patch, str) and patch.strip():
                            combined_diff = f"{combined_diff}\n{patch}" if combined_diff else patch

        for commit in pr_payload.get("commits") or []:
            if isinstance(commit, dict):
                msg = str(commit.get("message") or commit.get("title") or "").strip()
                if msg:
                    titles.append(msg.splitlines()[0])
                for ck in ("added", "modified", "removed"):
                    for fp in commit.get(ck) or []:
                        if isinstance(fp, str):
                            _add_file(fp)

    def _collect_tokens(line: str, bucket: list[str], seen: set[str]) -> None:
        # CLI flags first (e.g. --legacy-init)
        for flag in re.findall(r"--[a-zA-Z0-9][a-zA-Z0-9_-]{1,40}", line):
            if flag not in seen:
                seen.add(flag)
                bucket.append(flag)
        # API routes (e.g. /api/v2/export)
        for route in re.findall(r"/[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+", line):
            if route not in seen and not route.startswith(("/dev/", "/a/", "/b/")):
                seen.add(route)
                bucket.append(route)
        # Identifiers (camelCase, snake_case, hyphenated CLI names, CamelCase)
        for tok in re.findall(r"\b[A-Za-z_][A-Za-z0-9_-]{2,40}\b", line):
            low = tok.lower()
            if low in _COMMON_STOP_TOKENS:
                continue
            if "_" in tok or "-" in tok or any(c.isupper() for c in tok[1:]):
                if tok not in seen:
                    seen.add(tok)
                    bucket.append(tok)

    for raw_line in combined_diff.splitlines():
        if raw_line.startswith("diff --git "):
            parts = raw_line.split()
            if len(parts) >= 4:
                _add_file(parts[3])
            continue
        if raw_line.startswith("+++ ") and not raw_line.startswith("+++ /dev/null"):
            _add_file(raw_line[4:].strip())
            continue
        if raw_line.startswith("--- ") and not raw_line.startswith("--- /dev/null"):
            _add_file(raw_line[4:].strip())
            continue
        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            _collect_tokens(raw_line[1:], added_ids, seen_added)
        elif raw_line.startswith("-") and not raw_line.startswith("---"):
            _collect_tokens(raw_line[1:], removed_ids, seen_removed)

    return {
        "changed_files": changed_files,
        "removed_ids": removed_ids,
        "added_ids": added_ids,
        "titles": titles,
        "raw_diff": combined_diff,
    }


def _slugify(value: str, default: str = "vnext") -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", (value or "").strip().lower()).strip("-._")
    slug = slug.replace("..", "")
    return slug or default


def _build_draft_change_yaml(
    *,
    change_id: str,
    change_type: str,
    product: str,
    version: str,
    description: str,
    target_topics: list[str],
    old_command: str | None = None,
    new_command: str | None = None,
    old_term: str | None = None,
    new_term: str | None = None,
    replacement_version: str | None = None,
) -> str:
    payload: dict[str, Any] = {
        "change_id": change_id,
        "type": change_type,
        "product": product or "DocGraph",
        "version": version or "1.0",
        "action_mode": "mode_b",
        "target_topics": target_topics,
        "description": description,
    }
    if old_command and new_command:
        payload["old_command"] = old_command
        payload["new_command"] = new_command
    if old_term and new_term:
        payload["old_term"] = old_term
        payload["new_term"] = new_term
    if replacement_version:
        payload["replacement_version"] = replacement_version
    return yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)


def _append_review_note(rel_path: str, original_text: str, note_text: str) -> str:
    """Produce a proposed file version with a non-destructive suggestion note."""
    ext = Path(rel_path).suffix.lower()
    if ext in (".dita", ".ditamap", ".bookmap", ".xml"):
        safe_note = note_text.replace("--", "- -")
        comment = f"<!-- DOCGRAPH-DRAFT: {safe_note} -->\n"
        close_match = re.search(r"</(?:concept|task|reference|topic|map|bookmap)\s*>", original_text)
        if close_match:
            idx = close_match.start()
            return original_text[:idx] + f"  {comment}" + original_text[idx:]
        return original_text + ("\n" if original_text and not original_text.endswith("\n") else "") + comment

    comment = f"\n<!-- DOCGRAPH-DRAFT: {note_text} -->\n"
    return original_text + comment


def run_update_from_code(
    repo_path: Path | str,
    db_path: Path | str,
    diff_text: str = "",
    pr_payload: dict[str, Any] | None = None,
    llm_config: LLMConfig | dict[str, Any] | None = None,
) -> AutomationRunResult:
    """Inspect a code diff / PR payload and draft doc updates without mutating files."""
    repo_root = Path(repo_path).resolve()
    info = _extract_diff_info(diff_text, pr_payload)

    changed_files: list[str] = info["changed_files"]
    removed_ids: list[str] = info["removed_ids"]
    added_ids: list[str] = info["added_ids"]
    titles: list[str] = info["titles"]

    # Map removed -> added replacement candidates for clearer draft diffs
    added_flags = [tok for tok in added_ids if tok.startswith("--")]
    removed_flags = [tok for tok in removed_ids if tok.startswith("--")]
    flag_pairs = list(zip(removed_flags, added_flags))

    # Build lookup terms from removed identifiers and changed code file stems
    file_stems = [
        Path(fp).stem
        for fp in changed_files
        if Path(fp).stem and Path(fp).stem.lower() not in _COMMON_STOP_TOKENS and len(Path(fp).stem) >= 3
    ]
    search_terms = list(dict.fromkeys([*removed_ids, *added_ids, *file_stems]))

    # Cross-graph code-to-doc edge lookup (from docgraph.json codeGraph)
    code_graph_hits = resolve_docs_for_symbols([*changed_files, *search_terms], repo_root)
    code_graph_docs = {
        normalize_path(h["doc_path"]) for h in code_graph_hits if h.get("doc_path")
    }
    code_graph_symbols_by_doc: dict[str, list[str]] = {}
    for h in code_graph_hits:
        doc_fp = normalize_path(h.get("doc_path", ""))
        if doc_fp:
            code_graph_symbols_by_doc.setdefault(doc_fp, []).append(h["symbol"])

    topics = _load_graph_topics(db_path)
    doc_files = list(dict.fromkeys([normalize_path(t["file_path"]) for t in topics if t.get("file_path")]))
    for cg_fp in sorted(code_graph_docs):
        if cg_fp not in doc_files:
            doc_files.append(cg_fp)
    for disk_fp in _iter_repo_doc_files(repo_root):
        if disk_fp not in doc_files:
            doc_files.append(disk_fp)

    topic_meta: dict[str, dict[str, Any]] = {}
    for t in topics:
        fp = normalize_path(str(t.get("file_path") or ""))
        if fp and fp not in topic_meta:
            topic_meta[fp] = t

    summary_changed: list[str] = []
    summary_covered: list[str] = []
    target_files: list[str] = []
    diff_chunks: list[str] = []
    detected_product = ""
    detected_version = ""

    for rel_fp in sorted(doc_files):
        try:
            full = _safe_resolve_under_repo(repo_root, rel_fp)
        except ValueError:
            continue
        if not full.is_file():
            continue
        try:
            text = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        low_path = rel_fp.lower()
        low_text = text.lower()
        is_historical = any(m in low_path for m in _HISTORICAL_MARKERS)

        matched_removed = [tok for tok in removed_ids if tok in text]
        matched_added = [tok for tok in added_ids if tok in text]
        matched_stems = [stem for stem in file_stems if re.search(rf"\b{re.escape(stem)}\b", low_text, re.IGNORECASE)]
        directly_changed = rel_fp in changed_files
        linked_via_code_graph = rel_fp in code_graph_docs

        if not (matched_removed or matched_added or matched_stems or directly_changed or linked_via_code_graph):
            continue

        meta = topic_meta.get(rel_fp, {})
        if not detected_product and meta.get("product"):
            detected_product = str(meta["product"])
        if not detected_version and meta.get("version"):
            detected_version = str(meta["version"])

        if is_historical:
            summary_covered.append(f"{rel_fp} (historical/changelog excluded)")
            continue

        if matched_added and not matched_removed and not directly_changed:
            summary_covered.append(
                f"{rel_fp} (already references {', '.join(matched_added[:3])})"
            )
            continue

        # Topic needs a draft update
        target_files.append(rel_fp)
        proposed = text
        reasons: list[str] = []
        for old_f, new_f in flag_pairs:
            if old_f in proposed:
                proposed = proposed.replace(old_f, new_f)
                reasons.append(f"replace {old_f} -> {new_f}")
        if proposed == text:
            focus = ", ".join((matched_removed or matched_stems or changed_files)[:3])
            note = f"Code update impacts {focus}; review and update topic accordingly."
            if added_ids:
                note += f" New symbols: {', '.join(added_ids[:3])}."
            proposed = _append_review_note(rel_fp, text, note)
            reasons.append(f"references {focus}")
        else:
            if matched_removed:
                other_removed = [r for r in matched_removed if all(r != o for o, _ in flag_pairs)]
                if other_removed:
                    reasons.append(f"also mentions {', '.join(other_removed[:2])}")

        summary_changed.append(f"{rel_fp}: {'; '.join(reasons)}")
        file_diff = "".join(
            difflib.unified_diff(
                text.splitlines(keepends=True),
                proposed.splitlines(keepends=True),
                fromfile=f"a/{rel_fp}",
                tofile=f"b/{rel_fp}",
            )
        )
        if file_diff:
            diff_chunks.append(file_diff)

    if not target_files and not summary_covered:
        reason = (
            f"No documentation topics matched changed files ({', '.join(changed_files[:5]) or 'none'}) "
            f"or identifiers ({', '.join(search_terms[:5]) or 'none'})."
        )
        return AutomationRunResult(
            trigger_type="webhook",
            status="noop",
            summary_changed=[],
            summary_covered=[],
            summary_reason=reason,
            draft_diff="",
            change_yaml="",
            target_files=[],
            approval_required=True,
            mode="rule-based",
            created_at=_utc_now_iso(),
        )

    reason_parts: list[str] = []
    if titles:
        reason_parts.append(f"PR: {titles[0]}")
    if summary_changed:
        reason_parts.append(f"{len(summary_changed)} topic(s) need updates due to code changes.")
    if summary_covered:
        reason_parts.append(f"{len(summary_covered)} topic(s) already covered or excluded.")
    if removed_ids:
        reason_parts.append(f"Removed/changed identifiers: {', '.join(removed_ids[:5])}.")
    if added_ids:
        reason_parts.append(f"New identifiers: {', '.join(added_ids[:5])}.")
    base_reason = " ".join(reason_parts)

    llm_text, mode = _try_llm_summary(
        "Summarize why these documentation files need updates based on the code diff. Be concise (2 sentences).",
        f"Changed code files: {changed_files}\nRemoved: {removed_ids}\nAdded: {added_ids}\n"
        f"Impacted docs: {summary_changed}\nCovered docs: {summary_covered}",
        llm_config,
    )
    final_reason = llm_text if llm_text else base_reason

    change_type = "command_change" if flag_pairs else "terminology_change"
    old_cmd = flag_pairs[0][0] if flag_pairs else None
    new_cmd = flag_pairs[0][1] if flag_pairs else None
    old_term = removed_ids[0] if (not flag_pairs and removed_ids and added_ids) else (None if flag_pairs else "legacy-behavior")
    new_term = added_ids[0] if (not flag_pairs and removed_ids and added_ids) else (None if flag_pairs else "updated-behavior")

    change_yaml = _build_draft_change_yaml(
        change_id=f"AUTO-CODE-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
        change_type=change_type,
        product=detected_product or "NimbusX",
        version=detected_version or "1.0",
        description=final_reason[:300],
        target_topics=target_files,
        old_command=old_cmd,
        new_command=new_cmd,
        old_term=old_term,
        new_term=new_term,
    )

    return AutomationRunResult(
        trigger_type="webhook",
        status="draft_ready" if target_files else "noop",
        summary_changed=summary_changed,
        summary_covered=summary_covered,
        summary_reason=final_reason,
        draft_diff="\n".join(diff_chunks),
        change_yaml=change_yaml,
        target_files=target_files,
        approval_required=True,
        mode="llm" if mode == "llm" else "rule-based",
        created_at=_utc_now_iso(),
    )


def run_self_heal_from_feedback(
    repo_path: Path | str,
    db_path: Path | str,
    tickets: list[dict[str, Any]] | None = None,
    llm_config: LLMConfig | dict[str, Any] | None = None,
) -> AutomationRunResult:
    """Ingest open unhelpful feedback + optional support tickets and draft safe doc fixes.

    Never mutates docs directly and blocks all path traversal attempts.
    """
    repo_root = Path(repo_path).resolve()
    store = AutomationStore(db_path)
    feedback_rows = store.list_open_unhelpful_feedback()

    items: list[dict[str, Any]] = []
    for row in feedback_rows:
        items.append(
            {
                "file_path": str(row.get("file_path") or ""),
                "node_key": str(row.get("node_key") or ""),
                "comment": str(row.get("comment") or "").strip(),
                "source": str(row.get("source") or "in-docs"),
                "ticket_id": str(row.get("ticket_id") or f"fb-{row.get('id', '')}"),
                "version": str(row.get("version") or ""),
            }
        )

    for idx, t in enumerate(tickets or []):
        if not isinstance(t, dict):
            continue
        items.append(
            {
                "file_path": str(t.get("file_path") or t.get("target_file") or t.get("topic") or ""),
                "node_key": str(t.get("node_key") or ""),
                "comment": str(
                    t.get("comment") or t.get("summary") or t.get("description") or t.get("body") or ""
                ).strip(),
                "source": str(t.get("source") or "ticket"),
                "ticket_id": str(t.get("ticket_id") or t.get("id") or f"ticket-{idx + 1}"),
                "version": str(t.get("version") or ""),
            }
        )

    topics = _load_graph_topics(db_path)
    topics_by_key = {str(t.get("node_key") or ""): t for t in topics if t.get("node_key")}
    topics_by_id = {str(t.get("id") or ""): t for t in topics if t.get("id")}

    grouped: dict[str, list[dict[str, Any]]] = {}
    blocked_paths: list[str] = []
    unmatched: list[str] = []

    for item in items:
        raw_fp = item["file_path"].strip()
        if not raw_fp and item["node_key"] in topics_by_key:
            raw_fp = str(topics_by_key[item["node_key"]].get("file_path") or "")
        elif raw_fp in topics_by_id and not raw_fp.endswith(tuple(_DOC_EXTENSIONS)):
            raw_fp = str(topics_by_id[raw_fp].get("file_path") or "")

        if not raw_fp:
            unmatched.append(item["ticket_id"])
            continue

        try:
            full = _safe_resolve_under_repo(repo_root, raw_fp)
        except ValueError:
            blocked_paths.append(raw_fp)
            continue

        rel_norm = full.relative_to(repo_root).as_posix()
        if not full.is_file():
            unmatched.append(f"{rel_norm} (missing)")
            continue
        grouped.setdefault(rel_norm, []).append(item)

    if not grouped:
        parts = ["No valid open unhelpful feedback or tickets mapped to existing repo files."]
        if blocked_paths:
            parts.append(f"Blocked unsafe path(s): {', '.join(blocked_paths)}.")
        if unmatched:
            parts.append(f"Unmatched: {', '.join(unmatched[:5])}.")
        return AutomationRunResult(
            trigger_type="feedback",
            status="noop",
            summary_changed=[],
            summary_covered=[f"blocked:{p}" for p in blocked_paths],
            summary_reason=" ".join(parts),
            draft_diff="",
            change_yaml="",
            target_files=[],
            approval_required=True,
            mode="rule-based",
            created_at=_utc_now_iso(),
        )

    target_files: list[str] = []
    summary_changed: list[str] = []
    diff_chunks: list[str] = []
    summary_covered = [f"blocked:{p}" for p in blocked_paths]

    for rel_fp in sorted(grouped):
        fb_list = grouped[rel_fp]
        full = _safe_resolve_under_repo(repo_root, rel_fp)
        original = full.read_text(encoding="utf-8", errors="replace")
        comments = [f"[{f['ticket_id']}] {f['comment'] or 'Reader marked unhelpful'}" for f in fb_list]
        note_body = "Self-heal feedback: " + " | ".join(comments[:4])
        proposed = _append_review_note(rel_fp, original, note_body)

        file_diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                proposed.splitlines(keepends=True),
                fromfile=f"a/{rel_fp}",
                tofile=f"b/{rel_fp}",
            )
        )
        if file_diff:
            diff_chunks.append(file_diff)
        target_files.append(rel_fp)
        summary_changed.append(f"{rel_fp}: {len(fb_list)} feedback/ticket item(s) addressed in draft")

    reason_parts = [
        f"Drafted self-heal fixes for {len(target_files)} topic(s) from {sum(len(v) for v in grouped.values())} unhelpful feedback/ticket item(s)."
    ]
    if blocked_paths:
        reason_parts.append(f"Blocked unsafe path(s): {', '.join(blocked_paths)}.")
    if unmatched:
        reason_parts.append(f"Skipped unmatched: {', '.join(unmatched[:5])}.")
    base_reason = " ".join(reason_parts)

    llm_text, mode = _try_llm_summary(
        "Summarize the proposed documentation self-heal updates from reader feedback. Be concise.",
        f"Items: {summary_changed}\nBlocked: {blocked_paths}",
        llm_config,
    )
    final_reason = llm_text if llm_text else base_reason

    change_yaml = _build_draft_change_yaml(
        change_id=f"AUTO-HEAL-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
        change_type="terminology_change",
        product="NimbusX",
        version="1.0",
        description=final_reason[:300],
        target_topics=target_files,
        old_term="unclear-content",
        new_term="clarified-content",
    )

    return AutomationRunResult(
        trigger_type="feedback",
        status="draft_ready",
        summary_changed=summary_changed,
        summary_covered=summary_covered,
        summary_reason=final_reason,
        draft_diff="\n".join(diff_chunks),
        change_yaml=change_yaml,
        target_files=target_files,
        approval_required=True,
        mode="llm" if mode == "llm" else "rule-based",
        created_at=_utc_now_iso(),
    )


def _extract_pr_entries(pr_payload: dict[str, Any] | None) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    if not isinstance(pr_payload, dict):
        return entries

    raw_list = pr_payload.get("prs") or pr_payload.get("pull_requests")
    if isinstance(raw_list, list):
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            body = str(item.get("body") or item.get("summary") or "").strip()
            number = str(item.get("number") or item.get("iid") or "")
            if title:
                entries.append({"title": title, "body": body, "number": number})
        return entries

    pr_obj = pr_payload.get("pull_request") or pr_payload.get("object_attributes")
    if isinstance(pr_obj, dict):
        title = str(pr_obj.get("title") or "").strip()
        body = str(pr_obj.get("body") or pr_obj.get("description") or "").strip()
        number = str(pr_obj.get("number") or pr_obj.get("iid") or "")
        if title:
            entries.append({"title": title, "body": body, "number": number})
    elif str(pr_payload.get("title") or "").strip():
        entries.append(
            {
                "title": str(pr_payload["title"]).strip(),
                "body": str(pr_payload.get("body") or pr_payload.get("summary") or "").strip(),
                "number": str(pr_payload.get("number") or ""),
            }
        )

    for commit in pr_payload.get("commits") or []:
        if isinstance(commit, dict):
            msg = str(commit.get("message") or commit.get("title") or "").strip()
            if msg:
                entries.append({"title": msg.splitlines()[0], "body": "", "number": ""})

    return entries


def run_changelog_generation(
    repo_path: Path | str,
    db_path: Path | str,
    pr_payload: dict[str, Any] | None = None,
    version: str = "vNext",
    fmt: str = "dita",
    llm_config: LLMConfig | dict[str, Any] | None = None,
) -> AutomationRunResult:
    """Build a versioned DITA `<concept>` or Markdown/MDX release-notes draft."""
    del db_path  # Reserved for consistent pipeline signature and future graph linking.
    repo_root = Path(repo_path).resolve()
    safe_version = (version or "vNext").strip() or "vNext"
    slug = _slugify(safe_version, default="vnext")
    fmt_low = (fmt or "dita").strip().lower()
    if fmt_low not in ("dita", "md", "markdown", "mdx"):
        raise ValueError(f"Unsupported changelog format '{fmt}'. Use 'dita', 'md', or 'mdx'.")

    ext = ".dita" if fmt_low == "dita" else (".mdx" if fmt_low == "mdx" else ".md")
    rel_target = f"changelog/release-notes-{slug}{ext}"
    full_target = _safe_resolve_under_repo(repo_root, rel_target)

    entries = _extract_pr_entries(pr_payload)
    if not entries:
        entries = [{"title": f"Release {safe_version} updates", "body": "General improvements and fixes.", "number": ""}]

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    bullets_raw = [
        (f"#{e['number']}: " if e["number"] else "") + e["title"] + (f" — {e['body'].splitlines()[0]}" if e["body"] else "")
        for e in entries
    ]

    llm_text, mode = _try_llm_summary(
        "Write a concise 1-2 sentence release highlights intro from these PR titles.",
        "\n".join(f"- {b}" for b in bullets_raw),
        llm_config,
    )
    intro = llm_text if llm_text else f"Release notes for version {safe_version} ({today})."

    if fmt_low == "dita":
        concept_id = re.sub(r"[^a-zA-Z0-9_-]", "_", f"release_notes_{slug}")
        li_xml = "\n".join(f"        <li>{xml_escape(b)}</li>" for b in bullets_raw)
        content = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE concept PUBLIC "-//OASIS//DTD DITA Concept//EN" "concept.dtd">\n'
            f'<concept id="{concept_id}">\n'
            f"  <title>Release Notes {xml_escape(safe_version)}</title>\n"
            f"  <shortdesc>{xml_escape(intro)}</shortdesc>\n"
            "  <prolog>\n"
            "    <metadata>\n"
            "      <prodinfo>\n"
            "        <prodname>DocGraph</prodname>\n"
            f'        <vrmlist><vrm version="{xml_escape(safe_version)}"/></vrmlist>\n'
            "      </prodinfo>\n"
            "    </metadata>\n"
            "  </prolog>\n"
            "  <conbody>\n"
            '    <section id="highlights">\n'
            "      <title>Highlights</title>\n"
            "      <ul>\n"
            f"{li_xml}\n"
            "      </ul>\n"
            "    </section>\n"
            "  </conbody>\n"
            "</concept>\n"
        )
    else:
        md_lines = "\n".join(f"- {b}" for b in bullets_raw)
        content = (
            "---\n"
            f'title: "Release Notes {safe_version}"\n'
            f'version: "{safe_version}"\n'
            f'date: "{today}"\n'
            "generated_by: docgraph\n"
            "---\n\n"
            f"# Release Notes {safe_version}\n\n"
            f"{intro}\n\n"
            "## Highlights\n\n"
            f"{md_lines}\n"
        )

    existing = full_target.read_text(encoding="utf-8", errors="replace") if full_target.is_file() else ""
    from_label = f"a/{rel_target}" if full_target.is_file() else "/dev/null"
    draft_diff = "".join(
        difflib.unified_diff(
            existing.splitlines(keepends=True),
            content.splitlines(keepends=True),
            fromfile=from_label,
            tofile=f"b/{rel_target}",
        )
    )

    change_yaml = _build_draft_change_yaml(
        change_id=f"AUTO-CHANGELOG-{slug.upper()}",
        change_type="version_bump",
        product="DocGraph",
        version=safe_version,
        replacement_version=safe_version,
        description=f"Generate {fmt_low.upper()} release notes for {safe_version}.",
        target_topics=[rel_target],
    )

    return AutomationRunResult(
        trigger_type="changelog",
        status="draft_ready",
        summary_changed=[f"{rel_target}: drafted {len(entries)} release-note item(s) for {safe_version}"],
        summary_covered=[],
        summary_reason=intro,
        draft_diff=draft_diff,
        change_yaml=change_yaml,
        target_files=[rel_target],
        approval_required=True,
        mode="llm" if mode == "llm" else "rule-based",
        created_at=_utc_now_iso(),
    )


def execute_automation(
    automation_id: str,
    repo_path: Path | str,
    db_path: Path | str,
    *,
    diff_text: str = "",
    tickets: list[dict[str, Any]] | None = None,
    pr_payload: dict[str, Any] | None = None,
    llm_config: LLMConfig | dict[str, Any] | None = None,
) -> AutomationRunResult:
    """Dispatch an automation by id to its pipeline and record the run in SQLite."""
    store = AutomationStore(db_path)
    automation = store.get_automation(automation_id)
    if automation is None:
        raise KeyError(f"Automation not found: '{automation_id}'")

    pipeline_override = str(automation.config.get("pipeline") or "").strip().lower()
    trigger = automation.trigger_type

    if trigger == "feedback" or pipeline_override == "self_heal":
        result = run_self_heal_from_feedback(
            repo_path,
            db_path,
            tickets=tickets,
            llm_config=llm_config,
        )
    elif trigger == "changelog" or pipeline_override == "changelog":
        version = str(automation.config.get("version") or "vNext")
        fmt = str(automation.config.get("format") or automation.config.get("fmt") or "dita")
        result = run_changelog_generation(
            repo_path,
            db_path,
            pr_payload=pr_payload,
            version=version,
            fmt=fmt,
            llm_config=llm_config,
        )
    else:
        result = run_update_from_code(
            repo_path,
            db_path,
            diff_text=diff_text,
            pr_payload=pr_payload,
            llm_config=llm_config,
        )

    persisted = store.create_run(
        result.model_copy(
            update={
                "automation_id": automation.id,
                "trigger_type": automation.trigger_type,
                "approval_required": True,
            }
        )
    )
    store.update_last_run(automation.id, persisted.created_at)
    return persisted


def _extract_new_file_content_from_diff(draft_diff: str, rel_target: str) -> str | None:
    """Extract added file lines from a single-file unified diff whose fromfile is /dev/null."""
    if "--- /dev/null" not in draft_diff or f"+++ b/{rel_target}" not in draft_diff:
        return None
    lines: list[str] = []
    in_hunk = False
    for raw_line in draft_diff.splitlines(keepends=True):
        if raw_line.startswith("@@ "):
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if raw_line.startswith("diff --git ") or raw_line.startswith("--- "):
            break
        if raw_line.startswith("+"):
            lines.append(raw_line[1:])
    return "".join(lines) if lines else None


def approve_automation_run(
    run_id: str,
    repo_path: Path | str,
    db_path: Path | str,
    *,
    approval: bool = False,
    actor: str = "human",
) -> AutomationRunResult:
    """Approve an automation run. Strictly requires `approval=True` and blocks path traversal."""
    if approval is not True:
        raise ApprovalRequiredError(
            "Approval gate blocked: explicit approval=True is required to approve or apply an automation run."
        )

    store = AutomationStore(db_path)
    run = store.get_run(run_id)
    if run is None:
        raise KeyError(f"Automation run not found: '{run_id}'")

    repo_root = Path(repo_path).resolve()
    resolved_targets: list[tuple[str, Path]] = []
    for rel_fp in run.target_files:
        safe_path = _safe_resolve_under_repo(repo_root, rel_fp)
        resolved_targets.append((rel_fp, safe_path))

    # Safely write new changelog/draft files inside repo_path when explicitly approved.
    if run.trigger_type == "changelog" and len(resolved_targets) == 1 and run.draft_diff:
        rel_fp, safe_path = resolved_targets[0]
        new_content = _extract_new_file_content_from_diff(run.draft_diff, rel_fp)
        if new_content is not None:
            safe_path.parent.mkdir(parents=True, exist_ok=True)
            safe_path.write_text(new_content, encoding="utf-8")

    return store.resolve_run(
        run_id,
        status="approved",
        approved_by=actor or "human",
    )


def reject_automation_run(
    run_id: str,
    db_path: Path | str,
    *,
    actor: str = "human",
    reason: str = "",
) -> AutomationRunResult:
    """Reject an automation run without modifying any repository files."""
    store = AutomationStore(db_path)
    run = store.get_run(run_id)
    if run is None:
        raise KeyError(f"Automation run not found: '{run_id}'")

    updated_reason = run.summary_reason
    if reason.strip():
        updated_reason = (
            f"{updated_reason} [Rejected by {actor or 'human'}: {reason.strip()}]"
            if updated_reason
            else f"Rejected by {actor or 'human'}: {reason.strip()}"
        )

    return store.resolve_run(
        run_id,
        status="rejected",
        approved_by=actor or "human",
        summary_reason=updated_reason,
    )
