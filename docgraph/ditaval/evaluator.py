"""DITAVAL visibility evaluation, impact filtering, and per-profile link health checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree

from docgraph.ditaval.models import (
    DitavalProfile,
    DitavalRule,
    FilteredImpactReport,
)
from docgraph.ditaval.parser import (
    localname,
    make_secure_xml_parser,
    rules_from_conditions,
)
from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.parser.dita_parser import safe_parse_dita_file
from docgraph.parser.models import ParsedMap, ParsedTopic
from docgraph.validator import IssueCode, validate_repo

CONDITIONAL_ATTRIBUTES: tuple[str, ...] = (
    "product",
    "platform",
    "audience",
    "otherprops",
    "props",
)

_BROKEN_LINK_CODE_VALUES: frozenset[str] = frozenset(
    {
        IssueCode.BROKEN_XREF.value,
        IssueCode.MISSING_CONREF_ID.value,
        IssueCode.UNDEFINED_KEYREF.value,
        IssueCode.INVALID_XML.value,
        IssueCode.DEPRECATED_IN_ACTIVE_MAP.value,
    }
)


def _coerce_rules(
    profile: DitavalProfile | dict[str, Any] | list[DitavalRule] | None,
) -> list[DitavalRule]:
    """Normalize supported profile representations into a list of DitavalRule."""
    if profile is None:
        return []
    if isinstance(profile, DitavalProfile):
        if profile.rules:
            return list(profile.rules)
        return rules_from_conditions(profile.conditions)
    if isinstance(profile, list):
        return list(profile)
    if isinstance(profile, dict):
        return rules_from_conditions(profile.get("conditions") if "conditions" in profile else profile)
    return []


def extract_element_conditions(el: etree._Element | None) -> dict[str, str]:
    """Extract DITA profiling attributes directly from an XML element."""
    if el is None:
        return {}
    attrs: dict[str, str] = {}
    for att in CONDITIONAL_ATTRIBUTES:
        val = (el.attrib.get(att) or "").strip()
        if val:
            attrs[att] = val
    return attrs


def _load_root_element(full_path: Path) -> etree._Element | None:
    """Safely parse a DITA file on disk into an lxml root element, returning None on failure."""
    if not full_path.is_file():
        return None
    try:
        raw = full_path.read_bytes()
        if not raw.strip():
            return None
        return etree.fromstring(raw, parser=make_secure_xml_parser())
    except (OSError, etree.XMLSyntaxError, ValueError):
        return None


def _extract_effective_element_conditions(el: etree._Element | None) -> dict[str, str]:
    """Merge profiling attributes along element's ancestor chain (child overrides/adds)."""
    if el is None:
        return {}
    chain: list[etree._Element] = []
    cur: etree._Element | None = el
    while cur is not None:
        chain.append(cur)
        cur = cur.getparent()
    merged: dict[str, str] = {}
    for node in reversed(chain):
        for att in CONDITIONAL_ATTRIBUTES:
            val = (node.attrib.get(att) or "").strip()
            if val:
                merged[att] = val
    return merged


def extract_subject_attributes(
    subject: Any,
    *,
    repo_path: Path | str | None = None,
) -> dict[str, str]:
    """Collect DITA conditional attributes from a dict, model object, and optional XML file."""
    attrs: dict[str, str] = {}

    if isinstance(subject, dict):
        file_path = str(subject.get("file_path") or "").strip()
        for att in CONDITIONAL_ATTRIBUTES:
            val = subject.get(att)
            if val is not None and str(val).strip():
                attrs[att] = str(val).strip()
        meta = subject.get("metadata")
        if isinstance(meta, dict):
            cond = meta.get("conditional_attrs")
            if isinstance(cond, dict):
                for att, val in cond.items():
                    if str(val).strip() and att not in attrs:
                        attrs[str(att).strip().lower()] = str(val).strip()
        for extra_k, extra_v in subject.items():
            kl = str(extra_k).strip().lower()
            if kl in CONDITIONAL_ATTRIBUTES and extra_v is not None and str(extra_v).strip():
                attrs[kl] = str(extra_v).strip()
    else:
        file_path = str(getattr(subject, "file_path", "") or "").strip()
        for att in CONDITIONAL_ATTRIBUTES:
            val = getattr(subject, att, None)
            if val is not None and str(val).strip():
                attrs[att] = str(val).strip()

    if repo_path is not None and file_path:
        full_path = Path(repo_path) / file_path
        root = _load_root_element(full_path)
        if root is not None:
            # OASIS DITA conditional processing evaluates XML profiling attributes
            # on the element/root rather than <prolog>/<prodname> catalog metadata.
            return extract_element_conditions(root)

    return attrs


def _evaluate_token(att: str, token: str, rules: list[DitavalRule]) -> str:
    """Resolve action for a single (attribute, token) pair; exclude wins on rule conflict."""
    norm_att = att.strip().lower()
    norm_tok = token.strip().lower()

    specific = [
        r.action.strip().lower()
        for r in rules
        if r.att.strip().lower() == norm_att and r.val.strip().lower() == norm_tok
    ]
    if specific:
        if "exclude" in specific:
            return "exclude"
        return specific[-1]

    att_defaults = [
        r.action.strip().lower()
        for r in rules
        if r.att.strip().lower() == norm_att and not r.val.strip()
    ]
    if att_defaults:
        if "exclude" in att_defaults:
            return "exclude"
        return att_defaults[-1]

    global_defaults = [
        r.action.strip().lower()
        for r in rules
        if not r.att.strip() and not r.val.strip()
    ]
    if global_defaults:
        if "exclude" in global_defaults:
            return "exclude"
        return global_defaults[-1]

    return "include"


def is_visible(
    subject: Any,
    profile: DitavalProfile | dict[str, Any] | list[DitavalRule] | None,
    *,
    repo_path: Path | str | None = None,
) -> bool:
    """Evaluate DITA conditional visibility for a topic, element, or attribute map.

    Rules:
    - Nodes with no conditional attributes are always visible (True).
    - Within a single multi-value attribute (e.g. ``product="enterprise cloud"``),
      the attribute is excluded only if *all* tokens evaluate to ``exclude``.
    - Across multiple attributes (or conflicting rules for the same token),
      ``exclude`` wins: if any attribute evaluates to excluded, returns False.
    """
    rules = _coerce_rules(profile)
    if not rules:
        return True

    attrs = extract_subject_attributes(subject, repo_path=repo_path)
    active_attrs = {k.strip().lower(): v.strip() for k, v in attrs.items() if str(v).strip()}
    if not active_attrs:
        return True

    rule_atts = {r.att.strip().lower() for r in rules if r.att.strip()}
    has_global_default = any(not r.att.strip() and not r.val.strip() for r in rules)

    for att, raw_val in active_attrs.items():
        if att not in rule_atts and not has_global_default:
            continue
        tokens = [tok for tok in raw_val.split() if tok]
        if not tokens:
            continue
        decisions = [_evaluate_token(att, tok, rules) for tok in tokens]
        if all(dec == "exclude" for dec in decisions):
            return False

    return True


def _serialize_impact_item(
    item: Any,
    *,
    repo_path: Path | str | None = None,
) -> dict[str, Any]:
    """Normalize an ImpactedTopic or dict into a dictionary enriched with conditional attrs."""
    if hasattr(item, "model_dump"):
        data = item.model_dump(mode="json")
    elif isinstance(item, dict):
        data = dict(item)
    else:
        data = {
            "node_key": str(getattr(item, "node_key", "")),
            "file_path": str(getattr(item, "file_path", "")),
            "id": str(getattr(item, "id", "")),
            "title": str(getattr(item, "title", "")),
            "product": str(getattr(item, "product", "")),
            "version": str(getattr(item, "version", "")),
            "status": str(getattr(item, "status", "")),
        }

    attrs = extract_subject_attributes(data, repo_path=repo_path)
    if attrs:
        data.setdefault("conditional_attrs", attrs)
        if not data.get("product") and attrs.get("product"):
            data["product"] = attrs["product"]
    return data


def filter_impact(
    report_or_items: Any,
    profile: DitavalProfile | dict[str, Any] | list[DitavalRule] | None,
    *,
    repo_path: Path | str | None = None,
) -> FilteredImpactReport:
    """Partition impacted topics into global, visible (`filtered_impact`), and excluded lists."""
    if hasattr(report_or_items, "impacted_topics"):
        raw_items = list(report_or_items.impacted_topics)
    elif isinstance(report_or_items, dict) and "impacted_topics" in report_or_items:
        raw_items = list(report_or_items.get("impacted_topics") or [])
    elif isinstance(report_or_items, (list, tuple)):
        raw_items = list(report_or_items)
    else:
        raw_items = []

    profile_id = getattr(profile, "id", None) if isinstance(profile, DitavalProfile) else None
    profile_name = (
        profile.name
        if isinstance(profile, DitavalProfile)
        else (str(profile.get("name") or "") if isinstance(profile, dict) else "")
    )

    global_items: list[dict[str, Any]] = []
    filtered_items: list[dict[str, Any]] = []
    excluded_items: list[dict[str, Any]] = []

    for raw in raw_items:
        item_dict = _serialize_impact_item(raw, repo_path=repo_path)
        global_items.append(item_dict)
        if is_visible(item_dict, profile, repo_path=repo_path):
            filtered_items.append(item_dict)
        else:
            excluded_entry = dict(item_dict)
            excluded_entry["filter_reason"] = (
                f"Excluded by DITAVAL profile '{profile_name or 'active'}'"
            )
            excluded_items.append(excluded_entry)

    return FilteredImpactReport(
        ditaval_profile_id=profile_id,
        profile_name=profile_name,
        global_impact=global_items,
        filtered_impact=filtered_items,
        excluded_by_filter=excluded_items,
    )


def _index_file_elements(
    repo: Path,
    rel_paths: list[str],
) -> tuple[dict[str, etree._Element], dict[str, dict[int, etree._Element]], dict[str, dict[str, etree._Element]]]:
    """Parse repo XML files once for fast root, line-number, and element-ID lookups."""
    roots: dict[str, etree._Element] = {}
    by_line: dict[str, dict[int, etree._Element]] = {}
    by_id: dict[str, dict[str, etree._Element]] = {}

    for rel in rel_paths:
        root = _load_root_element(repo / rel)
        if root is None:
            continue
        roots[rel] = root
        line_map: dict[int, etree._Element] = {}
        id_map: dict[str, etree._Element] = {}
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            line_no = int(el.sourceline or 0)
            tag = localname(el)
            if line_no and (
                line_no not in line_map
                or tag in {"xref", "topicref", "chapter", "appendix", "mapref", "keydef"}
                or el.attrib.get("conref")
                or el.attrib.get("keyref")
            ):
                line_map[line_no] = el
            el_id = (el.attrib.get("id") or "").strip()
            if el_id and el_id not in id_map:
                id_map[el_id] = el
        by_line[rel] = line_map
        by_id[rel] = id_map

    return roots, by_line, by_id


def _is_external_link(href: str, scope: str | None) -> bool:
    if (scope or "").strip().lower() == "external":
        return True
    lower = href.strip().lower()
    return "://" in lower or lower.startswith(("mailto:", "tel:", "javascript:", "urn:"))


def _is_active_map_obj(dita_map: ParsedMap) -> bool:
    fname = Path(dita_map.file_path).name.lower()
    if fname.startswith("archive-"):
        return False
    return (dita_map.status or "").strip().lower() != "archived"


def _resolve_target_element(
    target_topic: ParsedTopic,
    target_id: str,
    id_map: dict[str, etree._Element],
) -> etree._Element | None:
    if "/" in target_id:
        req_topic_id, req_elem_id = target_id.split("/", 1)
        if req_elem_id and req_elem_id in id_map:
            return id_map[req_elem_id]
        if req_topic_id and req_topic_id in id_map:
            return id_map[req_topic_id]
        return None
    if target_id in id_map:
        return id_map[target_id]
    if target_topic.id == target_id:
        return id_map.get(target_topic.id)
    return None


def evaluate_health_for_profile(
    repo_path: Path | str,
    store: GraphStore,
    profile: DitavalProfile | None,
) -> dict[str, Any]:
    """Compute global broken links vs deliverable-specific broken links under a DITAVAL profile."""
    repo = Path(repo_path).resolve()
    val_report = validate_repo(repo, store=store)
    broken_global = [
        issue.model_dump(mode="json")
        for issue in val_report.issues
        if issue.code in _BROKEN_LINK_CODE_VALUES
    ]

    if profile is None or not _coerce_rules(profile):
        return {
            "ditaval_profile_id": getattr(profile, "id", None),
            "profile_name": getattr(profile, "name", ""),
            "broken_links_global": broken_global,
            "broken_links_in_profile": list(broken_global),
            "broken_only_in_profile": [],
        }

    # Discover and parse all DITA files on disk
    from docgraph.validator.validator import DitaValidator

    rel_files = DitaValidator(repo, store=store).discover_files()
    parsed_topics: dict[str, ParsedTopic] = {}
    parsed_maps: dict[str, ParsedMap] = {}
    for rel in rel_files:
        parsed, err = safe_parse_dita_file(repo / rel, root_dir=repo)
        if err is not None or parsed is None:
            continue
        if isinstance(parsed, ParsedTopic):
            parsed_topics[parsed.file_path] = parsed
        elif isinstance(parsed, ParsedMap):
            parsed_maps[parsed.file_path] = parsed

    roots, by_line, by_id = _index_file_elements(repo, rel_files)

    def _file_visible(rel_fp: str, parsed_obj: ParsedTopic | ParsedMap | None = None) -> bool:
        attrs = extract_element_conditions(roots.get(rel_fp))
        if parsed_obj is not None:
            if parsed_obj.product and "product" not in attrs:
                attrs["product"] = parsed_obj.product
            if parsed_obj.audience and "audience" not in attrs:
                attrs["audience"] = parsed_obj.audience
        return is_visible(attrs, profile)

    def _line_visible(rel_fp: str, line_no: int) -> bool:
        el = by_line.get(rel_fp, {}).get(line_no)
        if el is None:
            return True
        return is_visible(_extract_effective_element_conditions(el), profile)

    # 1. Global broken links that survive under the DITAVAL profile
    broken_in_profile: list[dict[str, Any]] = []
    for issue in broken_global:
        fp = normalize_path(str(issue.get("file_path") or ""))
        line_no = int(issue.get("line") or 0)
        owner = parsed_topics.get(fp) or parsed_maps.get(fp)
        if not _file_visible(fp, owner):
            continue
        if line_no and not _line_visible(fp, line_no):
            continue
        broken_in_profile.append(issue)

    # 2. Links valid globally that break when targets/elements/keydefs are filtered out
    active_maps = [m for m in parsed_maps.values() if _is_active_map_obj(m)]
    global_keys: set[str] = set()
    visible_keys: set[str] = set()

    for dmap in active_maps:
        map_vis = _file_visible(dmap.file_path, dmap)
        for kd in dmap.keydefs:
            for kname in kd.keys.split():
                global_keys.add(kname)
                if map_vis and _line_visible(dmap.file_path, kd.line):
                    target_vis = True
                    if kd.href and not _is_external_link(kd.href, None):
                        tfile = _resolve_target_path(dmap.file_path, kd.href.split("#", 1)[0])
                        targ = parsed_topics.get(tfile) or parsed_maps.get(tfile)
                        if targ is not None and not _file_visible(tfile, targ):
                            target_vis = False
                    if target_vis:
                        visible_keys.add(kname)
        for tref in dmap.topicrefs:
            if not tref.keys:
                continue
            for kname in tref.keys.split():
                global_keys.add(kname)
                if map_vis and _line_visible(dmap.file_path, tref.line):
                    target_vis = True
                    if tref.href and not _is_external_link(tref.href, tref.scope):
                        tfile = _resolve_target_path(dmap.file_path, tref.href.split("#", 1)[0])
                        targ = parsed_topics.get(tfile) or parsed_maps.get(tfile)
                        if targ is not None and not _file_visible(tfile, targ):
                            target_vis = False
                    if target_vis:
                        visible_keys.add(kname)

    broken_only_in_profile: list[dict[str, Any]] = []
    seen_conditional: set[tuple[str, int, str, str]] = set()

    def _add_conditional_issue(
        *,
        code: str,
        file_path: str,
        line: int,
        target: str,
        message: str,
        resolved_target: str = "",
    ) -> None:
        key = (code, file_path, line, target)
        if key in seen_conditional:
            return
        seen_conditional.add(key)
        entry = {
            "code": code,
            "severity": "error",
            "file_path": file_path,
            "line": line,
            "message": message,
            "target": target,
            "details": {
                "resolved_target": resolved_target,
                "ditaval_profile": profile.name,
                "excluded_by_profile": True,
            },
        }
        broken_only_in_profile.append(entry)
        broken_in_profile.append(entry)

    # Check xrefs, conrefs, keyrefs inside visible topics
    for topic in parsed_topics.values():
        if not _file_visible(topic.file_path, topic):
            continue

        for xref in topic.xrefs:
            if _is_external_link(xref.href, xref.scope):
                continue
            if not _line_visible(topic.file_path, xref.line):
                continue
            if xref.href:
                tfile = (
                    _resolve_target_path(topic.file_path, xref.target_file)
                    if xref.target_file
                    else topic.file_path
                )
                targ_topic = parsed_topics.get(tfile)
                targ_map = parsed_maps.get(tfile)
                if targ_topic is not None or targ_map is not None:
                    if not _file_visible(tfile, targ_topic or targ_map):
                        _add_conditional_issue(
                            code=IssueCode.BROKEN_XREF.value,
                            file_path=topic.file_path,
                            line=xref.line,
                            target=xref.href,
                            resolved_target=tfile,
                            message=(
                                f"Conditional broken xref '{xref.href}': target '{tfile}' "
                                f"is excluded by DITAVAL profile '{profile.name}'."
                            ),
                        )
                        continue
                    if xref.target_id and targ_topic is not None:
                        target_el = _resolve_target_element(
                            targ_topic,
                            xref.target_id,
                            by_id.get(tfile, {}),
                        )
                        if target_el is not None and not is_visible(
                            _extract_effective_element_conditions(target_el),
                            profile,
                        ):
                            _add_conditional_issue(
                                code=IssueCode.BROKEN_XREF.value,
                                file_path=topic.file_path,
                                line=xref.line,
                                target=xref.href,
                                resolved_target=tfile,
                                message=(
                                    f"Conditional broken xref '{xref.href}': target element "
                                    f"'{xref.target_id}' is excluded by DITAVAL profile '{profile.name}'."
                                ),
                            )

        for conref in topic.conrefs:
            if not _line_visible(topic.file_path, conref.line):
                continue
            tfile = (
                _resolve_target_path(topic.file_path, conref.target_file)
                if conref.target_file
                else topic.file_path
            )
            targ_topic = parsed_topics.get(tfile)
            if targ_topic is None:
                continue
            if not _file_visible(tfile, targ_topic):
                _add_conditional_issue(
                    code=IssueCode.MISSING_CONREF_ID.value,
                    file_path=topic.file_path,
                    line=conref.line,
                    target=conref.conref,
                    resolved_target=tfile,
                    message=(
                        f"Conditional broken conref '{conref.conref}': target '{tfile}' "
                        f"is excluded by DITAVAL profile '{profile.name}'."
                    ),
                )
                continue
            if conref.conref_target_id:
                target_el = by_id.get(tfile, {}).get(conref.conref_target_id)
                if target_el is not None and not is_visible(
                    _extract_effective_element_conditions(target_el),
                    profile,
                ):
                    _add_conditional_issue(
                        code=IssueCode.MISSING_CONREF_ID.value,
                        file_path=topic.file_path,
                        line=conref.line,
                        target=conref.conref,
                        resolved_target=tfile,
                        message=(
                            f"Conditional broken conref '{conref.conref}': target element "
                            f"'{conref.conref_target_id}' is excluded by DITAVAL profile '{profile.name}'."
                        ),
                    )

        for kref in topic.keyrefs:
            if not _line_visible(topic.file_path, kref.line):
                continue
            if kref.keyref in global_keys and kref.keyref not in visible_keys:
                _add_conditional_issue(
                    code=IssueCode.UNDEFINED_KEYREF.value,
                    file_path=topic.file_path,
                    line=kref.line,
                    target=kref.keyref,
                    message=(
                        f"Conditional undefined keyref '{kref.keyref}': defining keydef "
                        f"is excluded by DITAVAL profile '{profile.name}'."
                    ),
                )

    # Check visible map topicrefs pointing to excluded topics/maps
    for dmap in active_maps:
        if not _file_visible(dmap.file_path, dmap):
            continue
        for tref in dmap.topicrefs:
            if not tref.href or _is_external_link(tref.href, tref.scope):
                continue
            if not _line_visible(dmap.file_path, tref.line):
                continue
            tfile = _resolve_target_path(dmap.file_path, tref.href.split("#", 1)[0])
            targ = parsed_topics.get(tfile) or parsed_maps.get(tfile)
            if targ is not None and not _file_visible(tfile, targ):
                _add_conditional_issue(
                    code=IssueCode.BROKEN_XREF.value,
                    file_path=dmap.file_path,
                    line=tref.line,
                    target=tref.href,
                    resolved_target=tfile,
                    message=(
                        f"Conditional broken topicref '{tref.href}': target '{tfile}' "
                        f"is excluded by DITAVAL profile '{profile.name}'."
                    ),
                )

    return {
        "ditaval_profile_id": profile.id,
        "profile_name": profile.name,
        "broken_links_global": broken_global,
        "broken_links_in_profile": broken_in_profile,
        "broken_only_in_profile": broken_only_in_profile,
    }
