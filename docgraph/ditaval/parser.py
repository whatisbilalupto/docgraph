"""Parsers and SQLite persistence for DITAVAL profiles and subjectScheme taxonomies."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from lxml import etree

from docgraph.ditaval.models import (
    VALID_DITAVAL_ACTIONS,
    DitavalProfile,
    DitavalRule,
    SubjectSchemeDefinition,
)
from docgraph.graph.models import normalize_path


class DitavalParseError(Exception):
    """Raised when a DITAVAL or subjectScheme XML file cannot be parsed."""


def make_secure_xml_parser() -> etree.XMLParser:
    """Create a hardened lxml parser blocking external entities and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
    )


def localname(element: etree._Element) -> str:
    """Return the local tag name without any XML namespace prefix."""
    return etree.QName(element.tag).localname


def _parse_xml_input(
    source: Path | str,
    *,
    repo_path: Path | str | None = None,
) -> tuple[etree._Element, str]:
    """Parse XML from a file path or raw XML string using hardened lxml settings."""
    if isinstance(source, str) and source.lstrip().startswith("<"):
        raw_bytes = source.encode("utf-8")
        display_path = "<inline>"
    else:
        src_path = Path(source)
        if not src_path.is_absolute() and repo_path is not None:
            candidate = Path(repo_path) / src_path
            if candidate.exists():
                src_path = candidate
        try:
            raw_bytes = src_path.read_bytes()
        except OSError as exc:
            raise DitavalParseError(f"Failed to read XML file '{source}': {exc}") from exc
        if repo_path is not None:
            try:
                display_path = normalize_path(
                    src_path.resolve().relative_to(Path(repo_path).resolve()).as_posix()
                )
            except ValueError:
                display_path = normalize_path(str(source))
        else:
            display_path = normalize_path(str(source))

    if not raw_bytes.strip():
        raise DitavalParseError(f"Empty XML input '{display_path}'")

    try:
        root = etree.fromstring(raw_bytes, parser=make_secure_xml_parser())
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise DitavalParseError(f"Malformed XML in '{display_path}': {exc}") from exc

    if root is None or not isinstance(root.tag, str):
        raise DitavalParseError(f"Missing XML root element in '{display_path}'")

    return root, display_path


def _build_conditions_summary(rules: list[DitavalRule]) -> dict[str, Any]:
    """Summarize DITAVAL rules by action and attribute for JSON persistence."""
    grouped: dict[str, dict[str, list[str]]] = {
        "include": {},
        "exclude": {},
        "passthrough": {},
        "flag": {},
    }
    defaults: dict[str, str] = {}

    for rule in rules:
        action = rule.action if rule.action in grouped else "include"
        if not rule.val:
            defaults[rule.att or "*"] = action
            continue
        bucket = grouped[action].setdefault(rule.att, [])
        if rule.val not in bucket:
            bucket.append(rule.val)

    return {
        **grouped,
        "defaults": defaults,
        "rules": [r.to_dict() for r in rules],
    }


def rules_from_conditions(conditions: dict[str, Any] | None) -> list[DitavalRule]:
    """Reconstruct DitavalRule instances from a persisted conditions dictionary."""
    if not isinstance(conditions, dict):
        return []

    raw_rules = conditions.get("rules")
    if isinstance(raw_rules, list):
        rebuilt: list[DitavalRule] = []
        for item in raw_rules:
            if not isinstance(item, dict):
                continue
            action = str(item.get("action") or "include").strip().lower()
            if action not in VALID_DITAVAL_ACTIONS:
                action = "include"
            rebuilt.append(
                DitavalRule(
                    att=str(item.get("att") or "").strip().lower(),
                    val=str(item.get("val") or "").strip(),
                    action=action,
                )
            )
        return rebuilt

    rules: list[DitavalRule] = []
    for action in ("exclude", "include", "passthrough", "flag"):
        mapping = conditions.get(action)
        if not isinstance(mapping, dict):
            continue
        for att, vals in mapping.items():
            if isinstance(vals, list):
                for val in vals:
                    rules.append(
                        DitavalRule(
                            att=str(att).strip().lower(),
                            val=str(val).strip(),
                            action=action,
                        )
                    )
    defaults = conditions.get("defaults")
    if isinstance(defaults, dict):
        for att_key, action in defaults.items():
            rules.append(
                DitavalRule(
                    att="" if att_key == "*" else str(att_key).strip().lower(),
                    val="",
                    action=str(action).strip().lower() or "include",
                )
            )
    return rules


def parse_ditaval(
    source: Path | str,
    *,
    repo_path: Path | str | None = None,
    name: str | None = None,
) -> DitavalProfile:
    """Parse a DITA `.ditaval` file or XML string into a DitavalProfile."""
    root, display_path = _parse_xml_input(source, repo_path=repo_path)
    if localname(root) != "val":
        raise DitavalParseError(
            f"Unsupported DITAVAL root element <{localname(root)}> in '{display_path}' (expected <val>)"
        )

    rules: list[DitavalRule] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = localname(el)
        if tag not in {"prop", "revprop"}:
            continue
        att = (el.attrib.get("att") or ("rev" if tag == "revprop" else "")).strip().lower()
        val = (el.attrib.get("val") or "").strip()
        action = (el.attrib.get("action") or "include").strip().lower()
        if action not in VALID_DITAVAL_ACTIONS:
            action = "include"
        rules.append(DitavalRule(att=att, val=val, action=action))

    profile_name = (name or "").strip()
    if not profile_name:
        profile_name = (
            "inline"
            if display_path == "<inline>"
            else Path(display_path).stem
        )

    return DitavalProfile(
        name=profile_name,
        file_path=display_path,
        rules=rules,
        conditions=_build_conditions_summary(rules),
    )


def _collect_subjectdef_values(el: etree._Element) -> list[str]:
    """Collect leaf subject token keys (or self keys if leaf) from a <subjectdef> subtree."""
    child_subjectdefs = [
        child
        for child in el
        if isinstance(child.tag, str) and localname(child) == "subjectdef"
    ]
    if not child_subjectdefs:
        raw_keys = (el.attrib.get("keys") or "").strip()
        return [tok for tok in raw_keys.split() if tok]

    collected: list[str] = []
    for child in child_subjectdefs:
        for tok in _collect_subjectdef_values(child):
            if tok not in collected:
                collected.append(tok)
    return collected


def parse_subject_scheme(
    source: Path | str,
    *,
    repo_path: Path | str | None = None,
) -> list[SubjectSchemeDefinition]:
    """Parse an OASIS DITA `<subjectScheme>` map into attribute enumeration definitions."""
    root, display_path = _parse_xml_input(source, repo_path=repo_path)
    root_tag = localname(root)
    has_enum = any(
        isinstance(el.tag, str) and localname(el) == "enumerationdef"
        for el in root.iter()
    )
    if root_tag != "subjectScheme" and not has_enum:
        return []

    subject_defs: dict[str, list[str]] = {}
    for el in root.iter():
        if not isinstance(el.tag, str) or localname(el) != "subjectdef":
            continue
        raw_keys = (el.attrib.get("keys") or "").strip()
        if not raw_keys:
            continue
        vals = _collect_subjectdef_values(el)
        for key_token in raw_keys.split():
            bucket = subject_defs.setdefault(key_token, [])
            for val in vals:
                if val not in bucket:
                    bucket.append(val)

    attr_values: dict[str, list[str]] = {}
    for enum_el in root.iter():
        if not isinstance(enum_el.tag, str) or localname(enum_el) != "enumerationdef":
            continue
        attr_names: list[str] = []
        values_for_enum: list[str] = []

        for child in enum_el.iter():
            if not isinstance(child.tag, str):
                continue
            ctag = localname(child)
            if ctag == "attributedef":
                attr_name = (child.attrib.get("name") or "").strip().lower()
                if attr_name and attr_name not in attr_names:
                    attr_names.append(attr_name)
            elif ctag == "subjectdef":
                keyref = (child.attrib.get("keyref") or "").strip()
                if keyref:
                    resolved = subject_defs.get(keyref) or [keyref]
                    for tok in resolved:
                        if tok not in values_for_enum:
                            values_for_enum.append(tok)
                if (child.attrib.get("keys") or "").strip():
                    for tok in _collect_subjectdef_values(child):
                        if tok not in values_for_enum:
                            values_for_enum.append(tok)

        for attr_name in attr_names:
            bucket = attr_values.setdefault(attr_name, [])
            for tok in values_for_enum:
                if tok not in bucket:
                    bucket.append(tok)

    return [
        SubjectSchemeDefinition(
            attribute=attr_name,
            allowed_values=vals,
            file_path=display_path,
            subject_defs=dict(subject_defs),
        )
        for attr_name, vals in attr_values.items()
    ]


class DitavalStore:
    """SQLite persistence helper for `ditaval_profiles` and `subject_schemes`."""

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
                CREATE TABLE IF NOT EXISTS ditaval_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id INTEGER NOT NULL DEFAULT 1,
                    name TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    conditions TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(repo_id, file_path)
                );

                CREATE TABLE IF NOT EXISTS subject_schemes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id INTEGER NOT NULL DEFAULT 1,
                    attribute TEXT NOT NULL,
                    allowed_values TEXT NOT NULL DEFAULT '[]',
                    file_path TEXT NOT NULL DEFAULT '',
                    UNIQUE(repo_id, attribute, file_path)
                );
                """
            )

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> DitavalProfile:
        data = dict(row)
        try:
            conditions = json.loads(data.get("conditions") or "{}")
        except json.JSONDecodeError:
            conditions = {}
        if not isinstance(conditions, dict):
            conditions = {}
        return DitavalProfile(
            id=int(data["id"]),
            repo_id=int(data.get("repo_id") or 1),
            name=str(data.get("name") or ""),
            file_path=str(data.get("file_path") or ""),
            conditions=conditions,
            rules=rules_from_conditions(conditions),
        )

    def save_profile(self, repo_id: int, profile: DitavalProfile) -> DitavalProfile:
        """Insert or update a DITAVAL profile and return it with its DB id."""
        conditions_json = json.dumps(profile.conditions or _build_conditions_summary(profile.rules))
        norm_fp = normalize_path(profile.file_path)
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO ditaval_profiles (repo_id, name, file_path, conditions)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(repo_id, file_path) DO UPDATE SET
                        name = excluded.name,
                        conditions = excluded.conditions
                    """,
                    (int(repo_id), profile.name, norm_fp, conditions_json),
                )
            row = conn.execute(
                "SELECT * FROM ditaval_profiles WHERE repo_id = ? AND file_path = ?",
                (int(repo_id), norm_fp),
            ).fetchone()
            assert row is not None
            return self._row_to_profile(row)
        finally:
            conn.close()

    def get_profile(self, profile_id: int) -> DitavalProfile | None:
        """Fetch a saved DITAVAL profile by primary key id."""
        if not self.db_path.exists():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM ditaval_profiles WHERE id = ?",
                (int(profile_id),),
            ).fetchone()
            return self._row_to_profile(row) if row is not None else None
        finally:
            conn.close()

    def list_profiles(self, repo_id: int = 1) -> list[DitavalProfile]:
        """List saved DITAVAL profiles for a repository ordered by id ascending."""
        if not self.db_path.exists():
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM ditaval_profiles WHERE repo_id = ? ORDER BY id ASC",
                (int(repo_id),),
            ).fetchall()
            return [self._row_to_profile(r) for r in rows]
        finally:
            conn.close()

    def delete_profile(self, profile_id: int) -> bool:
        """Delete a DITAVAL profile by id, returning True if a row was removed."""
        if not self.db_path.exists():
            return False
        conn = self._connect()
        try:
            with conn:
                cur = conn.execute(
                    "DELETE FROM ditaval_profiles WHERE id = ?",
                    (int(profile_id),),
                )
            return cur.rowcount > 0
        finally:
            conn.close()

    def save_subject_scheme(
        self,
        repo_id: int,
        scheme: SubjectSchemeDefinition,
    ) -> SubjectSchemeDefinition:
        """Insert or update a subjectScheme enumeration entry in SQLite."""
        norm_fp = normalize_path(scheme.file_path)
        allowed_json = json.dumps(list(scheme.allowed_values))
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO subject_schemes (repo_id, attribute, allowed_values, file_path)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(repo_id, attribute, file_path) DO UPDATE SET
                        allowed_values = excluded.allowed_values
                    """,
                    (int(repo_id), scheme.attribute.strip().lower(), allowed_json, norm_fp),
                )
            row = conn.execute(
                "SELECT * FROM subject_schemes WHERE repo_id = ? AND attribute = ? AND file_path = ?",
                (int(repo_id), scheme.attribute.strip().lower(), norm_fp),
            ).fetchone()
            assert row is not None
            return SubjectSchemeDefinition(
                id=int(row["id"]),
                repo_id=int(row["repo_id"]),
                attribute=str(row["attribute"]),
                allowed_values=json.loads(row["allowed_values"] or "[]"),
                file_path=str(row["file_path"]),
            )
        finally:
            conn.close()

    def list_subject_schemes(self, repo_id: int = 1) -> list[SubjectSchemeDefinition]:
        """List stored subjectScheme definitions for repo_id."""
        if not self.db_path.exists():
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM subject_schemes WHERE repo_id = ? ORDER BY id ASC",
                (int(repo_id),),
            ).fetchall()
            out: list[SubjectSchemeDefinition] = []
            for r in rows:
                try:
                    allowed = json.loads(r["allowed_values"] or "[]")
                except json.JSONDecodeError:
                    allowed = []
                out.append(
                    SubjectSchemeDefinition(
                        id=int(r["id"]),
                        repo_id=int(r["repo_id"]),
                        attribute=str(r["attribute"]),
                        allowed_values=[str(v) for v in allowed],
                        file_path=str(r["file_path"]),
                    )
                )
            return out
        finally:
            conn.close()
