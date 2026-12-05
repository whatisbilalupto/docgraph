"""DocGraph AI Agent service: LLM proposes, Graph validates, Human approves."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
from typing import Any

import yaml

from docgraph.agent.client import LLMClient, LLMUnreachableError
from docgraph.agent.config import LLMConfig, LLMProvider, load_llm_config
from docgraph.agent.models import AgentProposal, EdgeCaseClassification
from docgraph.graph import GraphStore, normalize_path
from docgraph.intent import (
    ChangeIntent,
    ChangeType,
    IntentValidationError,
    parse_change_dict,
    parse_jira_ticket,
)
from docgraph.mcp.tools import find_impacted_topics, get_topic_graph

_MAX_PR_FILES = 50
_MIN_CONFIDENCE_FOR_AUTO = 0.7

_VALID_CLASSIFICATIONS = frozenset(
    {"auto-fixable", "needs-review", "keep-as-is", "needs-screenshot"}
)

_SYSTEM_PROPOSE_PROMPT = """You are DocGraph's DITA change-intent assistant.
Convert the user's request or Jira ticket into a JSON object for a DITA documentation change.
Return ONLY a JSON object with these fields (omit or set null if unknown):
{
  "change_id": "CHG-...",
  "type": "deprecate | command_change | terminology_change | version_bump | product_rename",
  "product": "ProductName",
  "version": "2.0",
  "replacement_version": "3.0",
  "replacement_topic": "path/to/topic.dita",
  "eol_date": "2026-12-31",
  "action_mode": "mode_b",
  "old_command": null,
  "new_command": null,
  "old_term": null,
  "new_term": null,
  "new_product": null,
  "target_topics": [],
  "description": "Concise summary",
  "confidence": 0.9,
  "questions": []
}
If the request is vague or missing critical details (product, version, change type, or replacement/target),
put specific clarifying questions in "questions" and set "confidence" below 0.7.
Never invent file paths that were not mentioned."""

_SYSTEM_CLASSIFY_PROMPT = """You are DocGraph's DITA edge-case classifier.
Classify the impact on a DITA element into one of:
- "auto-fixable": safe deterministic XML update
- "needs-review": ambiguous, conditional, or conref-related; requires human review
- "keep-as-is": historical, changelog, or intentionally static reference
- "needs-screenshot": UI/visual reference that needs a new screenshot
Return ONLY a JSON object: {"classification": "...", "reason": "...", "confidence": 0.85}"""

_TYPE_PATTERNS: tuple[tuple[ChangeType, re.Pattern[str]], ...] = (
    (
        ChangeType.DEPRECATE,
        re.compile(r"\b(deprecate|deprecated|deprecating|deprecation|eol|end[-_\s]?of[-_\s]?life|retire)\b", re.IGNORECASE),
    ),
    (
        ChangeType.COMMAND_CHANGE,
        re.compile(r"\b(command|cli|subcommand|flag)\b", re.IGNORECASE),
    ),
    (
        ChangeType.TERMINOLOGY_CHANGE,
        re.compile(r"\b(terminology|term|glossary|wording)\b", re.IGNORECASE),
    ),
    (
        ChangeType.VERSION_BUMP,
        re.compile(r"\b(version[-_\s]?bump|bump[-_\s]?version|upgrade)\b", re.IGNORECASE),
    ),
    (
        ChangeType.PRODUCT_RENAME,
        re.compile(r"\b(product[-_\s]?rename|rename[-_\s]?product|rebrand)\b", re.IGNORECASE),
    ),
)

_STOP_WORDS = frozenset(
    {
        "deprecate",
        "deprecated",
        "update",
        "docs",
        "documentation",
        "change",
        "move",
        "from",
        "to",
        "for",
        "in",
        "the",
        "and",
        "with",
        "eol",
        "version",
        "command",
        "replace",
        "rename",
        "bump",
        "please",
        "fix",
        "all",
    }
)


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    cleaned = _strip_json_fences(raw)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _rule_based_parse_text(text: str) -> tuple[dict[str, Any], list[str], float]:
    """Deterministically extract a ChangeIntent candidate dict from plain English."""
    raw = text.strip()
    questions: list[str] = []

    detected_type: ChangeType | None = None
    for ctype, pattern in _TYPE_PATTERNS:
        if pattern.search(raw):
            detected_type = ctype
            break

    # Extract DITA topic paths if mentioned
    topic_matches = re.findall(r"([A-Za-z0-9_./-]+\.(?:dita|ditamap))", raw)
    replacement_topic = topic_matches[0] if topic_matches else None

    # Extract ISO dates before version matching so YYYY-MM-DD isn't mistaken for versions
    iso_date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", raw)
    eol_date = iso_date_match.group(1) if iso_date_match else None
    if not eol_date:
        month_match = re.search(
            r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:,?\s+\d{4})?)\b",
            raw,
            flags=re.IGNORECASE,
        )
        if month_match:
            eol_date = month_match.group(1)

    # Strip dates before searching for version numbers
    text_no_dates = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", raw)
    versions = re.findall(r"\bv?(\d+(?:\.\d+)*)\b", text_no_dates, flags=re.IGNORECASE)
    # Filter out standalone day/year numbers if they came from "Dec 31"
    if eol_date:
        eol_nums = set(re.findall(r"\d+", eol_date))
        versions = [v for v in versions if v not in eol_nums or "." in v]

    version = versions[0] if len(versions) >= 1 else ""
    replacement_version = versions[1] if len(versions) >= 2 else None

    # Extract product: look for capitalized token not in stop words
    product = ""
    for token in re.findall(r"\b([A-Z][A-Za-z0-9_-]{1,30})\b", raw):
        if token.lower() not in _STOP_WORDS and token not in {"EOL", "PR", "DITA", "XML", "CLI"}:
            product = token
            break

    # Extract old/new quoted or backticked commands/terms
    quoted = re.findall(r"[`\"']([^`\"']{2,60})[`\"']", raw)
    old_command = None
    new_command = None
    old_term = None
    new_term = None
    if detected_type == ChangeType.COMMAND_CHANGE and len(quoted) >= 2:
        old_command, new_command = quoted[0], quoted[1]
    elif detected_type == ChangeType.TERMINOLOGY_CHANGE and len(quoted) >= 2:
        old_term, new_term = quoted[0], quoted[1]

    if detected_type is None:
        questions.append(
            "What type of change is this (deprecate, command_change, terminology_change, version_bump, or product_rename)?"
        )
    if not product:
        questions.append("Which product does this change apply to?")
    if not version:
        questions.append("Which product version is affected?")
    if detected_type == ChangeType.DEPRECATE and not replacement_version and not replacement_topic:
        questions.append("What is the replacement_version or replacement_topic for the deprecation?")
    if detected_type == ChangeType.COMMAND_CHANGE and (not old_command or not new_command):
        questions.append("Please specify both the old_command and new_command.")
    if detected_type == ChangeType.TERMINOLOGY_CHANGE and (not old_term or not new_term):
        questions.append("Please specify both the old_term and new_term.")

    slug_type = (detected_type.value if detected_type else "change").upper()
    slug_ver = f"-V{version.replace('.', '_')}" if version else ""
    candidate: dict[str, Any] = {
        "change_id": f"CHG-{slug_type}{slug_ver}",
        "type": detected_type.value if detected_type else None,
        "product": product or None,
        "version": version or None,
        "replacement_version": replacement_version,
        "replacement_topic": replacement_topic,
        "eol_date": eol_date,
        "action_mode": "mode_b",
        "old_command": old_command,
        "new_command": new_command,
        "old_term": old_term,
        "new_term": new_term,
        "description": raw,
    }
    confidence = 0.85 if not questions else 0.45
    return candidate, questions, confidence


def _intent_to_clean_yaml(intent: ChangeIntent) -> str:
    raw_dump = intent.model_dump(mode="json")
    clean: dict[str, Any] = {}
    for key, val in raw_dump.items():
        if val is None:
            continue
        if isinstance(val, list) and not val and key == "target_topics":
            continue
        clean[key] = val
    return yaml.safe_dump(clean, sort_keys=False)


class DocGraphAgent:
    """AI orchestration layer that proposes changes and classifies edge cases safely."""

    def __init__(
        self,
        repo_path: Path | str = ".",
        db_path: Path | str | None = None,
        llm_config: LLMConfig | None = None,
        config: LLMConfig | None = None,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        if db_path is not None:
            cand = Path(db_path)
            if not cand.is_absolute() and not cand.exists() and (self.repo_path / cand).exists():
                cand = self.repo_path / cand
            self.db_path = cand.resolve() if cand.exists() else cand
        else:
            self.db_path = self.repo_path / ".docgraph" / "docgraph.db"
        self.llm_config = llm_config or config or load_llm_config()
        self.client = LLMClient(self.llm_config)

    def _replacement_exists_in_graph(self, replacement_topic: str) -> bool:
        """Verify replacement_topic exists in GraphStore or on disk under repo_path."""
        norm_target = normalize_path(replacement_topic)
        if self.db_path.exists():
            store = GraphStore(self.db_path)
            try:
                if store.get_topic(replacement_topic) is not None:
                    return True
                if store.get_topics(file_path=norm_target):
                    return True
                for topic in store.get_topics():
                    t_path = normalize_path(str(topic.get("file_path") or ""))
                    t_id = str(topic.get("topic_id") or "").strip()
                    if t_path == norm_target or t_id == replacement_topic.strip():
                        return True
            finally:
                store.close()
        candidate_file = self.repo_path / replacement_topic
        return candidate_file.is_file()

    def propose_change(self, user_input: str | dict[str, Any]) -> AgentProposal:
        """Parse natural language or Jira JSON into a validated ChangeIntent proposal.

        Never edits any repository files.
        """
        if isinstance(user_input, str) and not user_input.strip():
            return AgentProposal(
                status="needs_clarification",
                questions=[
                    "Please describe the documentation change, including product, version, "
                    "change type, and replacement/target details."
                ],
                confidence=0.0,
                mode="rule-based" if self.llm_config.provider == LLMProvider.RULE_BASED else "llm",
            )

        warnings: list[str] = []
        questions: list[str] = []
        confidence = 1.0
        mode: str = "llm"
        fallback_used = False
        candidate: dict[str, Any] = {}

        if self.llm_config.provider == LLMProvider.RULE_BASED:
            mode = "rule-based"
            if isinstance(user_input, dict):
                candidate = dict(user_input)
                confidence = 0.9
            else:
                candidate, questions, confidence = _rule_based_parse_text(user_input)
        else:
            prompt_text = (
                json.dumps(user_input, indent=2)
                if isinstance(user_input, dict)
                else str(user_input)
            )
            try:
                raw_reply = self.client.chat(
                    [
                        {"role": "system", "content": _SYSTEM_PROPOSE_PROMPT},
                        {"role": "user", "content": prompt_text},
                    ]
                )
                parsed = _extract_json_object(raw_reply)
                if parsed is None:
                    raise ValueError("LLM response did not contain a valid JSON object.")
                confidence = float(parsed.get("confidence", 0.85))
                raw_q = parsed.get("questions") or []
                if isinstance(raw_q, list):
                    questions.extend(str(q).strip() for q in raw_q if str(q).strip())
                if isinstance(parsed.get("change"), dict):
                    candidate = dict(parsed["change"])
                else:
                    candidate = parsed
                if parsed.get("status") == "needs_clarification" and not questions:
                    questions.append(
                        "Please clarify the product, version, change type, and replacement/target details."
                    )
            except LLMUnreachableError as exc:
                mode = "rule-based"
                fallback_used = True
                warnings.append(str(exc))
                if isinstance(user_input, dict):
                    candidate = dict(user_input)
                    confidence = 0.85
                else:
                    candidate, questions, confidence = _rule_based_parse_text(user_input)
            except Exception as exc:
                mode = "rule-based"
                fallback_used = True
                warnings.append(f"LLM output could not be parsed ({exc}); used rule-based fallback.")
                if isinstance(user_input, dict):
                    candidate = dict(user_input)
                    confidence = 0.8
                else:
                    candidate, questions, confidence = _rule_based_parse_text(user_input)

        # If LLM or rule-based extraction already flagged clarifying questions
        if questions:
            return AgentProposal(
                status="needs_clarification",
                blocked=False,
                change_yaml_draft="",
                intent=candidate,
                questions=questions,
                warnings=warnings,
                confidence=confidence,
                mode="rule-based" if mode == "rule-based" else "llm",
                fallback_used=fallback_used,
            )

        # Validate candidate through deterministic ChangeIntent / Jira validator
        try:
            if isinstance(user_input, dict) and (
                "fields" in candidate or ("key" in candidate and "change_id" not in candidate)
            ):
                intent = parse_jira_ticket(candidate)
            else:
                clean_candidate = {
                    k: v for k, v in candidate.items() if k not in {"confidence", "questions"}
                }
                if not clean_candidate.get("change_id"):
                    ctype = str(clean_candidate.get("type") or "change").upper()
                    clean_candidate["change_id"] = f"CHG-{ctype}-001"
                intent = parse_change_dict(clean_candidate)
        except IntentValidationError as exc:
            qs = list(exc.questions) if exc.questions else [exc.message]
            return AgentProposal(
                status="needs_clarification",
                blocked=False,
                change_yaml_draft="",
                intent=candidate,
                questions=qs,
                warnings=warnings,
                confidence=min(confidence, 0.5),
                mode="rule-based" if mode == "rule-based" else "llm",
                fallback_used=fallback_used,
            )

        intent_dict = intent.model_dump(mode="json")

        # Guardrail 1: Hallucinated replacement_topic check
        if intent.replacement_topic:
            if not self._replacement_exists_in_graph(intent.replacement_topic):
                return AgentProposal(
                    status="blocked_hallucination",
                    blocked=True,
                    change_yaml_draft="",
                    intent=intent_dict,
                    warnings=warnings,
                    error=f"Blocked: replacement topic '{intent.replacement_topic}' not found in graph.",
                    confidence=confidence,
                    mode="rule-based" if mode == "rule-based" else "llm",
                    fallback_used=fallback_used,
                )

        # Impact preview via MCP tools when DB exists
        impact_preview: dict[str, Any] | None = None
        requires_pr_split = False
        pr_batches_needed = 0
        if self.db_path.exists():
            try:
                impact_preview = find_impacted_topics(
                    change=intent_dict,
                    repo_path=self.repo_path,
                    db_path=self.db_path,
                )
                if intent.target_topics:
                    try:
                        impact_preview["topic_graph"] = get_topic_graph(
                            topic_id=intent.target_topics[0],
                            repo_path=self.repo_path,
                            db_path=self.db_path,
                            hops=1,
                        )
                    except Exception:
                        pass
                total_impacted = int(impact_preview.get("total_impacted", 0))
                # Guardrail 2: >50 files requires PR split
                if total_impacted > _MAX_PR_FILES:
                    requires_pr_split = True
                    pr_batches_needed = math.ceil(total_impacted / _MAX_PR_FILES)
                    warnings.append(
                        f"Impact affects {total_impacted} topics (> {_MAX_PR_FILES} max PR size). "
                        f"Requires splitting into {pr_batches_needed} PR batches and human confirmation."
                    )
            except Exception as exc:
                warnings.append(f"Impact preview unavailable: {exc}")

        # Guardrail 3: Confidence < 0.7 -> needs-review
        needs_review = False
        labels: list[str] = []
        if confidence < _MIN_CONFIDENCE_FOR_AUTO:
            needs_review = True
            labels.append("needs-review")
            warnings.append(
                f"Low confidence ({confidence:.2f} < {_MIN_CONFIDENCE_FOR_AUTO:.2f}): "
                "marked as needs-review. Please review carefully before approving."
            )
            if impact_preview is not None:
                impact_preview["needs_review"] = True

        yaml_draft = _intent_to_clean_yaml(intent)
        return AgentProposal(
            status="proposed",
            blocked=False,
            change_yaml_draft=yaml_draft,
            intent=intent_dict,
            impact_preview=impact_preview,
            questions=[],
            warnings=warnings,
            error="",
            confidence=confidence,
            mode="rule-based" if mode == "rule-based" else "llm",
            fallback_used=fallback_used,
            needs_review=needs_review,
            labels=labels,
            requires_pr_split=requires_pr_split,
            pr_batches_needed=pr_batches_needed,
        )

    def classify_edge_case(
        self,
        topic_type: str = "",
        element_tag: str = "",
        surrounding_text: str = "",
        intent_summary: str = "",
        *,
        topic_path: str = "",
        context_text: str = "",
    ) -> EdgeCaseClassification:
        """Classify an ambiguous DITA edge case, enforcing conref and confidence guardrails."""
        effective_topic = topic_type or topic_path
        effective_text = surrounding_text or context_text
        tag_lower = element_tag.strip().lower()
        text_lower = effective_text.lower()
        is_conref = tag_lower == "conref" or "conref=" in text_lower

        def _apply_guardrails(
            classification: str,
            reason: str,
            confidence: float,
            mode: str,
            category: str = "",
            fallback_used: bool = False,
            warnings: list[str] | None = None,
        ) -> EdgeCaseClassification:
            warn_list = list(warnings) if warnings else []
            if is_conref:
                return EdgeCaseClassification(
                    classification="needs-review",
                    reason="conref element detected: never auto-fix conref; flagged for human review.",
                    confidence=confidence,
                    mode=mode,
                    auto_fix_allowed=False,
                    category=category or "conref_context",
                    fallback_used=fallback_used,
                    warnings=warn_list,
                    fallback_warning=warn_list[0] if warn_list else "",
                )
            if confidence < _MIN_CONFIDENCE_FOR_AUTO and classification == "auto-fixable":
                classification = "needs-review"
                reason = f"{reason} (downgraded to needs-review due to confidence < 0.70)"
            return EdgeCaseClassification(
                classification=classification,
                reason=reason,
                confidence=confidence,
                mode=mode,
                auto_fix_allowed=(classification == "auto-fixable"),
                category=category,
                fallback_used=fallback_used,
                warnings=warn_list,
                fallback_warning=warn_list[0] if warn_list else "",
            )

        def _rule_based_classify(warning: str = "", fallback_used: bool = False) -> EdgeCaseClassification:
            warn_list = [warning] if warning else []
            if is_conref:
                return _apply_guardrails(
                    "needs-review",
                    "conref element detected: never auto-fix conref; flagged for human review.",
                    1.0,
                    "rule-based",
                    category="conref_context",
                    fallback_used=fallback_used,
                    warnings=warn_list,
                )
            if "screenshot" in text_lower or tag_lower in {"image", "fig"}:
                return _apply_guardrails(
                    "needs-screenshot",
                    "Visual/image element affected; requires updated screenshot.",
                    0.85,
                    "rule-based",
                    category="visual_reference",
                    fallback_used=fallback_used,
                    warnings=warn_list,
                )
            if effective_topic.strip().lower() in {"changelog", "release-notes", "releasenotes"}:
                return _apply_guardrails(
                    "keep-as-is",
                    "Historical changelog/release-notes topic should remain unchanged.",
                    0.95,
                    "rule-based",
                    category="historical_changelog",
                    fallback_used=fallback_used,
                    warnings=warn_list,
                )
            if "troubleshoot" in effective_topic.lower() or "error" in text_lower or "troubleshoot" in text_lower:
                return _apply_guardrails(
                    "needs-review",
                    "Troubleshooting/error topic requires human review.",
                    0.75,
                    "rule-based",
                    category="troubleshooting_error",
                    fallback_used=fallback_used,
                    warnings=warn_list,
                )
            return _apply_guardrails(
                "needs-review",
                "Ambiguous DITA edge case requires human review.",
                0.65,
                "rule-based",
                category="ambiguous_context",
                fallback_used=fallback_used,
                warnings=warn_list,
            )

        if self.llm_config.provider == LLMProvider.RULE_BASED:
            return _rule_based_classify()

        user_prompt = (
            f"topic_type: {effective_topic}\n"
            f"element_tag: {element_tag}\n"
            f"intent_summary: {intent_summary}\n"
            f"surrounding_text:\n{effective_text}"
        )
        try:
            raw_reply = self.client.chat(
                [
                    {"role": "system", "content": _SYSTEM_CLASSIFY_PROMPT},
                    {"role": "user", "content": user_prompt},
                ]
            )
            parsed = _extract_json_object(raw_reply)
            if parsed is None:
                return _rule_based_classify(
                    "LLM response was not valid JSON; used rule-based fallback.",
                    fallback_used=True,
                )
            classification = str(parsed.get("classification") or "needs-review").strip().lower()
            if classification not in _VALID_CLASSIFICATIONS:
                classification = "needs-review"
            reason = str(parsed.get("reason") or "Classified by LLM.").strip()
            confidence = float(parsed.get("confidence", 0.75))
            category = str(parsed.get("category") or "").strip()
            return _apply_guardrails(
                classification,
                reason,
                confidence,
                "llm",
                category=category,
                fallback_used=False,
            )
        except LLMUnreachableError as exc:
            return _rule_based_classify(str(exc), fallback_used=True)
        except Exception as exc:
            return _rule_based_classify(
                f"LLM classification failed ({exc}); used rule-based fallback.",
                fallback_used=True,
            )
