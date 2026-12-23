"""In-Editor AI helper supporting draft, rewrite, from_code, and review actions."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Literal

from docgraph.agent.client import LLMClient, LLMUnreachableError
from docgraph.agent.config import LLMConfig, LLMProvider, parse_llm_config_dict
from docgraph.graph import GraphStore, normalize_path

EditorAction = Literal["draft", "rewrite", "from_code", "review"]
_VALID_ACTIONS = frozenset({"draft", "rewrite", "from_code", "review"})

_ACTION_PROMPTS: dict[str, str] = {
    "draft": "Draft clear, concise technical documentation matching the file format (DITA XML or Markdown).",
    "rewrite": "Rewrite the documentation for clarity, active voice, and accuracy while preserving structure and XML tags.",
    "from_code": "Update or draft documentation describing the changes shown in the code diff.",
    "review": "Review the documentation for clarity, completeness, terminology, and potential issues. Provide actionable suggestions.",
}


def _coerce_config(llm_config: LLMConfig | dict[str, Any] | None) -> LLMConfig:
    if isinstance(llm_config, LLMConfig):
        return llm_config
    if isinstance(llm_config, dict):
        return parse_llm_config_dict(llm_config)
    return LLMConfig(provider=LLMProvider.RULE_BASED, base_url="", model="rule-based")


def _gather_citations(
    db_path: Path | str | None,
    file_path: str,
    content: str,
    code_diff: str,
) -> list[dict[str, Any]]:
    if not db_path:
        return []
    db = Path(db_path)
    if not db.exists():
        return []

    citations: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    norm_fp = normalize_path(file_path) if file_path else ""
    haystack = f"{file_path} {content[:500]} {code_diff[:500]}".lower()

    try:
        store = GraphStore(db)
        try:
            for topic in store.get_topics():
                tfp = normalize_path(str(topic.get("file_path") or ""))
                title = str(topic.get("title") or "").strip()
                tid = str(topic.get("id") or "").strip()
                if not tfp or tfp in seen_paths:
                    continue
                is_match = (
                    (norm_fp and tfp == norm_fp)
                    or (tid and len(tid) >= 3 and tid.lower() in haystack)
                    or (title and len(title) >= 4 and title.lower() in haystack)
                )
                if is_match:
                    seen_paths.add(tfp)
                    citations.append(
                        {
                            "file_path": tfp,
                            "title": title,
                            "node_key": str(topic.get("node_key") or ""),
                        }
                    )
                    if len(citations) >= 5:
                        break
        finally:
            store.close()
    except Exception:
        return []
    return citations


def _rule_based_editor_ai(
    action: str,
    content: str,
    *,
    file_path: str,
    code_diff: str,
    instructions: str,
) -> tuple[str, str]:
    text = content or ""
    ext = Path(file_path).suffix.lower() if file_path else ""
    is_xml = ext in (".dita", ".ditamap", ".bookmap", ".xml") or text.lstrip().startswith("<?xml")

    if action == "draft":
        topic_name = Path(file_path).stem.replace("_", " ").replace("-", " ").title() if file_path else "New Topic"
        body_hint = instructions.strip() or text.strip() or f"Overview of {topic_name}."
        if is_xml:
            slug = re.sub(r"[^a-zA-Z0-9_-]", "_", Path(file_path).stem or "draft_topic")
            result = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE concept PUBLIC "-//OASIS//DTD DITA Concept//EN" "concept.dtd">\n'
                f'<concept id="{slug}">\n'
                f"  <title>{topic_name}</title>\n"
                f"  <shortdesc>{body_hint}</shortdesc>\n"
                "  <conbody>\n"
                f"    <p>{body_hint}</p>\n"
                "  </conbody>\n"
                "</concept>\n"
            )
        else:
            result = f"# {topic_name}\n\n{body_hint}\n\n## Details\n\n- Add usage examples.\n"
        return result, f"Generated offline {('DITA' if is_xml else 'Markdown')} draft for '{topic_name}'."

    if action == "rewrite":
        cleaned_lines = [re.sub(r"[ \t]+", " ", ln).rstrip() for ln in text.splitlines()]
        result = "\n".join(cleaned_lines)
        if text.endswith("\n") and not result.endswith("\n"):
            result += "\n"
        note = f"Applied rule-based formatting cleanup" + (f" (instructions: {instructions.strip()})" if instructions.strip() else ".")
        return result, note

    if action == "from_code":
        added = [
            ln[1:].strip()
            for ln in (code_diff or "").splitlines()
            if ln.startswith("+") and not ln.startswith("+++") and ln[1:].strip()
        ]
        summary_lines = added[:6] if added else ["Code changes detected; review topic details."]
        if is_xml:
            items = "\n".join(f"<!-- + {ln.replace('--', '- -')} -->" for ln in summary_lines)
            addition = f"\n<!-- DocGraph from_code draft -->\n{items}\n"
        else:
            items = "\n".join(f"- `{ln}`" for ln in summary_lines)
            addition = f"\n\n## Code Update Summary\n\n{items}\n"
        result = (text.rstrip() + addition) if text.strip() else addition.lstrip()
        return result, f"Drafted offline update from {len(added)} added diff line(s)."

    # action == "review"
    findings: list[str] = []
    if re.search(r"\b(TODO|TBD|FIXME)\b", text):
        findings.append("Contains unresolved TODO/TBD/FIXME marker.")
    if "conref=" in text.lower():
        findings.append("Contains conref reference; verify shared fragment before editing.")
    if re.search(r"\bvery\s+\w+", text, re.IGNORECASE):
        findings.append("Consider replacing vague intensifier ('very ...') with precise wording.")
    if not text.strip():
        findings.append("Document content is empty.")
    if len(text.splitlines()) > 1 and max(len(ln) for ln in text.splitlines()) > 220:
        findings.append("Long line (>220 chars) detected; consider splitting for readability.")
    if not findings:
        findings.append("No structural or clarity issues detected in rule-based review.")

    result = "Review Findings:\n" + "\n".join(f"- {f}" for f in findings)
    return result, f"Completed rule-based review with {len(findings)} finding(s)."


def run_editor_ai(
    action: str,
    content: str,
    *,
    file_path: str = "",
    code_diff: str = "",
    instructions: str = "",
    llm_config: LLMConfig | dict[str, Any] | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Run an in-editor AI action with seamless offline rule-based fallback.

    Supported actions: ``"draft"``, ``"rewrite"``, ``"from_code"``, ``"review"``.
    """
    norm_action = str(action or "").strip().lower()
    if norm_action not in _VALID_ACTIONS:
        raise ValueError(
            f"Unsupported editor AI action '{action}'. Expected one of: {sorted(_VALID_ACTIONS)}"
        )

    cfg = _coerce_config(llm_config)
    citations = _gather_citations(db_path, file_path, content, code_diff)

    if cfg.provider != LLMProvider.RULE_BASED:
        sys_prompt = _ACTION_PROMPTS[norm_action]
        user_parts = [f"Action: {norm_action}"]
        if file_path:
            user_parts.append(f"File: {file_path}")
        if instructions:
            user_parts.append(f"Instructions: {instructions}")
        if code_diff:
            user_parts.append(f"Code diff:\n{code_diff}")
        if content:
            user_parts.append(f"Current content:\n{content}")
        try:
            reply = LLMClient(cfg).chat(
                [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": "\n\n".join(user_parts)},
                ]
            )
            if reply.strip():
                return {
                    "ok": True,
                    "result_content": reply,
                    "summary": f"Completed '{norm_action}' using {cfg.provider.value} ({cfg.model}).",
                    "mode": "llm",
                    "citations": citations,
                }
        except (LLMUnreachableError, Exception):
            pass

    result_content, summary = _rule_based_editor_ai(
        norm_action,
        content,
        file_path=file_path,
        code_diff=code_diff,
        instructions=instructions,
    )
    return {
        "ok": True,
        "result_content": result_content,
        "summary": summary,
        "mode": "rule-based",
        "citations": citations,
    }
