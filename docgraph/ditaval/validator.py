"""SubjectScheme taxonomy validation with difflib close-match suggestions."""

from __future__ import annotations

import difflib
from pathlib import Path

from lxml import etree

from docgraph.ditaval.evaluator import extract_element_conditions
from docgraph.ditaval.models import (
    SubjectSchemeDefinition,
    TaxonomyValidationReport,
    TaxonomyViolation,
)
from docgraph.ditaval.parser import (
    DitavalParseError,
    DitavalStore,
    localname,
    make_secure_xml_parser,
    parse_subject_scheme,
)
from docgraph.graph.store import GraphStore
from docgraph.validator.validator import DitaValidator


def _discover_repo_schemes(
    repo: Path,
    *,
    db_path: Path | str | None = None,
    store: GraphStore | None = None,
    repo_id: int = 1,
    schemes: list[SubjectSchemeDefinition] | None = None,
) -> list[SubjectSchemeDefinition]:
    """Load subjectScheme attribute definitions from explicit list, DB, or repo maps."""
    if schemes is not None:
        return list(schemes)

    resolved_db: Path | None = None
    if db_path is not None and str(db_path) != ":memory:":
        resolved_db = Path(db_path)
    elif store is not None and store.db_path != ":memory:":
        resolved_db = Path(store.db_path)
    elif (repo / ".docgraph" / "docgraph.db").is_file():
        resolved_db = repo / ".docgraph" / "docgraph.db"

    combined: dict[str, list[str]] = {}
    if resolved_db is not None and resolved_db.exists():
        for saved in DitavalStore(resolved_db).list_subject_schemes(repo_id=repo_id):
            bucket = combined.setdefault(saved.attribute, [])
            for val in saved.allowed_values:
                if val not in bucket:
                    bucket.append(val)

    for map_path in sorted(list(repo.rglob("*.ditamap")) + list(repo.rglob("*.bookmap"))):
        try:
            parsed_schemes = parse_subject_scheme(map_path, repo_path=repo)
        except DitavalParseError:
            continue
        for item in parsed_schemes:
            if resolved_db is not None:
                DitavalStore(resolved_db).save_subject_scheme(repo_id, item)
            bucket = combined.setdefault(item.attribute, [])
            for val in item.allowed_values:
                if val not in bucket:
                    bucket.append(val)

    return [
        SubjectSchemeDefinition(attribute=attr, allowed_values=vals, repo_id=repo_id)
        for attr, vals in sorted(combined.items())
    ]


def validate_taxonomy(
    repo_path: Path | str,
    *,
    db_path: Path | str | None = None,
    store: GraphStore | None = None,
    repo_id: int = 1,
    schemes: list[SubjectSchemeDefinition] | None = None,
) -> TaxonomyValidationReport:
    """Validate DITA profiling attribute values against subjectScheme allowed values."""
    repo = Path(repo_path).resolve()
    active_schemes = _discover_repo_schemes(
        repo,
        db_path=db_path,
        store=store,
        repo_id=repo_id,
        schemes=schemes,
    )

    if not active_schemes:
        return TaxonomyValidationReport(
            valid=True,
            repo_id=repo_id,
            schemes_checked=0,
            topics_checked=0,
            violations=[],
        )

    allowed_by_attr: dict[str, list[str]] = {
        s.attribute.strip().lower(): list(s.allowed_values)
        for s in active_schemes
        if s.allowed_values
    }
    if not allowed_by_attr:
        return TaxonomyValidationReport(
            valid=True,
            repo_id=repo_id,
            schemes_checked=len(active_schemes),
            topics_checked=0,
            violations=[],
        )

    dita_files = DitaValidator(repo, store=store).discover_files()
    violations: list[TaxonomyViolation] = []
    topics_checked = 0
    parser = make_secure_xml_parser()

    for rel in dita_files:
        full_path = repo / rel
        try:
            raw = full_path.read_bytes()
            if not raw.strip():
                continue
            root = etree.fromstring(raw, parser=parser)
        except (OSError, etree.XMLSyntaxError, ValueError):
            continue

        root_tag = localname(root)
        if root_tag == "subjectScheme":
            continue

        topics_checked += 1
        topic_id = (root.attrib.get("id") or "").strip() or rel
        seen_in_file: set[tuple[str, str]] = set()

        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            el_attrs = extract_element_conditions(el)
            for att_name, allowed_vals in allowed_by_attr.items():
                raw_val = (
                    el_attrs.get(att_name)
                    if att_name in el_attrs
                    else (el.attrib.get(att_name) or "").strip()
                )
                if not raw_val:
                    continue
                for token in raw_val.split():
                    if token in allowed_vals:
                        continue
                    dedup_key = (att_name, token)
                    if dedup_key in seen_in_file:
                        continue
                    seen_in_file.add(dedup_key)
                    matches = difflib.get_close_matches(token, allowed_vals, n=1, cutoff=0.4)
                    suggestion = matches[0] if matches else None
                    violations.append(
                        TaxonomyViolation(
                            topic_id=topic_id,
                            file_path=rel,
                            attribute=att_name,
                            value=token,
                            error=(
                                f"Invalid @{att_name}='{token}' in '{rel}'; "
                                f"allowed values: {allowed_vals}"
                            ),
                            suggestion=suggestion,
                            allowed_values=list(allowed_vals),
                            line=int(el.sourceline or 0),
                        )
                    )

    return TaxonomyValidationReport(
        valid=len(violations) == 0,
        repo_id=repo_id,
        schemes_checked=len(allowed_by_attr),
        topics_checked=topics_checked,
        violations=violations,
    )
