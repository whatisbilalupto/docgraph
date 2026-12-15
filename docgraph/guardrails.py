"""Guardrail ruleset persistence, styleguide rule extraction, and DITA topic scanner."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from docgraph.validator.validator import DitaValidator

VALID_SEVERITIES = frozenset({"block", "warn", "off"})

DEFAULT_GUARDRAIL_RULES: list[dict[str, Any]] = [
    {
        "id": "no-legacy-cli-flag",
        "category": "terminology",
        "pattern": r"--legacy-init",
        "replacement": "--bootstrap",
        "severity": "block",
        "description": "Block deprecated --legacy-init CLI flag in active DITA topics.",
    },
    {
        "id": "prefer-nimbusx-casing",
        "category": "branding",
        "pattern": r"\bnimbus-x\b",
        "replacement": "NimbusX",
        "severity": "warn",
        "description": "Warn on non-canonical product spelling 'nimbus-x'.",
    },
    {
        "id": "avoid-hardcoded-localhost",
        "category": "security",
        "pattern": r"http://127\.0\.0\.1:8080",
        "replacement": "https://api.nimbusx.example.com",
        "severity": "warn",
        "description": "Warn on hardcoded local dev port URLs in production docs.",
    },
    {
        "id": "no-todo-placeholders",
        "category": "completeness",
        "pattern": r"\b(?:TODO|TBD|FIXME)\b",
        "replacement": "",
        "severity": "off",
        "description": "Flag unresolved TODO/TBD/FIXME markers.",
    },
]


def validate_guardrail_rule(raw: Any, index: int = 0) -> dict[str, Any]:
    """Validate a single guardrail rule dict against the required schema."""
    if not isinstance(raw, dict):
        raise ValueError(f"Rule #{index + 1} must be an object.")
    rule_id = str(raw.get("id") or "").strip()
    category = str(raw.get("category") or "").strip()
    pattern = str(raw.get("pattern") or "").strip()
    replacement = "" if raw.get("replacement") is None else str(raw.get("replacement"))
    severity = str(raw.get("severity") or "").strip().lower()
    description = str(raw.get("description") or "").strip()

    if not rule_id:
        raise ValueError(f"Rule #{index + 1} is missing required field 'id'.")
    if not category:
        raise ValueError(f"Rule '{rule_id}' is missing required field 'category'.")
    if not pattern:
        raise ValueError(f"Rule '{rule_id}' is missing required field 'pattern'.")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Rule '{rule_id}' has invalid regex pattern '{pattern}': {exc}") from exc
    if severity not in VALID_SEVERITIES:
        raise ValueError(
            f"Rule '{rule_id}' has invalid severity '{severity}'; expected 'block', 'warn', or 'off'."
        )
    out: dict[str, Any] = {
        "id": rule_id,
        "category": category,
        "pattern": pattern,
        "replacement": replacement,
        "severity": severity,
    }
    if description:
        out["description"] = description
    return out


def validate_guardrail_ruleset(raw_rules: Any) -> list[dict[str, Any]]:
    """Validate and deduplicate a list of guardrail rules by id."""
    if not isinstance(raw_rules, list):
        raise ValueError("'rules' must be a list of rule objects.")
    validated: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    for idx, item in enumerate(raw_rules):
        rule = validate_guardrail_rule(item, index=idx)
        rid = rule["id"]
        if rid in seen_ids:
            validated[seen_ids[rid]] = rule
        else:
            seen_ids[rid] = len(validated)
            validated.append(rule)
    return validated


def _rules_file(repo_path: Path) -> Path:
    return (repo_path / ".docgraph" / "guardrails.json").resolve()


def _audit_file(repo_path: Path) -> Path:
    return (repo_path / ".docgraph" / "guardrails_audit.json").resolve()


def load_guardrail_rules(repo_path: Path | str) -> list[dict[str, Any]]:
    """Load persisted guardrail rules for repo_path or return defaults."""
    repo = Path(repo_path).resolve()
    cfg = _rules_file(repo)
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("rules"), list):
                return validate_guardrail_ruleset(data["rules"])
            if isinstance(data, list):
                return validate_guardrail_ruleset(data)
        except Exception:
            pass
    return [dict(r) for r in DEFAULT_GUARDRAIL_RULES]


def save_guardrail_rules(repo_path: Path | str, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate and persist guardrail rules to .docgraph/guardrails.json."""
    repo = Path(repo_path).resolve()
    clean = validate_guardrail_ruleset(rules)
    target = _rules_file(repo)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"rules": clean}, indent=2), encoding="utf-8")
    return clean


def load_guardrail_audit(repo_path: Path | str) -> dict[str, Any] | None:
    """Load last persisted guardrail audit summary if present."""
    repo = Path(repo_path).resolve()
    af = _audit_file(repo)
    if af.is_file():
        try:
            data = json.loads(af.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return None


def scan_repo_guardrails(
    repo_path: Path | str,
    rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Scan all DITA topic/map files in repo_path against active guardrail rules."""
    repo = Path(repo_path).resolve()
    active_rules = validate_guardrail_ruleset(rules) if rules is not None else load_guardrail_rules(repo)
    compiled: list[tuple[dict[str, Any], re.Pattern[str]]] = []
    for r in active_rules:
        if r["severity"] == "off":
            continue
        compiled.append((r, re.compile(r["pattern"])))

    files = [fp for fp in DitaValidator(repo).discover_files() if fp.endswith((".dita", ".ditamap", ".bookmap"))]
    topic_files = [fp for fp in files if fp.endswith(".dita")]
    findings: list[dict[str, Any]] = []
    block_count = 0
    warn_count = 0

    for rel in files:
        full = repo / rel
        try:
            text = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for rule, regex in compiled:
            for match in regex.finditer(text):
                line_no = text.count("\n", 0, match.start()) + 1
                sev = rule["severity"]
                if sev == "block":
                    block_count += 1
                elif sev == "warn":
                    warn_count += 1
                if len(findings) < 250:
                    findings.append(
                        {
                            "rule_id": rule["id"],
                            "category": rule["category"],
                            "severity": sev,
                            "file_path": rel,
                            "line": line_no,
                            "match": match.group(0)[:120],
                            "replacement": rule["replacement"],
                        }
                    )

    pr_gate_status = "blocked" if block_count > 0 else ("warning" if warn_count > 0 else "passed")
    audit = {
        "topics_scanned": len(topic_files),
        "files_scanned": len(files),
        "rules_active": sum(1 for r in active_rules if r["severity"] != "off"),
        "rules_total": len(active_rules),
        "block_count": block_count,
        "warn_count": warn_count,
        "pr_gate_status": pr_gate_status,
        "findings": findings,
    }
    af = _audit_file(repo)
    af.parent.mkdir(parents=True, exist_ok=True)
    af.write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


def extract_rules_from_styleguide_text(text: str, filename: str = "styleguide.md") -> list[dict[str, Any]]:
    """Extract candidate guardrail rules from Markdown or extracted PDF styleguide text."""
    extracted: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # Match patterns like: Use `X` instead of `Y` / Replace `old` with `new` / Avoid `foo`
    instead_re = re.compile(
        r"(?:use|prefer)\s+[`'\"]?([A-Za-z0-9_.:/\- ]{2,40})[`'\"]?\s+instead\s+of\s+[`'\"]?([A-Za-z0-9_.:/\- ]{2,40})[`'\"]?",
        re.IGNORECASE,
    )
    replace_re = re.compile(
        r"(?:replace|change)\s+[`'\"]?([A-Za-z0-9_.:/\- ]{2,40})[`'\"]?\s+(?:with|to)\s+[`'\"]?([A-Za-z0-9_.:/\- ]{2,40})[`'\"]?",
        re.IGNORECASE,
    )
    avoid_re = re.compile(
        r"(?:do\s+not\s+use|never\s+use|avoid|forbid|ban)\s+[`'\"]?([A-Za-z0-9_.:/\-]{2,40})[`'\"]?",
        re.IGNORECASE,
    )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        severity = "block" if any(k in line.lower() for k in ("must not", "never", "block", "forbidden", "required")) else "warn"

        m = instead_re.search(line)
        if m:
            rep, pat = m.group(1).strip(), m.group(2).strip()
            rid = re.sub(r"[^a-z0-9]+", "-", f"style-{pat}".lower()).strip("-")[:48] or f"style-{len(extracted) + 1}"
            if rid not in seen_ids:
                seen_ids.add(rid)
                extracted.append(
                    {
                        "id": rid,
                        "category": "styleguide",
                        "pattern": re.escape(pat),
                        "replacement": rep,
                        "severity": severity,
                    }
                )
            continue

        m = replace_re.search(line)
        if m:
            pat, rep = m.group(1).strip(), m.group(2).strip()
            rid = re.sub(r"[^a-z0-9]+", "-", f"style-{pat}".lower()).strip("-")[:48] or f"style-{len(extracted) + 1}"
            if rid not in seen_ids:
                seen_ids.add(rid)
                extracted.append(
                    {
                        "id": rid,
                        "category": "styleguide",
                        "pattern": re.escape(pat),
                        "replacement": rep,
                        "severity": severity,
                    }
                )
            continue

        m = avoid_re.search(line)
        if m:
            pat = m.group(1).strip()
            rid = re.sub(r"[^a-z0-9]+", "-", f"avoid-{pat}".lower()).strip("-")[:48] or f"avoid-{len(extracted) + 1}"
            if rid not in seen_ids:
                seen_ids.add(rid)
                extracted.append(
                    {
                        "id": rid,
                        "category": "styleguide",
                        "pattern": re.escape(pat),
                        "replacement": "",
                        "severity": severity,
                    }
                )

    if not extracted:
        stem = re.sub(r"[^a-z0-9]+", "-", Path(filename).stem.lower()).strip("-") or "styleguide"
        extracted.append(
            {
                "id": f"{stem}-review-marker",
                "category": "styleguide",
                "pattern": r"\bTODO\b",
                "replacement": "",
                "severity": "warn",
            }
        )
    return extracted
