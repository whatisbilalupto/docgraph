"""Parsers and validators for DocGraph change intent YAML files and Jira tickets."""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
import re
from typing import Any

import yaml

from docgraph.intent.models import (
    DEFAULT_EXCLUDE_PATTERNS,
    ChangeIntent,
    ChangeType,
    IntentValidationError,
    matches_changelog_indicators,
)

_VAGUE_VALUES: frozenset[str] = frozenset(
    {
        "",
        "?",
        "??",
        "???",
        "all",
        "all products",
        "all versions",
        "any",
        "n/a",
        "na",
        "none",
        "not sure",
        "null",
        "pending",
        "tba",
        "tbd",
        "to be determined",
        "todo",
        "unknown",
        "unspecified",
        "various",
    }
)

_TYPE_KEYWORDS: dict[ChangeType, re.Pattern[str]] = {
    ChangeType.DEPRECATE: re.compile(
        r"\b(deprecate|deprecated|deprecating|deprecation|end[-_\s]?of[-_\s]?life|eol)\b",
        re.IGNORECASE,
    ),
    ChangeType.COMMAND_CHANGE: re.compile(
        r"\b(command[-_\s]?change|rename[-_\s]?command|replace[-_\s]?command|cli[-_\s]?change)\b",
        re.IGNORECASE,
    ),
    ChangeType.TERMINOLOGY_CHANGE: re.compile(
        r"\b(terminology[-_\s]?change|rename[-_\s]?term|terminology)\b",
        re.IGNORECASE,
    ),
    ChangeType.VERSION_BUMP: re.compile(
        r"\b(version[-_\s]?bump|bump[-_\s]?version|upgrade[-_\s]?version)\b",
        re.IGNORECASE,
    ),
    ChangeType.PRODUCT_RENAME: re.compile(
        r"\b(product[-_\s]?rename|rename[-_\s]?product|rebrand)\b",
        re.IGNORECASE,
    ),
}

_KV_LINE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _-]{1,40})\s*:\s*(.+?)\s*$")


def is_changelog_topic(
    file_path: str,
    title: str = "",
    topic_id: str = "",
) -> bool:
    """Return True if a topic represents changelog, release notes, or what's new content."""
    return matches_changelog_indicators(
        file_path=file_path,
        title=title,
        topic_id=topic_id,
    )


def filter_eligible_topics(
    topics: list[Any],
    intent: ChangeIntent | None = None,
) -> list[Any] | tuple[list[Any], list[Any]]:
    """Filter topics by changelog/exclusion rules.

    When `intent` is provided, returns `(eligible, excluded)`.
    When `intent` is omitted, filters out changelog/release-notes topics and
    returns only the `eligible` list.
    """
    eligible: list[Any] = []
    excluded: list[Any] = []

    for topic in topics:
        if isinstance(topic, dict):
            file_path = str(topic.get("file_path") or "")
            title = str(topic.get("title") or "")
            topic_id = str(topic.get("id") or topic.get("topic_id") or "")
            status = str(topic.get("status") or "")
        else:
            file_path = str(topic)
            title = ""
            topic_id = ""
            status = ""

        if intent is not None:
            is_excluded = intent.is_topic_excluded(
                file_path=file_path,
                title=title,
                topic_id=topic_id,
                status=status,
            )
        else:
            is_excluded = is_changelog_topic(
                file_path=file_path,
                title=title,
                topic_id=topic_id,
            )

        if is_excluded:
            excluded.append(topic)
        else:
            eligible.append(topic)

    if intent is None:
        return eligible
    return eligible, excluded


def _to_opt_str(value: Any) -> str | None:
    """Convert scalar values (including YAML dates/numbers) into trimmed optional strings."""
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list, tuple, set)):
        return None
    text = str(value).strip()
    return text if text else None


def _is_missing_or_vague(value: str | None) -> bool:
    """Return True if a value is None, empty, or a vague placeholder."""
    if value is None:
        return True
    return value.strip().lower() in _VAGUE_VALUES


def _looks_like_file_path(text: str) -> bool:
    """Heuristically distinguish a file path string from inline YAML/JSON content."""
    if "\n" in text or "\r" in text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.startswith("{") or stripped.startswith("["):
        return False
    if re.match(r"^[A-Za-z]:[/\\]", stripped):
        return True
    if stripped.startswith(("./", "../", ".\\", "..\\", "/", "\\")):
        return True
    if stripped.lower().endswith((".yaml", ".yml", ".json")):
        return True
    if ":" not in stripped:
        return True
    return False


def _read_text_source(source: Path | str, kind_label: str) -> str:
    """Read raw text from a file path or return inline content string."""
    if isinstance(source, Path):
        if not source.exists() or not source.is_file():
            raise IntentValidationError(
                f"{kind_label} file not found: '{source}'",
                code="file_not_found",
                questions=[f"Please provide a valid path to an existing {kind_label} file."],
            )
        return source.read_text(encoding="utf-8")

    if not isinstance(source, str):
        raise IntentValidationError(
            f"Unsupported {kind_label} source type: {type(source).__name__}",
            code="invalid_format",
            questions=[f"Please provide a file path or string for the {kind_label}."],
        )

    if not source.strip():
        raise IntentValidationError(
            f"{kind_label} content is empty.",
            code="invalid_format",
            questions=[f"Please provide a non-empty {kind_label}."],
        )

    if "\n" not in source and "\r" not in source:
        candidate = Path(source)
        if candidate.exists():
            if not candidate.is_file():
                raise IntentValidationError(
                    f"{kind_label} path is not a file: '{source}'",
                    code="file_not_found",
                    questions=[f"Please provide a valid file path to a {kind_label} file."],
                )
            return candidate.read_text(encoding="utf-8")
        if _looks_like_file_path(source):
            raise IntentValidationError(
                f"{kind_label} file not found: '{source}'",
                code="file_not_found",
                questions=[f"Please provide a valid path to an existing {kind_label} file."],
            )

    return source


def parse_change_dict(data: dict[str, Any]) -> ChangeIntent:
    """Validate and construct a ChangeIntent from a dictionary payload."""
    if not isinstance(data, dict):
        raise IntentValidationError(
            "Change intent data must be a dictionary.",
            code="invalid_format",
            questions=["Please provide a structured change intent mapping/object."],
        )

    change_id = _to_opt_str(data.get("change_id"))
    raw_type = _to_opt_str(data.get("type"))
    if raw_type is None:
        raw_type = _to_opt_str(data.get("change_type"))
    product = _to_opt_str(data.get("product"))
    version = _to_opt_str(data.get("version"))

    missing_fields: list[str] = []
    questions: list[str] = []
    parsed_type: ChangeType | None = None

    if _is_missing_or_vague(change_id):
        missing_fields.append("change_id")
        questions.append("What is the change ID (e.g. CHG-001 or Jira ticket key)?")

    if _is_missing_or_vague(raw_type):
        missing_fields.append("type")
        valid_list = ", ".join(t.value for t in ChangeType)
        questions.append(f"What type of change is this ({valid_list})?")
    else:
        assert raw_type is not None
        normalized_type = raw_type.strip().lower().replace("-", "_")
        try:
            parsed_type = ChangeType(normalized_type)
        except ValueError as exc:
            valid_list = ", ".join(t.value for t in ChangeType)
            raise IntentValidationError(
                f"Invalid change type '{raw_type}'. Must be one of: {valid_list}.",
                code="invalid_type",
                questions=[f"Which supported change type applies ({valid_list})?"],
            ) from exc

    if _is_missing_or_vague(product):
        missing_fields.append("product")
        questions.append("Which product is affected?")

    if _is_missing_or_vague(version):
        missing_fields.append("version")
        questions.append("Which version is affected?")

    if missing_fields:
        if missing_fields == ["change_id"]:
            code = "missing_change_id"
        elif missing_fields == ["type"]:
            code = "missing_type"
        elif missing_fields == ["product"]:
            code = "missing_product"
        elif missing_fields == ["version"]:
            code = "missing_version"
        elif set(missing_fields) == {"product", "version"}:
            code = "missing_scope"
        else:
            code = "missing_required_fields"

        raise IntentValidationError(
            f"Missing or vague required field(s): {', '.join(missing_fields)}.",
            code=code,
            questions=questions,
        )

    assert change_id is not None
    assert parsed_type is not None
    assert product is not None
    assert version is not None

    replacement_version = _to_opt_str(data.get("replacement_version"))
    if replacement_version is None and parsed_type == ChangeType.VERSION_BUMP:
        replacement_version = _to_opt_str(data.get("new_version"))

    replacement_topic = _to_opt_str(data.get("replacement_topic"))
    eol_date = _to_opt_str(data.get("eol_date"))
    action_mode = _to_opt_str(data.get("action_mode")) or "mode_b"
    old_command = _to_opt_str(data.get("old_command"))
    new_command = _to_opt_str(data.get("new_command"))
    old_term = _to_opt_str(data.get("old_term"))
    new_term = _to_opt_str(data.get("new_term"))
    new_product = _to_opt_str(data.get("new_product"))
    if new_product is None:
        new_product = _to_opt_str(data.get("replacement_product"))

    target_topics = data.get("target_topics", [])
    exclude_changelogs = data.get("exclude_changelogs", True)
    exclude_patterns = data.get("exclude_patterns", list(DEFAULT_EXCLUDE_PATTERNS))
    description = _to_opt_str(data.get("description")) or ""

    if parsed_type == ChangeType.DEPRECATE:
        if _is_missing_or_vague(replacement_version):
            raise IntentValidationError(
                "Replacement required",
                code="replacement_required",
                questions=["What is the replacement version?"],
            )
    elif parsed_type == ChangeType.COMMAND_CHANGE:
        cmd_questions: list[str] = []
        if _is_missing_or_vague(old_command):
            cmd_questions.append("What is the old command being replaced?")
        if _is_missing_or_vague(new_command):
            cmd_questions.append("What is the new command?")
        if cmd_questions:
            raise IntentValidationError(
                "Command change requires both old_command and new_command.",
                code="missing_command_details",
                questions=cmd_questions,
            )
    elif parsed_type == ChangeType.TERMINOLOGY_CHANGE:
        term_questions: list[str] = []
        if _is_missing_or_vague(old_term):
            term_questions.append("What is the old term being replaced?")
        if _is_missing_or_vague(new_term):
            term_questions.append("What is the new term?")
        if term_questions:
            raise IntentValidationError(
                "Terminology change requires both old_term and new_term.",
                code="missing_terminology_details",
                questions=term_questions,
            )

    return ChangeIntent(
        change_id=change_id,
        type=parsed_type,
        product=product,
        version=version,
        replacement_version=replacement_version,
        replacement_topic=replacement_topic,
        eol_date=eol_date,
        action_mode=action_mode,
        old_command=old_command,
        new_command=new_command,
        old_term=old_term,
        new_term=new_term,
        new_product=new_product,
        target_topics=target_topics,
        exclude_changelogs=exclude_changelogs,
        exclude_patterns=exclude_patterns,
        description=description,
    )


def parse_change_yaml(source: Path | str) -> ChangeIntent:
    """Parse and validate a change specification from a YAML file path or YAML string."""
    raw_yaml = _read_text_source(source, "change YAML")
    try:
        loaded = yaml.safe_load(raw_yaml)
    except yaml.YAMLError as exc:
        raise IntentValidationError(
            f"Invalid YAML syntax: {exc}",
            code="invalid_yaml",
            questions=["Please fix the YAML syntax in the change specification."],
        ) from exc

    if not isinstance(loaded, dict):
        raise IntentValidationError(
            "Change YAML must define a key-value mapping at the top level.",
            code="invalid_yaml",
            questions=["Please provide a YAML mapping containing change_id, type, product, and version."],
        )

    return parse_change_dict(loaded)


def _extract_jira_text(value: Any) -> str:
    """Extract plain text from a Jira string or Atlassian Document Format structure."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        parts: list[str] = []
        if isinstance(value.get("text"), str):
            parts.append(value["text"])
        for child in value.get("content", []) if isinstance(value.get("content"), list) else []:
            extracted = _extract_jira_text(child)
            if extracted:
                parts.append(extracted)
        return "\n".join(parts).strip()
    if isinstance(value, list):
        return "\n".join(p for p in (_extract_jira_text(item) for item in value) if p).strip()
    return str(value).strip()


def _extract_named_items(items: Any) -> list[str]:
    """Extract string names from Jira components/versions lists."""
    if not isinstance(items, list):
        return []
    result: list[str] = []
    for item in items:
        if isinstance(item, dict):
            name = _to_opt_str(item.get("name") or item.get("value"))
            if name:
                result.append(name)
        else:
            name = _to_opt_str(item)
            if name:
                result.append(name)
    return result


def _extract_kv_metadata(text: str) -> dict[str, str]:
    """Extract structured 'Key: Value' metadata lines from a Jira description."""
    extracted: dict[str, str] = {}
    if not text:
        return extracted

    alias_map = {
        "change_id": "change_id",
        "type": "type",
        "change_type": "type",
        "product": "product",
        "version": "version",
        "affected_version": "version",
        "replacement_version": "replacement_version",
        "new_version": "replacement_version",
        "replacement_topic": "replacement_topic",
        "eol": "eol_date",
        "eol_date": "eol_date",
        "action_mode": "action_mode",
        "old_command": "old_command",
        "new_command": "new_command",
        "old_term": "old_term",
        "new_term": "new_term",
        "new_product": "new_product",
        "replacement_product": "new_product",
    }

    for line in text.splitlines():
        match = _KV_LINE_RE.match(line)
        if not match:
            continue
        raw_key = match.group(1).strip().lower().replace("-", "_").replace(" ", "_")
        canonical = alias_map.get(raw_key)
        if canonical and canonical not in extracted:
            extracted[canonical] = match.group(2).strip()

    return extracted


def _infer_type_from_text(text: str) -> ChangeType | None:
    """Infer a ChangeType from summary/description only when a single type clearly matches."""
    if not text:
        return None
    matches = [ctype for ctype, pattern in _TYPE_KEYWORDS.items() if pattern.search(text)]
    if len(matches) == 1:
        return matches[0]
    return None


def _load_jira_dict(ticket: dict[str, Any] | Path | str) -> dict[str, Any]:
    """Load a Jira ticket dictionary from a dict, file path, or JSON/YAML string."""
    if isinstance(ticket, dict):
        return ticket

    raw_text = _read_text_source(ticket, "Jira ticket")
    loaded: Any = None
    is_json_file = isinstance(ticket, Path) and ticket.suffix.lower() == ".json"
    if not is_json_file and isinstance(ticket, str) and ticket.strip().lower().endswith(".json"):
        is_json_file = True

    if is_json_file or raw_text.lstrip().startswith("{"):
        try:
            loaded = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise IntentValidationError(
                f"Invalid Jira JSON: {exc}",
                code="invalid_json",
                questions=["Please fix the JSON syntax in the Jira ticket file."],
            ) from exc
    else:
        try:
            loaded = yaml.safe_load(raw_text)
        except yaml.YAMLError as exc:
            raise IntentValidationError(
                f"Invalid Jira YAML/JSON syntax: {exc}",
                code="invalid_yaml",
                questions=["Please provide valid JSON or YAML for the Jira ticket."],
            ) from exc

    if not isinstance(loaded, dict):
        raise IntentValidationError(
            "Jira ticket payload must be a JSON/YAML object.",
            code="invalid_format",
            questions=["Please provide a Jira ticket object with key/fields."],
        )
    return loaded


def parse_jira_ticket(ticket: dict[str, Any] | Path | str) -> ChangeIntent:
    """Parse and validate a Jira-style ticket dict or JSON/YAML file into a ChangeIntent.

    If the ticket is vague (missing product, version, change type, or required
    replacement details), raises IntentValidationError with clarifying questions.
    """
    ticket_dict = _load_jira_dict(ticket)
    fields = ticket_dict.get("fields")
    fields_dict = fields if isinstance(fields, dict) else {}

    def pick(*keys: str) -> Any:
        for key in keys:
            val = ticket_dict.get(key)
            if val is not None and val != "":
                return val
            val = fields_dict.get(key)
            if val is not None and val != "":
                return val
        return None

    summary = _extract_jira_text(pick("summary"))
    description_text = _extract_jira_text(pick("description"))
    kv_meta = _extract_kv_metadata(description_text)

    labels_raw = pick("labels")
    labels = [str(lbl).strip() for lbl in labels_raw] if isinstance(labels_raw, list) else []
    label_kv: dict[str, str] = {}
    label_type: str | None = None
    valid_type_values = {t.value for t in ChangeType}
    for label in labels:
        norm_label = label.lower().replace("-", "_")
        if norm_label in valid_type_values and label_type is None:
            label_type = norm_label
        elif ":" in label:
            k, v = label.split(":", 1)
            k_norm = k.strip().lower().replace("-", "_")
            if v.strip():
                label_kv.setdefault(k_norm, v.strip())

    change_id = _to_opt_str(pick("change_id", "key", "id")) or kv_meta.get("change_id")

    explicit_type = _to_opt_str(pick("type", "change_type")) or kv_meta.get("type") or label_type
    if explicit_type is None:
        combined_text = "\n".join(part for part in (summary, description_text) if part)
        inferred_type = _infer_type_from_text(combined_text)
        explicit_type = inferred_type.value if inferred_type is not None else None

    product = _to_opt_str(pick("product")) or kv_meta.get("product") or label_kv.get("product")
    if product is None:
        components = _extract_named_items(pick("components"))
        if len(components) == 1:
            product = components[0]

    version = (
        _to_opt_str(pick("version", "affected_version"))
        or kv_meta.get("version")
        or label_kv.get("version")
    )
    if version is None:
        affected_versions = _extract_named_items(pick("versions", "affectedVersions"))
        if len(affected_versions) == 1:
            version = affected_versions[0]

    replacement_version = (
        _to_opt_str(pick("replacement_version", "new_version"))
        or kv_meta.get("replacement_version")
        or label_kv.get("replacement_version")
        or label_kv.get("replacement")
    )
    if replacement_version is None and explicit_type in {
        ChangeType.DEPRECATE.value,
        ChangeType.VERSION_BUMP.value,
    }:
        fix_versions = _extract_named_items(pick("fixVersions"))
        if len(fix_versions) == 1 and fix_versions[0] != version:
            replacement_version = fix_versions[0]

    combined_description = description_text or summary

    extracted: dict[str, Any] = {
        "change_id": change_id,
        "type": explicit_type,
        "product": product,
        "version": version,
        "replacement_version": replacement_version,
        "replacement_topic": _to_opt_str(pick("replacement_topic"))
        or kv_meta.get("replacement_topic"),
        "eol_date": _to_opt_str(pick("eol_date", "eol")) or kv_meta.get("eol_date"),
        "action_mode": _to_opt_str(pick("action_mode")) or kv_meta.get("action_mode") or "mode_b",
        "old_command": _to_opt_str(pick("old_command")) or kv_meta.get("old_command"),
        "new_command": _to_opt_str(pick("new_command")) or kv_meta.get("new_command"),
        "old_term": _to_opt_str(pick("old_term")) or kv_meta.get("old_term"),
        "new_term": _to_opt_str(pick("new_term")) or kv_meta.get("new_term"),
        "new_product": _to_opt_str(pick("new_product", "replacement_product"))
        or kv_meta.get("new_product"),
        "target_topics": pick("target_topics") or [],
        "exclude_changelogs": pick("exclude_changelogs")
        if pick("exclude_changelogs") is not None
        else True,
        "exclude_patterns": pick("exclude_patterns")
        if pick("exclude_patterns") is not None
        else list(DEFAULT_EXCLUDE_PATTERNS),
        "description": combined_description,
    }

    return parse_change_dict(extracted)


def detect_conflicting_intents(intents: list[ChangeIntent]) -> list[dict[str, Any]]:
    """Detect conflicting change intents across a batch of tickets/YAML specs."""
    conflicts: list[dict[str, Any]] = []
    for idx in range(len(intents)):
        a = intents[idx]
        for jdx in range(idx + 1, len(intents)):
            b = intents[jdx]
            if a.product.strip().lower() != b.product.strip().lower():
                continue
            if a.version.strip().lower() != b.version.strip().lower():
                continue

            if a.type in (ChangeType.DEPRECATE, ChangeType.VERSION_BUMP) and b.type in (
                ChangeType.DEPRECATE,
                ChangeType.VERSION_BUMP,
            ):
                rep_a = (a.replacement_version or "").strip()
                rep_b = (b.replacement_version or "").strip()
                top_a = (a.replacement_topic or "").strip()
                top_b = (b.replacement_topic or "").strip()
                if (rep_a and rep_b and rep_a != rep_b) or (top_a and top_b and top_a != top_b):
                    conflicts.append(
                        {
                            "change_a": a.change_id,
                            "change_b": b.change_id,
                            "conflict_type": "conflicting_replacement",
                            "reason": (
                                f"Conflicting replacement targets for {a.product} {a.version}: "
                                f"{a.change_id} -> ({rep_a}, {top_a}) vs {b.change_id} -> ({rep_b}, {top_b})."
                            ),
                        }
                    )

            if a.type == ChangeType.COMMAND_CHANGE and b.type == ChangeType.COMMAND_CHANGE:
                old_a = (a.old_command or "").strip()
                new_a = (a.new_command or "").strip()
                old_b = (b.old_command or "").strip()
                new_b = (b.new_command or "").strip()
                if old_a and old_a == old_b and new_a != new_b:
                    conflicts.append(
                        {
                            "change_a": a.change_id,
                            "change_b": b.change_id,
                            "conflict_type": "conflicting_command_target",
                            "reason": f"Command '{old_a}' mapped to both '{new_a}' and '{new_b}'.",
                        }
                    )
                elif old_a and old_a == new_b and new_a == old_b:
                    conflicts.append(
                        {
                            "change_a": a.change_id,
                            "change_b": b.change_id,
                            "conflict_type": "inverse_command_conflict",
                            "reason": f"Inverse command changes: '{old_a}' <-> '{new_a}'.",
                        }
                    )

            if a.type == ChangeType.TERMINOLOGY_CHANGE and b.type == ChangeType.TERMINOLOGY_CHANGE:
                old_a = (a.old_term or "").strip().lower()
                new_a = (a.new_term or "").strip().lower()
                old_b = (b.old_term or "").strip().lower()
                new_b = (b.new_term or "").strip().lower()
                if old_a and old_a == old_b and new_a != new_b:
                    conflicts.append(
                        {
                            "change_a": a.change_id,
                            "change_b": b.change_id,
                            "conflict_type": "conflicting_term_target",
                            "reason": f"Term '{old_a}' mapped to both '{new_a}' and '{new_b}'.",
                        }
                    )
                elif old_a and old_a == new_b and new_a == old_b:
                    conflicts.append(
                        {
                            "change_a": a.change_id,
                            "change_b": b.change_id,
                            "conflict_type": "inverse_term_conflict",
                            "reason": f"Inverse terminology changes: '{old_a}' <-> '{new_a}'.",
                        }
                    )

            if a.type == ChangeType.PRODUCT_RENAME and b.type == ChangeType.PRODUCT_RENAME:
                np_a = (a.new_product or a.new_term or "").strip().lower()
                np_b = (b.new_product or b.new_term or "").strip().lower()
                if np_a and np_b and np_a != np_b:
                    conflicts.append(
                        {
                            "change_a": a.change_id,
                            "change_b": b.change_id,
                            "conflict_type": "conflicting_product_rename",
                            "reason": f"Product '{a.product}' renamed to both '{np_a}' and '{np_b}'.",
                        }
                    )

    return conflicts
