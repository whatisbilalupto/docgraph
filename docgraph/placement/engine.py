"""Topic placement recommendation, duplicate detection, orphan discovery, and approved map insertion."""

from __future__ import annotations

from dataclasses import dataclass, field
import difflib
import math
from pathlib import Path
import posixpath
import re
from typing import Any

from lxml import etree

from docgraph.editor.deprecation import (
    _element_ns,
    _insert_indented,
    _localname,
    _make_tag,
    _safe_parse_xml,
    _serialize_xml,
)
from docgraph.graph.models import EdgeType, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.parser.dita_parser import (
    TOPIC_ROOT_TAGS,
    TOPICREF_TAGS,
    normalize_file_path,
    safe_parse_dita_file,
)
from docgraph.parser.models import ParsedTopic
from docgraph.placement.models import (
    ApprovalRequiredError,
    DuplicateMatch,
    InsertResult,
    MapSuggestion,
    OrphanTopic,
    PlacementProposal,
)

_BODY_TAGS: frozenset[str] = frozenset(
    {"body", "conbody", "taskbody", "refbody", "troublebody"}
)
_SKIP_ENTITY_TAGS: frozenset[str] = frozenset({"prolog", "titlealts"})
_COMMAND_TAGS: frozenset[str] = frozenset({"cmd", "codeph", "command", "synph", "apiname"})
_CHAPTER_CONTAINER_TAGS: frozenset[str] = frozenset(
    {"chapter", "topichead", "part", "appendix"}
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "how",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "run",
        "that",
        "the",
        "these",
        "this",
        "those",
        "to",
        "use",
        "using",
        "was",
        "were",
        "will",
        "with",
        "you",
        "your",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_VERSION_HINT_RE = re.compile(r"(?:^|[^a-z0-9])v?(\d+(?:\.\d+)*)(?:$|[^a-z0-9])", re.IGNORECASE)

_AUDIENCE_ALIASES: dict[str, frozenset[str]] = {
    "admin": frozenset({"admin", "admins", "administrator", "administrators"}),
    "administrator": frozenset({"admin", "admins", "administrator", "administrators"}),
    "developer": frozenset({"developer", "developers", "dev", "devs"}),
    "dev": frozenset({"developer", "developers", "dev", "devs"}),
    "user": frozenset({"user", "users", "end-user", "enduser", "end_user"}),
    "end-user": frozenset({"user", "users", "end-user", "enduser", "end_user"}),
    "operator": frozenset({"operator", "operators", "ops"}),
}


@dataclass
class _MapTopicEntry:
    """Flattened topic reference inside a DITA map with chapter context."""

    file_path: str
    navtitle: str
    chapter_title: str
    position_index: int
    raw_href: str = ""


@dataclass
class _TopicScoreBreakdown:
    """Detailed overlap score between a new topic and an existing topic in a map."""

    entry: _MapTopicEntry
    title: str
    score: float
    shared_entities: list[str] = field(default_factory=list)


def _make_secure_parser() -> etree.XMLParser:
    """Create a hardened lxml XMLParser blocking external entities and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
    )


def _element_text(element: etree._Element | None) -> str:
    """Extract normalized whitespace-collapsed text from an element and descendants."""
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _tokenize(text: str, *, filter_stopwords: bool = True) -> list[str]:
    """Extract deduplicated normalized tokens from text preserving order."""
    seen: set[str] = set()
    tokens: list[str] = []
    for tok in _TOKEN_RE.findall(text.lower()):
        if len(tok) < 2:
            continue
        if filter_stopwords and tok in _STOPWORDS:
            continue
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)
    return tokens


def _dedupe_preserve_order(items: list[str], *, case_insensitive: bool = True) -> list[str]:
    """Deduplicate strings preserving first-seen order."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = " ".join(item.split()).strip()
        if not cleaned:
            continue
        key = cleaned.lower() if case_insensitive else cleaned
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def _is_archive_map(file_path: str) -> bool:
    """Return True if file_path is an archive-*.ditamap file."""
    base = posixpath.basename(normalize_path(file_path)).lower()
    return base.startswith("archive-") and base.endswith(".ditamap")


def _compute_relative_href(from_file: str, to_file: str) -> str:
    """Compute a POSIX relative href from from_file's directory to to_file."""
    from_norm = normalize_path(from_file)
    to_norm = normalize_path(to_file)
    if posixpath.isabs(from_norm) != posixpath.isabs(to_norm):
        return to_norm
    from_dir = posixpath.dirname(from_norm) or "."
    return posixpath.relpath(to_norm, start=from_dir).replace("\\", "/")


def extract_topic_entities(path: Path | str) -> dict[str, Any]:
    """Safely parse a DITA topic XML file and extract normalized text, commands, keyrefs, tokens, and IDs."""
    file_path = Path(path)
    empty_result: dict[str, Any] = {
        "valid": False,
        "error": "",
        "topic_id": "",
        "title": "",
        "shortdesc": "",
        "body_text": "",
        "full_text": "",
        "commands": [],
        "command_tokens": [],
        "keyrefs": [],
        "title_tokens": [],
        "body_tokens": [],
        "tokens": [],
        "element_ids": [],
        "conref_candidates": [],
    }

    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        empty_result["error"] = f"Failed to read '{file_path}': {exc}"
        return empty_result

    if not raw_bytes.strip():
        empty_result["error"] = f"Empty XML file '{file_path}'"
        return empty_result

    try:
        root = etree.fromstring(raw_bytes, parser=_make_secure_parser())
    except (etree.XMLSyntaxError, ValueError) as exc:
        empty_result["error"] = f"Malformed XML in '{file_path}': {exc}"
        return empty_result

    if root is None or not isinstance(root.tag, str):
        empty_result["error"] = f"Missing XML root element in '{file_path}'"
        return empty_result

    root_tag = _localname(root)
    if root_tag not in TOPIC_ROOT_TAGS:
        empty_result["error"] = f"Unsupported topic root <{root_tag}> in '{file_path}'"
        return empty_result

    topic_id = (root.attrib.get("id") or "").strip()
    title = ""
    shortdesc = ""
    body_parts: list[str] = []

    for child in root:
        if not isinstance(child.tag, str):
            continue
        tag = _localname(child)
        if tag == "title" and not title:
            title = _element_text(child)
        elif tag == "shortdesc" and not shortdesc:
            shortdesc = _element_text(child)
        elif tag == "abstract" and not shortdesc:
            shortdesc = _element_text(child)
        elif tag in _BODY_TAGS:
            txt = _element_text(child)
            if txt:
                body_parts.append(txt)

    if not body_parts:
        for child in root:
            if not isinstance(child.tag, str):
                continue
            tag = _localname(child)
            if tag in _SKIP_ENTITY_TAGS or tag in ("title", "shortdesc", "abstract", "related-links"):
                continue
            txt = _element_text(child)
            if txt:
                body_parts.append(txt)

    body_text = " ".join(body_parts)
    full_text = " ".join(part for part in (title, shortdesc, body_text) if part)

    raw_commands: list[str] = []
    keyrefs: list[str] = []
    element_ids: list[str] = []
    conref_candidates: list[tuple[str, str]] = []

    def _walk(el: etree._Element, in_skip: bool = False) -> None:
        if not isinstance(el.tag, str):
            return
        tag = _localname(el)
        next_skip = in_skip or (tag in _SKIP_ENTITY_TAGS)

        el_id = (el.attrib.get("id") or "").strip()
        if el_id:
            element_ids.append(el_id)
            if el is not root:
                conref_candidates.append((el_id, tag))

        keyref_val = (el.attrib.get("keyref") or "").strip()
        if keyref_val:
            keyrefs.append(keyref_val)

        if not next_skip:
            if tag in _COMMAND_TAGS:
                cmd_text = _element_text(el)
                if cmd_text:
                    raw_commands.append(cmd_text)
            elif tag == "codeblock":
                block_text = "".join(el.itertext())
                for line in block_text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith(("$ ", "> ")):
                        stripped = stripped[2:].strip()
                    if stripped and len(stripped) <= 120 and not stripped.startswith(("<", "{", "#")):
                        raw_commands.append(stripped)

        for child in el:
            _walk(child, next_skip)

    _walk(root)

    commands = _dedupe_preserve_order(raw_commands)
    command_tokens = _tokenize(" ".join(commands), filter_stopwords=True)
    unique_keyrefs = _dedupe_preserve_order(keyrefs, case_insensitive=False)
    unique_element_ids = _dedupe_preserve_order(element_ids, case_insensitive=False)
    title_tokens = _tokenize(f"{title} {shortdesc}", filter_stopwords=True)
    body_tokens = _tokenize(body_text, filter_stopwords=True)
    combined_tokens = _dedupe_preserve_order([*title_tokens, *body_tokens], case_insensitive=True)

    return {
        "valid": True,
        "error": "",
        "topic_id": topic_id,
        "title": title,
        "shortdesc": shortdesc,
        "body_text": body_text,
        "full_text": full_text,
        "commands": commands,
        "command_tokens": command_tokens,
        "keyrefs": unique_keyrefs,
        "title_tokens": title_tokens,
        "body_tokens": body_tokens,
        "tokens": combined_tokens,
        "element_ids": unique_element_ids,
        "conref_candidates": conref_candidates,
    }


def compute_text_similarity(text_a: str, text_b: str) -> float:
    """Compute normalized similarity (0.0..1.0) combining SequenceMatcher and token overlap."""
    norm_a = " ".join((text_a or "").lower().split())
    norm_b = " ".join((text_b or "").lower().split())
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0

    seq_ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
    tokens_a = set(_TOKEN_RE.findall(norm_a))
    tokens_b = set(_TOKEN_RE.findall(norm_b))
    if tokens_a and tokens_b:
        dice = (2.0 * len(tokens_a & tokens_b)) / (len(tokens_a) + len(tokens_b))
        combined = 0.7 * seq_ratio + 0.3 * dice
    else:
        combined = seq_ratio

    return round(min(1.0, max(0.0, combined)), 4)


def _norm_version(ver: str) -> str:
    """Normalize a version string for comparison (e.g. 'v2.0' -> '2', '3.0' -> '3')."""
    cleaned = ver.strip().lower()
    if cleaned.startswith("v") and len(cleaned) > 1 and cleaned[1].isdigit():
        cleaned = cleaned[1:]
    if re.fullmatch(r"\d+(?:\.0)+", cleaned):
        return cleaned.split(".", 1)[0]
    return cleaned


def _versions_match(ver_a: str, ver_b: str) -> bool:
    """Return True if two non-empty version strings refer to the same version."""
    na = _norm_version(ver_a)
    nb = _norm_version(ver_b)
    return bool(na and nb and na == nb)


def _split_audience_values(raw: str) -> set[str]:
    """Split an audience string (possibly space/comma separated) into lowercase values."""
    parts = [p.strip().lower() for p in re.split(r"[\s,;]+", raw or "") if p.strip()]
    return set(parts)


def _audience_matches_value(req_audience: str, candidate_audience: str) -> bool:
    """Return True if req_audience matches candidate_audience (including aliases and 'all')."""
    req = req_audience.strip().lower()
    if not req:
        return False
    cand_values = _split_audience_values(candidate_audience)
    if not cand_values:
        return False
    if "all" in cand_values or "general" in cand_values:
        return True
    req_aliases = _AUDIENCE_ALIASES.get(req, frozenset({req}))
    for cv in cand_values:
        cv_aliases = _AUDIENCE_ALIASES.get(cv, frozenset({cv}))
        if req_aliases & cv_aliases:
            return True
    return False


def _text_contains_phrase(text: str, phrase: str) -> bool:
    """Return True if phrase appears as whole word/token boundary in text (case-insensitive)."""
    p = phrase.strip().lower()
    if not p:
        return False
    pattern = rf"(?:^|[^a-z0-9]){re.escape(p)}(?:$|[^a-z0-9])"
    return re.search(pattern, text.lower()) is not None


def _is_map_compatible(
    map_row: dict[str, Any],
    included_topics: list[dict[str, Any]],
    *,
    req_product: str,
    req_version: str,
    req_audience: str,
    known_products: set[str],
    known_audiences: set[str],
) -> bool:
    """Return True if map_row is compatible with (req_product, req_version, req_audience)."""
    map_file = str(map_row.get("file_path") or "")
    if _is_archive_map(map_file):
        return False

    map_title = str(map_row.get("title") or "")
    map_label = f"{map_title} {posixpath.basename(map_file)}".strip()
    meta = map_row.get("metadata") or {}

    m_prod = str(map_row.get("product") or "").strip()
    m_ver = str(map_row.get("version") or "").strip()
    m_aud = str(meta.get("audience") or "").strip()

    inc_products = {
        str(t.get("product") or "").strip()
        for t in included_topics
        if str(t.get("product") or "").strip()
    }
    inc_versions = {
        str(t.get("version") or "").strip()
        for t in included_topics
        if str(t.get("version") or "").strip()
    }
    inc_audiences = {
        str(t.get("audience") or "").strip()
        for t in included_topics
        if str(t.get("audience") or "").strip()
    }

    # 1. Product compatibility
    has_product_signal = False
    if m_prod:
        has_product_signal = True
        if m_prod.lower() != req_product.strip().lower():
            return False
    elif inc_products:
        has_product_signal = True
        if not any(p.lower() == req_product.strip().lower() for p in inc_products):
            return False
    else:
        if _text_contains_phrase(map_label, req_product):
            has_product_signal = True
        else:
            for other_prod in known_products:
                if other_prod.lower() != req_product.strip().lower() and _text_contains_phrase(
                    map_label, other_prod
                ):
                    return False

    # 2. Version compatibility
    has_version_signal = False
    if m_ver:
        has_version_signal = True
        if not _versions_match(m_ver, req_version):
            return False
    else:
        version_hints = _VERSION_HINT_RE.findall(map_label)
        if version_hints:
            has_version_signal = True
            if not any(_versions_match(vh, req_version) for vh in version_hints):
                return False
        elif inc_versions:
            has_version_signal = True
            if not any(_versions_match(v, req_version) for v in inc_versions):
                return False

    # 3. Audience compatibility
    if m_aud:
        if not _audience_matches_value(req_audience, m_aud):
            return False
    else:
        req_aud_aliases = _AUDIENCE_ALIASES.get(
            req_audience.strip().lower(), frozenset({req_audience.strip().lower()})
        )
        req_aud_in_label = any(_text_contains_phrase(map_label, a) for a in req_aud_aliases)
        label_other_audiences = False
        if not req_aud_in_label:
            candidate_other_audiences = known_audiences | set(_AUDIENCE_ALIASES.keys())
            for other_aud in candidate_other_audiences:
                if _audience_matches_value(req_audience, other_aud):
                    continue
                if other_aud.strip().lower() in {"all", "general"}:
                    continue
                if _text_contains_phrase(map_label, other_aud):
                    label_other_audiences = True
                    break
        if label_other_audiences:
            return False
        if inc_audiences:
            specific_audiences = {
                aud
                for aud in inc_audiences
                if aud.strip().lower() not in {"all", "general"}
            }
            target_audiences = specific_audiences or inc_audiences
            if not any(_audience_matches_value(req_audience, aud) for aud in target_audiences):
                return False

    # Require at least some product/version evidence or included topics so completely unrelated empty maps don't match
    if not has_product_signal and not has_version_signal and not included_topics:
        return False

    return True


def _extract_navtitle_from_element(el: etree._Element) -> str:
    """Extract navtitle from @navtitle or child <topicmeta>/<navtitle>."""
    attr = (el.attrib.get("navtitle") or "").strip()
    if attr:
        return attr
    for child in el:
        if not isinstance(child.tag, str):
            continue
        ctag = _localname(child)
        if ctag == "navtitle":
            txt = _element_text(child)
            if txt:
                return txt
        elif ctag == "topicmeta":
            for sub in child:
                if isinstance(sub.tag, str) and _localname(sub) == "navtitle":
                    txt = _element_text(sub)
                    if txt:
                        return txt
    return ""


def _walk_map_entries(
    map_disk_path: Path,
    map_file_path: str,
) -> list[_MapTopicEntry] | None:
    """Walk map XML on disk to extract ordered topicrefs with enclosing chapter/topichead titles."""
    tree, _ = _safe_parse_xml(map_disk_path)
    if tree is None:
        return None
    root = tree.getroot()
    entries: list[_MapTopicEntry] = []

    def _visit(el: etree._Element, current_chapter: str) -> None:
        for child in el:
            if not isinstance(child.tag, str):
                continue
            tag = _localname(child)
            nav = _extract_navtitle_from_element(child)

            if tag in _CHAPTER_CONTAINER_TAGS:
                next_chapter = nav or current_chapter
                href = (child.attrib.get("href") or "").strip().replace("\\", "/")
                scope = (child.attrib.get("scope") or "").strip().lower()
                if href and scope != "external" and "://" not in href:
                    href_file = href.split("#", 1)[0]
                    if href_file:
                        resolved = _resolve_target_path(map_file_path, href_file)
                        entries.append(
                            _MapTopicEntry(
                                file_path=resolved,
                                navtitle=nav,
                                chapter_title=next_chapter,
                                position_index=len(entries),
                                raw_href=href,
                            )
                        )
                _visit(child, next_chapter)
            elif tag in TOPICREF_TAGS:
                href = (child.attrib.get("href") or "").strip().replace("\\", "/")
                scope = (child.attrib.get("scope") or "").strip().lower()
                if href and scope != "external" and "://" not in href:
                    href_file = href.split("#", 1)[0]
                    if href_file:
                        resolved = _resolve_target_path(map_file_path, href_file)
                        entries.append(
                            _MapTopicEntry(
                                file_path=resolved,
                                navtitle=nav,
                                chapter_title=current_chapter,
                                position_index=len(entries),
                                raw_href=href,
                            )
                        )
                child_chapter = current_chapter or nav
                _visit(child, child_chapter)
            else:
                _visit(child, current_chapter)

    _visit(root, "")
    return entries


def _build_map_entries(
    store: GraphStore,
    map_row: dict[str, Any],
    repo_root: Path | None,
) -> list[_MapTopicEntry]:
    """Return ordered _MapTopicEntry list from map XML on disk or fallback to INCLUDES edges."""
    map_file = str(map_row.get("file_path") or "")
    map_key = str(map_row.get("node_key") or "")

    if repo_root is not None:
        disk_path = repo_root / map_file
        if disk_path.exists() and disk_path.is_file():
            walked = _walk_map_entries(disk_path, map_file)
            if walked is not None:
                return walked

    edges = store.get_edges(source=map_key, edge_type=EdgeType.INCLUDES)
    edges_sorted = sorted(edges, key=lambda e: (int(e.get("line") or 0), int(e.get("id") or 0)))
    entries: list[_MapTopicEntry] = []
    for edge in edges_sorted:
        meta = edge.get("metadata") or {}
        scope = str(meta.get("scope") or "").strip().lower()
        target = str(edge.get("target") or "")
        if scope == "external" or "://" in target:
            continue
        tgt_file = GraphStore._extract_file_path_from_key(target)
        if not tgt_file:
            continue
        entries.append(
            _MapTopicEntry(
                file_path=tgt_file,
                navtitle=str(meta.get("navtitle") or ""),
                chapter_title="",
                position_index=len(entries),
                raw_href=tgt_file,
            )
        )
    return entries


def _resolve_topic_record(
    store: GraphStore,
    file_path: str,
    product: str,
    version: str,
) -> dict[str, Any] | None:
    """Resolve the best matching topic record in GraphStore for file_path."""
    candidates = store.get_topics(file_path=file_path)
    if not candidates:
        return None
    for cand in candidates:
        if (
            str(cand.get("product") or "").strip().lower() == product.strip().lower()
            and _versions_match(str(cand.get("version") or ""), version)
        ):
            return cand
    for cand in candidates:
        if str(cand.get("product") or "").strip().lower() == product.strip().lower():
            return cand
    return candidates[0]


def _get_topic_entities_cached(
    store: GraphStore,
    topic_file: str,
    topic_record: dict[str, Any] | None,
    repo_root: Path | None,
    cache: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Load topic entities from disk (cached) or synthesize from GraphStore metadata."""
    norm_file = normalize_path(topic_file)
    if norm_file in cache:
        return cache[norm_file]

    if repo_root is not None:
        disk_path = repo_root / norm_file
        if disk_path.exists() and disk_path.is_file():
            entities = extract_topic_entities(disk_path)
            if entities.get("valid"):
                cache[norm_file] = entities
                return entities

    title = str((topic_record or {}).get("title") or "")
    topic_id = str((topic_record or {}).get("id") or "")
    keyrefs: list[str] = []
    if topic_record is not None:
        kr_edges = store.get_edges(source=topic_record["node_key"], edge_type=EdgeType.KEYREFS)
        keyrefs = _dedupe_preserve_order(
            [str(e.get("target") or "") for e in kr_edges],
            case_insensitive=False,
        )
    title_tokens = _tokenize(title, filter_stopwords=True)
    elem_ids = list(((topic_record or {}).get("metadata") or {}).get("element_ids") or [])
    conref_cands = [(eid, "p") for eid in elem_ids if eid != topic_id]

    synthesized: dict[str, Any] = {
        "valid": False,
        "error": "",
        "topic_id": topic_id,
        "title": title,
        "shortdesc": "",
        "body_text": "",
        "full_text": f"{title} {topic_id}".strip(),
        "commands": [],
        "command_tokens": [],
        "keyrefs": keyrefs,
        "title_tokens": title_tokens,
        "body_tokens": [],
        "tokens": title_tokens,
        "element_ids": elem_ids,
        "conref_candidates": conref_cands,
    }
    cache[norm_file] = synthesized
    return synthesized


def _score_topic_overlap(
    new_entities: dict[str, Any],
    cand_entities: dict[str, Any],
    entry: _MapTopicEntry,
    cand_title: str,
) -> _TopicScoreBreakdown:
    """Score shared commands, keyrefs, title/shortdesc tokens, and body tokens against a map topic."""
    new_cmds_lower = {c.lower(): c for c in new_entities.get("commands", [])}
    cand_cmds_lower = {c.lower(): c for c in cand_entities.get("commands", [])}
    shared_cmd_keys = sorted(set(new_cmds_lower) & set(cand_cmds_lower))
    shared_cmds = [new_cmds_lower[k] for k in shared_cmd_keys]

    new_cmd_tokens = set(new_entities.get("command_tokens", []))
    cand_cmd_tokens = set(cand_entities.get("command_tokens", []))
    exact_cmd_tok_covered = set(_tokenize(" ".join(shared_cmds), filter_stopwords=True))
    shared_cmd_tokens = sorted((new_cmd_tokens & cand_cmd_tokens) - exact_cmd_tok_covered)

    new_keyrefs = set(new_entities.get("keyrefs", []))
    cand_keyrefs = set(cand_entities.get("keyrefs", []))
    shared_keyrefs = sorted(new_keyrefs & cand_keyrefs)

    new_title_tokens = set(new_entities.get("title_tokens", []))
    cand_title_tokens = set(cand_entities.get("title_tokens", [])) | set(
        _tokenize(f"{entry.navtitle} {entry.chapter_title}", filter_stopwords=True)
    )
    shared_title_tokens = sorted(new_title_tokens & cand_title_tokens)

    new_body_tokens = set(new_entities.get("body_tokens", []))
    cand_body_tokens = set(cand_entities.get("body_tokens", []))
    shared_body_tokens = sorted(
        (new_body_tokens & cand_body_tokens) - set(shared_title_tokens) - set(shared_cmd_tokens)
    )

    score = (
        3.0 * len(shared_cmds)
        + 1.2 * len(shared_cmd_tokens)
        + 2.5 * len(shared_keyrefs)
        + 1.5 * len(shared_title_tokens)
        + 0.4 * min(len(shared_body_tokens), 10)
    )

    shared_entities = _dedupe_preserve_order(
        [*shared_cmds, *shared_cmd_tokens, *shared_keyrefs, *shared_title_tokens],
        case_insensitive=True,
    )
    return _TopicScoreBreakdown(
        entry=entry,
        title=cand_title or entry.navtitle,
        score=score,
        shared_entities=shared_entities,
    )


def _resolve_repo_input_path(repo_root: Path, raw_path: Path | str) -> Path:
    """Resolve a path relative to repo_root first, then CWD, preserving absolutes."""
    p = Path(raw_path)
    if p.is_absolute():
        return p.resolve()
    repo_candidate = (repo_root / p).resolve()
    if repo_candidate.exists():
        return repo_candidate
    cwd_candidate = p.resolve()
    if cwd_candidate.exists():
        return cwd_candidate
    return repo_candidate


def suggest_placement(
    store: GraphStore,
    new_topic_path: Path | str,
    repo_path: Path | str | None = None,
    *,
    duplicate_threshold: float = 0.85,
    top_k: int = 2,
) -> PlacementProposal:
    """Validate a new topic, block near-duplicates, match compatible maps, and rank top placement targets."""
    repo_root = Path(repo_path).resolve() if repo_path is not None else None

    if repo_root is not None:
        topic_path_obj = _resolve_repo_input_path(repo_root, new_topic_path)
    else:
        topic_path_obj = Path(new_topic_path)

    display_path = normalize_file_path(topic_path_obj, root_dir=repo_root)
    parsed, err = safe_parse_dita_file(topic_path_obj, root_dir=repo_root)
    if err is not None or parsed is None:
        return PlacementProposal(
            new_topic_path=display_path,
            status="invalid_xml",
            blocked=True,
            message=err.error if err is not None else f"Invalid XML in '{display_path}'.",
        )

    if not isinstance(parsed, ParsedTopic):
        return PlacementProposal(
            new_topic_path=parsed.file_path,
            status="invalid_xml",
            blocked=True,
            message=f"Expected a DITA topic file, got a map ({parsed.map_type}).",
        )

    product = parsed.product.strip()
    version = parsed.version.strip()
    audience = parsed.audience.strip()

    questions: list[str] = []
    if not product:
        questions.append("Which product does this topic belong to? (missing <prodname> or @product)")
    if not version:
        questions.append("Which version does this topic target? (missing <vrm version='...'/> or @version)")
    if not audience:
        questions.append("Who is the target audience for this topic? (missing <audience type='...'/> or @audience)")

    if questions:
        return PlacementProposal(
            new_topic_path=parsed.file_path,
            status="needs_clarification",
            blocked=False,
            questions=questions,
            product=product,
            version=version,
            audience=audience,
            suggestions=[],
            message="Missing required topic metadata (product, version, audience).",
        )

    new_entities = extract_topic_entities(topic_path_obj)
    new_full_text = new_entities.get("full_text") or f"{parsed.title} {parsed.id}".strip()
    new_title_id_text = f"{parsed.title} {parsed.id}".strip()

    # Step 3: Duplicate check against indexed topics
    all_topics = store.get_topics()
    entity_cache: dict[str, dict[str, Any]] = {}
    duplicate_matches: list[DuplicateMatch] = []
    norm_new_file = normalize_path(parsed.file_path)

    for cand in all_topics:
        cand_file = normalize_path(str(cand.get("file_path") or ""))
        if not cand_file or cand_file == norm_new_file:
            continue

        disk_available = False
        if repo_root is not None:
            cand_disk = repo_root / cand_file
            if cand_disk.exists() and cand_disk.is_file():
                disk_available = True

        cand_ent = _get_topic_entities_cached(store, cand_file, cand, repo_root, entity_cache)
        if disk_available and cand_ent.get("valid"):
            cand_text = str(cand_ent.get("full_text") or "")
            similarity = compute_text_similarity(new_full_text, cand_text)
        else:
            cand_text = f"{cand.get('title') or ''} {cand.get('id') or ''}".strip()
            similarity = compute_text_similarity(new_title_id_text, cand_text)

        if similarity > duplicate_threshold:
            rel_href = _compute_relative_href(parsed.file_path, cand_file)
            cand_title = str(cand.get("title") or cand_ent.get("title") or cand_file)
            cand_topic_id = str(cand.get("id") or cand_ent.get("topic_id") or "").strip()
            conref_cands: list[tuple[str, str]] = list(cand_ent.get("conref_candidates") or [])

            if cand_topic_id and conref_cands:
                el_id, el_tag = conref_cands[0]
                conref_target = f"{rel_href}#{cand_topic_id}/{el_id}"
                conref_tag = el_tag
            elif cand_topic_id:
                conref_target = f"{rel_href}#{cand_topic_id}"
                conref_tag = "p"
            else:
                conref_target = rel_href
                conref_tag = "p"

            duplicate_matches.append(
                DuplicateMatch(
                    node_key=str(cand["node_key"]),
                    file_path=cand_file,
                    title=cand_title,
                    similarity=similarity,
                    suggested_xref=f'<xref href="{rel_href}">{cand_title}</xref>',
                    suggested_conref=f'<{conref_tag} conref="{conref_target}"/>',
                )
            )

    if duplicate_matches:
        duplicate_matches.sort(key=lambda m: (-m.similarity, m.file_path, m.node_key))
        best = duplicate_matches[0]
        return PlacementProposal(
            new_topic_path=parsed.file_path,
            status="blocked_duplicate",
            blocked=True,
            product=product,
            version=version,
            audience=audience,
            duplicate_matches=duplicate_matches,
            suggestions=[],
            message=(
                f"Blocked: near-duplicate of '{best.file_path}' "
                f"(similarity={best.similarity:.2f} > {duplicate_threshold:.2f}). "
                f"Reuse via xref or conref instead."
            ),
        )

    # Step 4: Find compatible candidate maps
    all_maps = store.get_maps()
    known_products = {
        str(t.get("product") or "").strip() for t in all_topics if str(t.get("product") or "").strip()
    } | {
        str(m.get("product") or "").strip() for m in all_maps if str(m.get("product") or "").strip()
    }
    known_audiences = {
        str(t.get("audience") or "").strip().lower()
        for t in all_topics
        if str(t.get("audience") or "").strip()
    } | {
        str((m.get("metadata") or {}).get("audience") or "").strip().lower()
        for m in all_maps
        if str((m.get("metadata") or {}).get("audience") or "").strip()
    }

    new_keyrefs_set = set(new_entities.get("keyrefs", []))
    new_title_tokens_set = set(new_entities.get("title_tokens", []))
    suggestions: list[MapSuggestion] = []

    for map_row in all_maps:
        map_file = str(map_row.get("file_path") or "")
        map_key = str(map_row.get("node_key") or "")
        map_title = str(map_row.get("title") or "")

        entries = _build_map_entries(store, map_row, repo_root)
        included_topics: list[dict[str, Any]] = []
        entry_topic_records: list[tuple[_MapTopicEntry, dict[str, Any] | None]] = []
        for entry in entries:
            rec = _resolve_topic_record(store, entry.file_path, product, version)
            entry_topic_records.append((entry, rec))
            if rec is not None:
                included_topics.append(rec)

        if not _is_map_compatible(
            map_row,
            included_topics,
            req_product=product,
            req_version=version,
            req_audience=audience,
            known_products=known_products,
            known_audiences=known_audiences,
        ):
            continue

        # Step 5: Score map by shared entities (commands, keyrefs, titles)
        breakdowns: list[_TopicScoreBreakdown] = []
        map_shared_entities: list[str] = []

        for entry, rec in entry_topic_records:
            cand_ent = _get_topic_entities_cached(store, entry.file_path, rec, repo_root, entity_cache)
            cand_title = str((rec or {}).get("title") or cand_ent.get("title") or entry.navtitle)
            bd = _score_topic_overlap(new_entities, cand_ent, entry, cand_title)
            breakdowns.append(bd)
            map_shared_entities.extend(bd.shared_entities)

        # Map-defined keydefs matching new topic's keyrefs
        map_keys = {
            str(k.get("key_name") or "").strip()
            for k in store.get_keys()
            if str(k.get("map_node_key") or "") == map_key
        }
        shared_map_keydefs = sorted(new_keyrefs_set & map_keys)
        map_shared_entities.extend(shared_map_keydefs)

        # Map title token overlap
        map_title_tokens = set(_tokenize(map_title, filter_stopwords=True))
        shared_map_title_tokens = sorted(new_title_tokens_set & map_title_tokens)
        map_shared_entities.extend(shared_map_title_tokens)

        best_bd: _TopicScoreBreakdown | None = None
        if breakdowns:
            best_bd = max(breakdowns, key=lambda b: (b.score, -b.entry.position_index))

        best_topic_score = best_bd.score if best_bd is not None else 0.0
        other_scores_sum = (
            sum(b.score for b in breakdowns if b is not best_bd)
            if best_bd is not None
            else 0.0
        )
        map_bonus = 2.0 * len(shared_map_keydefs) + 1.5 * len(shared_map_title_tokens)
        total_score = round(best_topic_score + 0.35 * other_scores_sum + map_bonus, 4)

        confidence = (
            round(min(1.0, max(0.0, 1.0 - math.exp(-total_score / 6.0))), 4)
            if total_score > 0.0
            else 0.0
        )

        unique_shared = _dedupe_preserve_order(map_shared_entities, case_insensitive=True)
        insert_after_file = best_bd.entry.file_path if best_bd is not None else ""
        insert_after_title = best_bd.title if best_bd is not None else ""
        insert_position_index = (best_bd.entry.position_index + 1) if best_bd is not None else 0
        chapter_title = best_bd.entry.chapter_title if best_bd is not None else ""

        reason_parts = [f"Compatible with ({product}, {version}, {audience})"]
        if unique_shared:
            reason_parts.append(f"shared entities: {', '.join(unique_shared[:8])}")
        if insert_after_file:
            loc = f"'{insert_after_title or insert_after_file}'"
            if chapter_title:
                loc += f" in chapter '{chapter_title}'"
            reason_parts.append(f"best neighbor: {loc}")

        suggestions.append(
            MapSuggestion(
                map_file_path=map_file,
                map_node_key=map_key,
                map_title=map_title,
                score=total_score,
                confidence=confidence,
                insert_after_file=insert_after_file,
                insert_after_title=insert_after_title,
                insert_position_index=insert_position_index,
                chapter_title=chapter_title,
                shared_entities=unique_shared,
                reason="; ".join(reason_parts),
            )
        )

    suggestions.sort(key=lambda s: (-s.score, -s.confidence, s.map_file_path))
    top_suggestions = suggestions[: max(0, top_k)]

    msg = (
        f"Found {len(top_suggestions)} placement suggestion(s) for '{parsed.file_path}'."
        if top_suggestions
        else f"No compatible DITA maps found for ({product}, {version}, {audience})."
    )
    return PlacementProposal(
        new_topic_path=parsed.file_path,
        status="proposed",
        blocked=False,
        product=product,
        version=version,
        audience=audience,
        suggestions=top_suggestions,
        message=msg,
    )


def insert_topicref(
    repo_path: Path | str,
    new_topic_path: Path | str,
    map_path: Path | str,
    *,
    insert_after: str | None = None,
    approved: bool = False,
) -> InsertResult:
    """Insert a <topicref> for new_topic_path into map_path after insert_after, requiring human approval."""
    if not approved:
        raise ApprovalRequiredError(
            "Human approval required before inserting topicref into map."
        )

    repo_root = Path(repo_path).resolve()
    map_disk = _resolve_repo_input_path(repo_root, map_path)
    topic_disk = _resolve_repo_input_path(repo_root, new_topic_path)

    try:
        map_rel = map_disk.relative_to(repo_root)
    except ValueError as exc:
        raise ValueError(
            f"Map path '{map_path}' must reside inside repo_path '{repo_root}'."
        ) from exc

    try:
        topic_rel = topic_disk.relative_to(repo_root)
    except ValueError as exc:
        raise ValueError(
            f"Topic path '{new_topic_path}' must reside inside repo_path '{repo_root}'."
        ) from exc

    norm_map_path = normalize_path(map_rel.as_posix())
    norm_topic_path = normalize_path(topic_rel.as_posix())

    if not map_disk.exists():
        raise FileNotFoundError(f"DITA map file not found: '{map_disk}'")
    if not topic_disk.exists():
        raise FileNotFoundError(f"DITA topic file not found: '{topic_disk}'")

    tree, _ = _safe_parse_xml(map_disk)
    if tree is None:
        raise ValueError(f"Failed to parse DITA map XML: '{map_disk}'")

    root = tree.getroot()
    ns = _element_ns(root)

    map_parent_rel = map_rel.parent.as_posix()
    rel_href = posixpath.relpath(
        topic_rel.as_posix(),
        start="." if map_parent_rel in ("", ".") else map_parent_rel,
    )

    # Check if topicref with this href already exists anywhere in the map
    for el in root.iter():
        if not isinstance(el.tag, str) or _localname(el) not in TOPICREF_TAGS:
            continue
        existing_href = (el.attrib.get("href") or "").strip().replace("\\", "/")
        if not existing_href:
            continue
        existing_file = existing_href.split("#", 1)[0]
        resolved_existing = _resolve_target_path(norm_map_path, existing_file)
        if existing_file == rel_href or resolved_existing == norm_topic_path:
            return InsertResult(
                map_file_path=norm_map_path,
                topic_file_path=norm_topic_path,
                insert_after_file=insert_after or "",
                approved=True,
                inserted=False,
                message=f"Topicref href '{rel_href}' already exists in '{norm_map_path}'.",
            )

    new_el = etree.Element(_make_tag("topicref", ns))
    new_el.set("href", rel_href)

    target_el: etree._Element | None = None
    if insert_after:
        norm_after = normalize_path(insert_after.split("#", 1)[0])
        resolved_after = _resolve_target_path(norm_map_path, norm_after)
        for el in root.iter():
            if not isinstance(el.tag, str) or _localname(el) not in TOPICREF_TAGS:
                continue
            el_href = (el.attrib.get("href") or "").strip().replace("\\", "/")
            if not el_href:
                continue
            el_file = el_href.split("#", 1)[0]
            resolved_el = _resolve_target_path(norm_map_path, el_file)
            if (
                el_file == norm_after
                or resolved_el == norm_after
                or resolved_el == resolved_after
                or ("/" not in norm_after and posixpath.basename(el_file) == norm_after)
            ):
                target_el = el
                break

    if target_el is not None:
        target_tag = _localname(target_el)
        if target_tag in ("chapter", "appendix", "part") and _localname(root) == "bookmap":
            _insert_indented(target_el, new_el, index=None)
        else:
            parent = target_el.getparent()
            if parent is not None:
                idx = list(parent).index(target_el) + 1
                _insert_indented(parent, new_el, index=idx)
            else:
                _insert_indented(root, new_el, index=None)
    else:
        _insert_indented(root, new_el, index=None)

    map_disk.write_bytes(_serialize_xml(tree))

    return InsertResult(
        map_file_path=norm_map_path,
        topic_file_path=norm_topic_path,
        insert_after_file=insert_after or "",
        approved=True,
        inserted=True,
        message=f"Inserted <topicref href=\"{rel_href}\"/> into '{norm_map_path}'.",
    )


def find_orphans(
    store: GraphStore,
    *,
    include_archived_maps: bool = True,
) -> list[OrphanTopic]:
    """Return all topics not referenced by any INCLUDES edge from any (considered) map."""
    all_maps = store.get_maps()
    considered_map_keys: set[str] = set()
    considered_map_files: set[str] = set()

    for m in all_maps:
        m_file = normalize_path(str(m.get("file_path") or ""))
        if not include_archived_maps and _is_archive_map(m_file):
            continue
        considered_map_keys.add(str(m["node_key"]))
        considered_map_files.add(m_file)

    included_keys: set[str] = set()
    included_files: set[str] = set()

    for edge in store.get_edges(edge_type=EdgeType.INCLUDES):
        if not include_archived_maps:
            src_key = str(edge.get("source") or "")
            src_file = normalize_path(
                str(edge.get("source_file") or "")
                or GraphStore._extract_file_path_from_key(src_key)
            )
            if _is_archive_map(src_file):
                continue
            if (
                considered_map_keys
                and src_key not in considered_map_keys
                and src_file not in considered_map_files
            ):
                continue

        target = str(edge.get("target") or "")
        if target:
            included_keys.add(target)
        tgt_file = GraphStore._extract_file_path_from_key(target)
        if tgt_file:
            included_files.add(tgt_file)

    orphans_by_key: dict[str, OrphanTopic] = {}
    for topic in store.get_topics():
        nk = str(topic["node_key"])
        fp = normalize_path(str(topic.get("file_path") or ""))
        if nk in included_keys or fp in included_files:
            continue
        if nk not in orphans_by_key:
            orphans_by_key[nk] = OrphanTopic(
                node_key=nk,
                file_path=fp,
                id=str(topic.get("id") or ""),
                title=str(topic.get("title") or ""),
                product=str(topic.get("product") or ""),
                version=str(topic.get("version") or ""),
                audience=str(topic.get("audience") or ""),
                status=str(topic.get("status") or ""),
            )

    return sorted(orphans_by_key.values(), key=lambda o: (o.file_path, o.node_key))
