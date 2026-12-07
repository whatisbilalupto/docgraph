"""BFS transitive impact analysis, XML context inspection, and classification engine."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import posixpath
import re
from typing import Any

from lxml import etree

from docgraph.graph.models import EdgeType, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.impact.models import (
    ImpactClassification,
    ImpactedKeydef,
    ImpactedTopic,
    ImpactReport,
)
from docgraph.intent.models import ChangeIntent, ChangeType

_ERROR_CONTAINER_TAGS: frozenset[str] = frozenset({"msgblock", "msgph", "systemoutput"})
_CODE_ERROR_TAGS: frozenset[str] = frozenset({"codeblock", "codeph"})
_TROUBLE_TAGS: frozenset[str] = frozenset({"condition", "cause", "remedy", "troubleSolution"})
_CODE_VAR_CONTAINER_TAGS: frozenset[str] = frozenset(
    {"codeblock", "pre", "varname", "parmname", "apiname", "synph"}
)
_SKIP_BODY_TAGS: frozenset[str] = frozenset({"prolog", "titlealts"})

_ERROR_INDICATOR_RE = re.compile(
    r"(?:Error\s*:|\bERR_[A-Z0-9_]*|\bException\b|\bfailed\b|\bdeprecated\b)",
    re.IGNORECASE,
)
_STRICT_ERROR_INDICATOR_RE = re.compile(
    r"(?:Error\s*:|\bERR_[A-Z0-9_]*|\bException\b|\bfailed\b)",
    re.IGNORECASE,
)


@dataclass
class _XmlInspection:
    """Results of safely inspecting a DITA topic XML file on disk."""

    parsed_ok: bool = True
    parse_error: str = ""
    has_normal_match: bool = False
    has_error_match: bool = False
    has_code_variable_match: bool = False
    has_screenshot_match: bool = False
    screenshot_matches: list[dict[str, Any]] = field(default_factory=list)
    error_contexts: list[str] = field(default_factory=list)
    conrefs: list[str] = field(default_factory=list)


@dataclass
class _TraversalState:
    """Graph traversal state accumulated for an impacted topic node."""

    topic: dict[str, Any]
    hop_distance: int
    via: str
    edge_chain: list[str] = field(default_factory=list)
    via_types: set[str] = field(default_factory=set)
    expanded_keys: set[str] = field(default_factory=set)
    is_seed: bool = False
    xref_targets_deprecated_seed: bool = False
    uses_deprecated_keyref: bool = False
    has_outgoing_conref_to_impacted: bool = False
    has_incoming_conref: bool = False
    details: dict[str, Any] = field(default_factory=dict)


def _make_secure_parser() -> etree.XMLParser:
    """Create a hardened lxml XMLParser blocking external entities and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
    )


def _localname(element: etree._Element) -> str:
    """Return the local tag name without any XML namespace prefix."""
    return etree.QName(element.tag).localname


def _element_text(element: etree._Element | None) -> str:
    """Extract normalized full text content from an element and its descendants."""
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _direct_text(element: etree._Element) -> str:
    """Return text belonging directly to element (its .text and immediate children's .tail)."""
    parts: list[str] = []
    if element.text:
        parts.append(element.text)
    for child in element:
        if child.tail:
            parts.append(child.tail)
    return " ".join(" ".join(parts).split())


def _norm_eq(a: str, b: str) -> bool:
    """Case-insensitive stripped string equality."""
    return a.strip().lower() == b.strip().lower()


def _matches_product(node_product: str, intent_product: str, *, allow_empty: bool = False) -> bool:
    """Return True if a node's product matches the intent product."""
    np = node_product.strip()
    if not np:
        return allow_empty
    return _norm_eq(np, intent_product)


def _matches_product_version(node: dict[str, Any], product: str, version: str) -> bool:
    """Return True if a topic or map record matches both product and version."""
    return _norm_eq(str(node.get("product") or ""), product) and _norm_eq(
        str(node.get("version") or ""), version
    )


def _matches_target_filters(topic: dict[str, Any], target_topics: list[str]) -> bool:
    """Return True if topic matches any entry in intent.target_topics."""
    if not target_topics:
        return True
    node_key = str(topic.get("node_key") or "")
    file_path = normalize_path(str(topic.get("file_path") or ""))
    topic_id = str(topic.get("id") or "").strip()
    basename = posixpath.basename(file_path)

    for raw_target in target_topics:
        target = raw_target.strip()
        if not target:
            continue
        if target == node_key:
            return True
        if topic_id and target == topic_id:
            return True
        norm_target = normalize_path(target)
        if norm_target == file_path:
            return True
        if "/" not in norm_target and norm_target == basename:
            return True
    return False


def _search_needles_for_intent(intent: ChangeIntent) -> list[str]:
    """Return text search needles relevant to the intent's change type."""
    needles: list[str] = []
    if intent.type == ChangeType.COMMAND_CHANGE and intent.old_command:
        needles.append(intent.old_command.strip())
    elif intent.type == ChangeType.TERMINOLOGY_CHANGE and intent.old_term:
        needles.append(intent.old_term.strip())
    elif intent.type == ChangeType.PRODUCT_RENAME and intent.product:
        needles.append(intent.product.strip())
    elif intent.type == ChangeType.VERSION_BUMP and intent.version:
        needles.append(intent.version.strip())
    return [n for n in needles if n]


def _text_matches_any(text: str, needles: list[str]) -> bool:
    """Return True if text contains any needle (case-insensitive)."""
    if not text or not needles:
        return False
    lowered = text.lower()
    return any(n.lower() in lowered for n in needles)


def _build_command_pattern(old_command: str) -> re.Pattern[str]:
    """Compile a case-insensitive boundary-aware regex for a CLI command or flag."""
    cmd = old_command.strip()
    prefix = r"(?<![A-Za-z0-9_-])" if cmd and (cmd[0].isalnum() or cmd[0] in "_-") else ""
    suffix = r"(?![A-Za-z0-9_-])" if cmd and (cmd[-1].isalnum() or cmd[-1] in "_-") else ""
    return re.compile(f"{prefix}{re.escape(cmd)}{suffix}", re.IGNORECASE)


def _is_variable_identifier_at(text: str, start: int, end: int, term: str) -> bool:
    """Return True if text[start:end] sits inside a code variable identifier (foo_bar, $foo, FOO_BAR, --foo)."""
    left = start
    while left > 0 and (text[left - 1].isalnum() or text[left - 1] in "_$-"):
        left -= 1
    right = end
    while right < len(text) and (text[right].isalnum() or text[right] in "_-"):
        right += 1

    token = text[left:right]
    if left >= 2 and text[left - 2 : left] == "${":
        return True
    if token.startswith("$") or token.startswith("-"):
        return True
    if "_" in token:
        return True
    if token.isupper() and not term.isupper() and len(token) >= 2:
        return True
    if left < start or right > end:
        if "-" in token:
            return True
        if any(c.isupper() for c in token[1:]) or any(c.isdigit() for c in token):
            return True
    return False


def _inspect_terminology_text(
    text: str,
    old_term: str,
    *,
    in_codeph: bool = False,
) -> tuple[bool, bool]:
    """Inspect text for a terminology term, returning (has_normal_match, has_code_var_match)."""
    if not text or not old_term:
        return (False, False)
    pattern = re.compile(re.escape(old_term), re.IGNORECASE)
    has_normal = False
    has_code_var = False
    for match in pattern.finditer(text):
        start, end = match.span()
        left = start
        while left > 0 and (text[left - 1].isalnum() or text[left - 1] in "_$-"):
            left -= 1
        right = end
        while right < len(text) and (text[right].isalnum() or text[right] in "_-"):
            right += 1

        if in_codeph:
            if _is_variable_identifier_at(text, start, end, old_term):
                has_code_var = True
            elif left == start and right == end:
                has_normal = True
        else:
            if left == start and right == end:
                has_normal = True
    return (has_normal, has_code_var)


def _text_matches_intent(text: str, intent: ChangeIntent, needles: list[str]) -> bool:
    """Return True if text matches the intent's normal search criteria."""
    if not text or not needles:
        return False
    if intent.type == ChangeType.COMMAND_CHANGE and intent.old_command:
        return bool(_build_command_pattern(intent.old_command).search(text))
    if intent.type == ChangeType.TERMINOLOGY_CHANGE and intent.old_term:
        has_normal, _ = _inspect_terminology_text(text, intent.old_term.strip(), in_codeph=False)
        return has_normal
    return _text_matches_any(text, needles)


def _replace_text_for_intent(text: str, intent: ChangeIntent) -> str:
    """Safely replace old_command/old_term in text according to intent type rules."""
    if not text:
        return text
    if intent.type == ChangeType.COMMAND_CHANGE:
        old_cmd = (intent.old_command or "").strip()
        new_cmd = (intent.new_command or "").strip()
        if not old_cmd:
            return text
        return _build_command_pattern(old_cmd).sub(lambda _: new_cmd, text)

    if intent.type == ChangeType.TERMINOLOGY_CHANGE:
        old_term = (intent.old_term or "").strip()
        new_term = (intent.new_term or "").strip()
        if not old_term:
            return text
        pattern = re.compile(re.escape(old_term), re.IGNORECASE)

        def _repl(match: re.Match[str]) -> str:
            start, end = match.span()
            left = start
            while left > 0 and (text[left - 1].isalnum() or text[left - 1] in "_$-"):
                left -= 1
            right = end
            while right < len(text) and (text[right].isalnum() or text[right] in "_-"):
                right += 1
            if left != start or right != end:
                return match.group(0)
            if _is_variable_identifier_at(text, start, end, old_term):
                return match.group(0)
            matched = match.group(0)
            if matched == old_term:
                return new_term
            if old_term.islower() and new_term.islower() and matched[:1].isupper() and matched[1:].islower():
                return new_term[:1].upper() + new_term[1:]
            return new_term

        return pattern.sub(_repl, text)

    return text


def _replace_keydef_text(
    text: str,
    intent: ChangeIntent,
    *,
    allow_slug_fallback: bool = False,
) -> str:
    """Compute replacement text for a <keydef> value or href."""
    replaced = _replace_text_for_intent(text, intent)
    if replaced != text:
        return replaced
    if not allow_slug_fallback:
        return text
    # Fallback substring replacement only for href slugs like "cloudcore-guide.dita"
    if intent.type == ChangeType.COMMAND_CHANGE and intent.old_command:
        old_val = intent.old_command.strip()
        new_val = (intent.new_command or "").strip()
        if old_val:
            return re.sub(re.escape(old_val), lambda _: new_val, text, flags=re.IGNORECASE)
    elif intent.type == ChangeType.TERMINOLOGY_CHANGE and intent.old_term:
        old_val = intent.old_term.strip()
        new_val = (intent.new_term or "").strip()
        if old_val:
            return re.sub(re.escape(old_val), lambda _: new_val, text, flags=re.IGNORECASE)
    return text


def _match_screenshot_alt(
    alt_text: str,
    intent: ChangeIntent,
    seed_tokens: set[str],
) -> list[str]:
    """Return matched indicators if an <image> alt text references the affected change."""
    cleaned = alt_text.strip()
    if not cleaned:
        return []
    lowered = cleaned.lower()
    matched: list[str] = []

    if intent.old_command and intent.old_command.strip().lower() in lowered:
        matched.append(intent.old_command.strip())
    if intent.old_term and intent.old_term.strip().lower() in lowered:
        matched.append(intent.old_term.strip())
    if intent.version:
        ver_pattern = re.compile(
            rf"(?<![0-9.])v?{re.escape(intent.version.strip())}(?![0-9])",
            re.IGNORECASE,
        )
        if ver_pattern.search(cleaned):
            matched.append(intent.version.strip())
    if intent.type == ChangeType.PRODUCT_RENAME and intent.product.strip().lower() in lowered:
        matched.append(intent.product.strip())

    for tok in sorted(seed_tokens):
        if len(tok) >= 3 and tok.lower() in lowered and tok not in matched:
            matched.append(tok)

    return matched


def _is_error_element(
    element: etree._Element,
    intent_type: ChangeType,
    *,
    in_troubleshooting: bool = False,
) -> bool:
    """Return True if element represents an error-example container or error message context."""
    tag = _localname(element)
    if tag in _ERROR_CONTAINER_TAGS:
        return True
    if in_troubleshooting and tag in (_TROUBLE_TAGS | {"troublebody", "codeph", "codeblock"}):
        return True
    if tag in _CODE_ERROR_TAGS:
        return bool(_ERROR_INDICATOR_RE.search(_element_text(element)))
    if tag in _TROUBLE_TAGS:
        if intent_type in (ChangeType.COMMAND_CHANGE, ChangeType.TERMINOLOGY_CHANGE):
            return True
        return bool(_ERROR_INDICATOR_RE.search(_element_text(element)))
    if tag == "p":
        direct = _direct_text(element)
        pattern = (
            _STRICT_ERROR_INDICATOR_RE
            if intent_type == ChangeType.DEPRECATE
            else _ERROR_INDICATOR_RE
        )
        return bool(pattern.search(direct))
    return False


def _has_error_descendant(
    element: etree._Element,
    intent_type: ChangeType,
    *,
    in_troubleshooting: bool = False,
) -> bool:
    """Return True if any descendant element is an error-example or protected context element."""
    for child in element:
        if not isinstance(child.tag, str):
            continue
        child_tag = _localname(child)
        if child_tag == "image":
            return True
        if (child.attrib.get("conref") or "").strip():
            return True
        if intent_type == ChangeType.TERMINOLOGY_CHANGE and (
            child_tag in _CODE_VAR_CONTAINER_TAGS or child_tag == "codeph"
        ):
            return True
        if _is_error_element(child, intent_type, in_troubleshooting=in_troubleshooting) or _has_error_descendant(
            child, intent_type, in_troubleshooting=in_troubleshooting
        ):
            return True
    return False


def _has_conref_or_image_descendant(element: etree._Element) -> bool:
    """Return True if any descendant element is an <image> or carries @conref."""
    for child in element.iter():
        if child is element or not isinstance(child.tag, str):
            continue
        if _localname(child) == "image" or (child.attrib.get("conref") or "").strip():
            return True
    return False


class ImpactEngine:
    """Analyzes documentation change impacts over a DocGraph GraphStore."""

    def __init__(
        self,
        store: GraphStore,
        repo_path: Path | str | None = None,
    ) -> None:
        self.store = store
        self.repo_path: Path | None = (
            Path(repo_path).resolve() if repo_path is not None else None
        )

    def _inspect_topic_xml(
        self,
        file_path: str,
        intent: ChangeIntent,
        seed_tokens: set[str],
    ) -> _XmlInspection | None:
        """Safely inspect topic XML on disk for error examples, screenshots, and matches."""
        if self.repo_path is None:
            return None
        full_path = self.repo_path / file_path
        if not full_path.exists() or not full_path.is_file():
            return None

        inspection = _XmlInspection()
        try:
            tree = etree.parse(str(full_path), _make_secure_parser())
            root = tree.getroot()
        except (etree.XMLSyntaxError, OSError, ValueError) as exc:
            inspection.parsed_ok = False
            inspection.parse_error = str(exc)
            return inspection

        if root is None or not isinstance(root.tag, str):
            inspection.parsed_ok = False
            inspection.parse_error = "Missing XML root element"
            return inspection

        needles = _search_needles_for_intent(intent)
        in_troubleshooting = _localname(root) == "troubleshooting"

        def walk(
            el: etree._Element,
            in_error_context: bool,
            in_code_var_context: bool,
        ) -> None:
            if not isinstance(el.tag, str):
                return
            tag = _localname(el)
            if tag in _SKIP_BODY_TAGS:
                return

            conref_attr = (el.attrib.get("conref") or "").strip()
            if conref_attr:
                inspection.conrefs.append(conref_attr)

            if tag == "image":
                alt_parts: list[str] = []
                attr_alt = (el.attrib.get("alt") or "").strip()
                if attr_alt:
                    alt_parts.append(attr_alt)
                for child in el:
                    if isinstance(child.tag, str) and _localname(child) == "alt":
                        child_alt = _element_text(child)
                        if child_alt:
                            alt_parts.append(child_alt)
                combined_alt = " ".join(alt_parts).strip()
                matched = _match_screenshot_alt(combined_alt, intent, seed_tokens)
                if matched:
                    inspection.has_screenshot_match = True
                    inspection.screenshot_matches.append(
                        {
                            "href": (el.attrib.get("href") or "").strip(),
                            "alt": combined_alt,
                            "matched": matched,
                            "line": el.sourceline or 0,
                        }
                    )
                return

            el_is_error = in_error_context or _is_error_element(
                el, intent.type, in_troubleshooting=in_troubleshooting
            )
            if el_is_error:
                has_protected_child = _has_conref_or_image_descendant(el)
                if not has_protected_child:
                    if needles and _text_matches_any(_element_text(el), needles):
                        inspection.has_error_match = True
                        snippet = _element_text(el)[:200]
                        if snippet and snippet not in inspection.error_contexts:
                            inspection.error_contexts.append(snippet)
                        return
                    if intent.type == ChangeType.DEPRECATE:
                        el_txt = _element_text(el)
                        if _STRICT_ERROR_INDICATOR_RE.search(el_txt):
                            inspection.has_error_match = True
                            snippet = el_txt[:200]
                            if snippet and snippet not in inspection.error_contexts:
                                inspection.error_contexts.append(snippet)
                            return
                else:
                    direct = _direct_text(el)
                    if needles and _text_matches_any(direct, needles):
                        inspection.has_error_match = True
                        snippet = direct[:200]
                        if snippet and snippet not in inspection.error_contexts:
                            inspection.error_contexts.append(snippet)
                    elif intent.type == ChangeType.DEPRECATE and _STRICT_ERROR_INDICATOR_RE.search(direct):
                        inspection.has_error_match = True
                        snippet = direct[:200]
                        if snippet and snippet not in inspection.error_contexts:
                            inspection.error_contexts.append(snippet)
                for child in el:
                    walk(child, True, in_code_var_context)
                return

            # Terminology code-block / variable identifier protection
            if intent.type == ChangeType.TERMINOLOGY_CHANGE:
                el_is_code_var = in_code_var_context or (tag in _CODE_VAR_CONTAINER_TAGS)
                if el_is_code_var:
                    if needles and not _has_conref_or_image_descendant(el):
                        if _text_matches_any(_element_text(el), needles):
                            inspection.has_code_variable_match = True
                        return
                    if needles and _text_matches_any(_direct_text(el), needles):
                        inspection.has_code_variable_match = True
                    for child in el:
                        walk(child, el_is_error, True)
                    return

                if tag == "codeph" and intent.old_term:
                    direct = _direct_text(el)
                    found_norm, found_var = _inspect_terminology_text(
                        direct, intent.old_term.strip(), in_codeph=True
                    )
                    if found_norm:
                        inspection.has_normal_match = True
                    if found_var:
                        inspection.has_code_variable_match = True
                    for child in el:
                        walk(child, el_is_error, False)
                    return

            if (
                not el_is_error
                and needles
                and not _has_error_descendant(el, intent.type, in_troubleshooting=in_troubleshooting)
            ):
                if _text_matches_intent(_element_text(el), intent, needles):
                    inspection.has_normal_match = True
                    return

            if not el_is_error and needles:
                direct = _direct_text(el)
                if _text_matches_intent(direct, intent, needles):
                    inspection.has_normal_match = True

            for child in el:
                walk(child, el_is_error, in_code_var_context)

        walk(root, in_troubleshooting, False)
        return inspection

    def _resolve_target_topics(
        self,
        target_key_or_path: str,
        intent: ChangeIntent,
    ) -> list[dict[str, Any]]:
        """Resolve an edge target node_key or file_path to indexed topic records."""
        if not target_key_or_path or "://" in target_key_or_path:
            return []
        exact = self.store.get_topic(target_key_or_path)
        if exact is not None:
            return [exact]

        fp = GraphStore._extract_file_path_from_key(target_key_or_path)
        if not fp:
            return []
        candidates = self.store.get_topics(file_path=fp)
        matching = [
            t
            for t in candidates
            if _matches_product(str(t.get("product") or ""), intent.product, allow_empty=True)
        ]
        return matching

    def _collect_map_included_topics(
        self,
        intent: ChangeIntent,
    ) -> list[dict[str, Any]]:
        """Find topics included by maps matching (intent.product, intent.version)."""
        matching_maps = [
            m
            for m in self.store.get_maps()
            if _matches_product_version(m, intent.product, intent.version)
        ]
        visited_maps: set[str] = {str(m["node_key"]) for m in matching_maps}
        map_queue: deque[str] = deque(visited_maps)
        collected: dict[str, dict[str, Any]] = {}

        while map_queue:
            map_key = map_queue.popleft()
            for edge in self.store.get_edges(source=map_key, edge_type=EdgeType.INCLUDES):
                target = str(edge["target"])
                if "://" in target:
                    continue
                target_map = self.store.get_map(target)
                if target_map is not None and target not in visited_maps:
                    visited_maps.add(target)
                    map_queue.append(target)
                    continue
                for topic in self._resolve_target_topics(target, intent):
                    collected[str(topic["node_key"])] = topic

        return list(collected.values())

    def _get_shared_versions(
        self,
        file_path: str,
        intent: ChangeIntent,
        all_includes_edges: list[dict[str, Any]],
        maps_by_key: dict[str, dict[str, Any]],
    ) -> list[str]:
        """Determine all distinct product versions referencing file_path."""
        versions: set[str] = set()
        for topic in self.store.get_topics(file_path=file_path):
            if not _matches_product(
                str(topic.get("product") or ""), intent.product, allow_empty=True
            ):
                continue
            ver = str(topic.get("version") or "").strip()
            if ver:
                versions.add(ver)

        for edge in all_includes_edges:
            target = str(edge.get("target") or "")
            if GraphStore._extract_file_path_from_key(target) != file_path:
                continue
            src_map = maps_by_key.get(str(edge.get("source") or ""))
            if src_map is None:
                continue
            if not _matches_product(
                str(src_map.get("product") or ""), intent.product, allow_empty=True
            ):
                continue
            map_ver = str(src_map.get("version") or "").strip()
            if map_ver:
                versions.add(map_ver)

        return sorted(versions)

    def _resolve_keydefs(
        self,
        key_name: str,
        intent: ChangeIntent,
        source_product: str = "",
        source_version: str = "",
    ) -> list[dict[str, Any]]:
        """Resolve key_name to matching key definitions, preferring intent/source scope."""
        base_key = key_name.split("/", 1)[0].strip()
        if not base_key:
            return []
        all_keys = self.store.get_keys(key_name=base_key)
        if not all_keys:
            return []

        scoped = [
            k
            for k in all_keys
            if _matches_product(str(k.get("product") or ""), intent.product, allow_empty=False)
            and _norm_eq(str(k.get("version") or ""), intent.version)
        ]
        if scoped:
            return scoped

        if source_product and source_version:
            src_scoped = [
                k
                for k in all_keys
                if _norm_eq(str(k.get("product") or ""), source_product)
                and _norm_eq(str(k.get("version") or ""), source_version)
            ]
            if src_scoped:
                return src_scoped

        product_scoped = [
            k
            for k in all_keys
            if _matches_product(str(k.get("product") or ""), intent.product, allow_empty=True)
        ]
        return product_scoped

    def _record_excluded(
        self,
        excluded_map: dict[str, dict[str, Any]],
        topic: dict[str, Any],
    ) -> None:
        """Record an excluded changelog/release-notes topic once."""
        node_key = str(topic["node_key"])
        if node_key not in excluded_map:
            excluded_map[node_key] = {
                "node_key": node_key,
                "file_path": str(topic.get("file_path") or ""),
                "id": str(topic.get("id") or ""),
                "title": str(topic.get("title") or ""),
                "product": str(topic.get("product") or ""),
                "version": str(topic.get("version") or ""),
                "reason": "Excluded by changelog/exclude_patterns rule",
            }

    def _is_excluded(self, topic: dict[str, Any], intent: ChangeIntent) -> bool:
        """Check whether topic is excluded by intent changelog or pattern rules."""
        return intent.is_topic_excluded(
            file_path=str(topic.get("file_path") or ""),
            title=str(topic.get("title") or ""),
            topic_id=str(topic.get("id") or ""),
            status=str(topic.get("status") or ""),
        )

    def _record_key_expansion(
        self,
        expansions_map: dict[tuple[str, str, str, str], dict[str, Any]],
        *,
        key_def: dict[str, Any],
        target_file_path: str,
        target_node_key: str,
        source_node_key: str,
    ) -> None:
        """Record a deduplicated keyref expansion entry."""
        key_name = str(key_def.get("key_name") or "")
        map_node_key = str(key_def.get("map_node_key") or "")
        dedup_key = (key_name, map_node_key, target_node_key, source_node_key)
        if dedup_key not in expansions_map:
            expansions_map[dedup_key] = {
                "key_name": key_name,
                "map_node_key": map_node_key,
                "map_file_path": GraphStore._extract_file_path_from_key(map_node_key),
                "href": str(key_def.get("href") or ""),
                "value": str(key_def.get("value") or ""),
                "target_file_path": target_file_path,
                "target_node_key": target_node_key,
                "source_node_key": source_node_key,
                "product": str(key_def.get("product") or ""),
                "version": str(key_def.get("version") or ""),
            }

    def analyze(self, intent: ChangeIntent) -> ImpactReport:
        """Run full impact analysis for intent and return a structured ImpactReport."""
        all_topics = self.store.get_topics()
        topics_by_key = {str(t["node_key"]): t for t in all_topics}
        all_maps = self.store.get_maps()
        maps_by_key = {str(m["node_key"]): m for m in all_maps}

        all_edges = self.store.get_edges()
        includes_edges = [e for e in all_edges if e["edge_type"] == EdgeType.INCLUDES.value]
        conref_edges = [e for e in all_edges if e["edge_type"] == EdgeType.CONREFS.value]
        xref_edges = [e for e in all_edges if e["edge_type"] == EdgeType.XREFS.value]
        keyref_edges = [e for e in all_edges if e["edge_type"] == EdgeType.KEYREFS.value]

        excluded_map: dict[str, dict[str, Any]] = {}
        expansions_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        impacted_keydefs_map: dict[tuple[str, str], ImpactedKeydef] = {}
        states: dict[str, _TraversalState] = {}
        inspections: dict[str, _XmlInspection | None] = {}

        # 1. Candidate seeds from direct (product, version) topics and matching maps
        candidate_topics: dict[str, dict[str, Any]] = {}
        for t in all_topics:
            if _matches_product_version(t, intent.product, intent.version):
                candidate_topics[str(t["node_key"])] = t
        for t in self._collect_map_included_topics(intent):
            candidate_topics.setdefault(str(t["node_key"]), t)

        seed_tokens: set[str] = set()
        for raw_tgt in intent.target_topics:
            stem = Path(raw_tgt.strip()).stem
            if stem:
                seed_tokens.add(stem)

        filtered_candidates: list[dict[str, Any]] = []
        for t in candidate_topics.values():
            if not _matches_target_filters(t, intent.target_topics):
                continue
            if self._is_excluded(t, intent):
                self._record_excluded(excluded_map, t)
                continue
            filtered_candidates.append(t)

        # For content-specific changes without explicit target_topics, check XML / keydefs
        content_change_types = {ChangeType.COMMAND_CHANGE, ChangeType.TERMINOLOGY_CHANGE}
        needles = _search_needles_for_intent(intent)

        if intent.type in content_change_types and not intent.target_topics and self.repo_path is not None:
            inspect_pool: dict[str, dict[str, Any]] = {
                str(t["node_key"]): t for t in filtered_candidates
            }
            # Also include warehouse conref targets referenced by candidate topics
            for t in filtered_candidates:
                cand_nk = str(t["node_key"])
                for edge in conref_edges:
                    if edge["source"] != cand_nk:
                        continue
                    for tgt in self._resolve_target_topics(str(edge["target"]), intent):
                        tgt_nk = str(tgt["node_key"])
                        tgt_ver = str(tgt.get("version") or "").strip()
                        if (
                            tgt_nk not in inspect_pool
                            and (not tgt_ver or _norm_eq(tgt_ver, intent.version))
                            and not self._is_excluded(tgt, intent)
                        ):
                            inspect_pool[tgt_nk] = tgt

            for nk, t in inspect_pool.items():
                fp = str(t["file_path"])
                insp = self._inspect_topic_xml(fp, intent, seed_tokens)
                inspections[nk] = insp
                if (
                    insp is None
                    or not insp.parsed_ok
                    or insp.has_normal_match
                    or insp.has_error_match
                    or insp.has_code_variable_match
                    or insp.has_screenshot_match
                ):
                    states[nk] = _TraversalState(
                        topic=t,
                        hop_distance=0,
                        via="seed",
                        edge_chain=[],
                        via_types={"seed"},
                        is_seed=True,
                    )
        else:
            for t in filtered_candidates:
                nk = str(t["node_key"])
                states[nk] = _TraversalState(
                    topic=t,
                    hop_distance=0,
                    via="seed",
                    edge_chain=[],
                    via_types={"seed"},
                    is_seed=True,
                )

        # Keydef value/href matching (e.g. <keydef keys="deploy-cmd"><keyword>--output</keyword></keydef>)
        if needles:
            scoped_keys = [
                k
                for k in self.store.get_keys()
                if _matches_product(str(k.get("product") or ""), intent.product, allow_empty=True)
                and (
                    not str(k.get("version") or "").strip()
                    or _norm_eq(str(k.get("version") or ""), intent.version)
                )
                and (
                    (
                        _text_matches_intent(str(k.get("value") or ""), intent, needles)
                        if intent.type in content_change_types
                        else _text_matches_any(str(k.get("value") or ""), needles)
                    )
                    or _text_matches_any(str(k.get("href") or ""), needles)
                )
            ]
            for kd in scoped_keys:
                kname = str(kd.get("key_name") or "").strip()
                if not kname:
                    continue
                if intent.type in content_change_types:
                    map_nk = str(kd.get("map_node_key") or "")
                    kd_dedup = (map_nk, kname)
                    if kd_dedup not in impacted_keydefs_map:
                        raw_val = str(kd.get("value") or "")
                        raw_href = str(kd.get("href") or "")
                        value_matched = _text_matches_intent(raw_val, intent, needles)
                        old_val = raw_val if value_matched else raw_href
                        new_val = _replace_keydef_text(
                            old_val,
                            intent,
                            allow_slug_fallback=not value_matched,
                        )
                        impacted_keydefs_map[kd_dedup] = ImpactedKeydef(
                            key_name=kname,
                            map_file_path=GraphStore._extract_file_path_from_key(map_nk),
                            map_node_key=map_nk,
                            old_value=old_val,
                            new_value=new_val,
                            classification=ImpactClassification.AUTO_FIXABLE,
                            action="update-keydef",
                            line=int(kd.get("line") or 0),
                        )
                for ke in keyref_edges:
                    raw_target = str(ke.get("target") or "").strip()
                    if raw_target != kname and not raw_target.startswith(f"{kname}/"):
                        continue
                    src_topic = topics_by_key.get(str(ke["source"]))
                    if src_topic is None:
                        continue
                    if not _matches_product_version(src_topic, intent.product, intent.version):
                        if str(src_topic["node_key"]) not in candidate_topics:
                            continue
                    if not _matches_target_filters(src_topic, intent.target_topics):
                        continue
                    if self._is_excluded(src_topic, intent):
                        self._record_excluded(excluded_map, src_topic)
                        continue
                    src_key = str(src_topic["node_key"])
                    self._record_key_expansion(
                        expansions_map,
                        key_def=kd,
                        target_file_path="",
                        target_node_key="",
                        source_node_key=src_key,
                    )
                    if src_key not in states:
                        states[src_key] = _TraversalState(
                            topic=src_topic,
                            hop_distance=0,
                            via="keyref",
                            edge_chain=["keyref"],
                            via_types={"keyref"},
                            expanded_keys={kname},
                            is_seed=False,
                        )
                    else:
                        states[src_key].via_types.add("keyref")
                        states[src_key].expanded_keys.add(kname)

        # Seed tokens for screenshot alt-text matching on deprecate / other changes
        for st in states.values():
            tid = str(st.topic.get("id") or "").strip()
            stem = Path(str(st.topic.get("file_path") or "")).stem
            if tid:
                seed_tokens.add(tid)
            if stem:
                seed_tokens.add(stem)

        # Precompute shared versions per file_path for all candidate/traversed files
        shared_versions_cache: dict[str, list[str]] = {}

        def get_shared_versions(fp: str) -> list[str]:
            if fp not in shared_versions_cache:
                shared_versions_cache[fp] = self._get_shared_versions(
                    fp, intent, includes_edges, maps_by_key
                )
            return shared_versions_cache[fp]

        seed_keys = {nk for nk, st in states.items() if st.is_seed}

        # Pre-index keydefs by resolved href target file_path for reverse keyref discovery
        keydefs_by_target_file: dict[str, list[dict[str, Any]]] = {}
        for kd in self.store.get_keys():
            if not _matches_product(str(kd.get("product") or ""), intent.product, allow_empty=True):
                continue
            href = str(kd.get("href") or "").strip()
            if not href or "://" in href:
                continue
            map_fp = GraphStore._extract_file_path_from_key(str(kd.get("map_node_key") or ""))
            href_file = href.split("#", 1)[0]
            resolved_fp = _resolve_target_path(map_fp, href_file) if map_fp else normalize_path(href_file)
            if resolved_fp:
                keydefs_by_target_file.setdefault(resolved_fp, []).append(kd)

        def _index_edges(edges_list: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
            by_src: dict[str, list[dict[str, Any]]] = {}
            by_tgt_fp: dict[str, list[dict[str, Any]]] = {}
            for edge in edges_list:
                src = str(edge.get("source") or "")
                by_src.setdefault(src, []).append(edge)
                tgt = str(edge.get("target") or "")
                if "://" not in tgt:
                    tgt_fp = GraphStore._extract_file_path_from_key(tgt)
                    by_tgt_fp.setdefault(tgt_fp, []).append(edge)
            return by_src, by_tgt_fp

        conrefs_by_src, conrefs_by_tgt_fp = _index_edges(conref_edges)
        xrefs_by_src, xrefs_by_tgt_fp = _index_edges(xref_edges)
        keyrefs_by_src, _ = _index_edges(keyref_edges)

        # 2. BFS transitive traversal with visited protection
        visited: set[str] = set(states.keys())
        queue: deque[str] = deque(sorted(states.keys()))

        def enqueue_or_update(
            neighbor: dict[str, Any],
            parent_state: _TraversalState,
            via: str,
            *,
            key_name: str = "",
            xref_to_dep_seed: bool = False,
            uses_dep_keyref: bool = False,
        ) -> None:
            if self._is_excluded(neighbor, intent):
                self._record_excluded(excluded_map, neighbor)
                return
            n_key = str(neighbor["node_key"])
            if n_key in states:
                st = states[n_key]
                st.via_types.add(via)
                if key_name:
                    st.expanded_keys.add(key_name)
                if xref_to_dep_seed:
                    st.xref_targets_deprecated_seed = True
                if uses_dep_keyref:
                    st.uses_deprecated_keyref = True
                return

            new_state = _TraversalState(
                topic=neighbor,
                hop_distance=parent_state.hop_distance + 1,
                via=via,
                edge_chain=[*parent_state.edge_chain, via],
                via_types={via},
                expanded_keys={key_name} if key_name else set(),
                is_seed=False,
                xref_targets_deprecated_seed=xref_to_dep_seed,
                uses_deprecated_keyref=uses_dep_keyref,
            )
            states[n_key] = new_state
            if n_key not in visited:
                visited.add(n_key)
                queue.append(n_key)

        def edge_targets_node(edge: dict[str, Any], node_key: str, node_fp: str) -> bool:
            tgt = str(edge.get("target") or "")
            if tgt == node_key:
                return True
            if "://" in tgt:
                return False
            if GraphStore._extract_file_path_from_key(tgt) != node_fp:
                return False
            # Cross-version edge: target key doesn't exist verbatim under source's version
            if tgt not in topics_by_key:
                src_topic = topics_by_key.get(str(edge.get("source") or ""))
                if src_topic is not None and _matches_product(
                    str(src_topic.get("product") or ""), intent.product, allow_empty=True
                ):
                    return True
            return False

        while queue:
            cur_key = queue.popleft()
            cur_state = states[cur_key]
            cur_topic = cur_state.topic
            cur_fp = str(cur_topic.get("file_path") or "")
            cur_ver = str(cur_topic.get("version") or "").strip()
            cur_prod = str(cur_topic.get("product") or "").strip()

            cur_shared_versions = get_shared_versions(cur_fp)
            cur_is_non_shared_dep_seed = (
                intent.type == ChangeType.DEPRECATE
                and cur_key in seed_keys
                and len(cur_shared_versions) <= 1
            )

            # 2a. Outgoing CONREFS
            for edge in conrefs_by_src.get(cur_key, ()):
                for nbr in self._resolve_target_topics(str(edge["target"]), intent):
                    cur_state.has_outgoing_conref_to_impacted = True
                    enqueue_or_update(nbr, cur_state, "conref")

            # 2b. Incoming CONREFS
            for edge in conrefs_by_tgt_fp.get(cur_fp, ()):
                if not edge_targets_node(edge, cur_key, cur_fp):
                    continue
                src_topic = topics_by_key.get(str(edge["source"]))
                if src_topic is None:
                    continue
                if not _matches_product(
                    str(src_topic.get("product") or ""), intent.product, allow_empty=True
                ):
                    continue
                if not self._is_excluded(src_topic, intent):
                    cur_state.has_incoming_conref = True
                enqueue_or_update(src_topic, cur_state, "conref")

            # 2c. Incoming XREFS
            for edge in xrefs_by_tgt_fp.get(cur_fp, ()):
                if not edge_targets_node(edge, cur_key, cur_fp):
                    continue
                src_topic = topics_by_key.get(str(edge["source"]))
                if src_topic is None:
                    continue
                if not _matches_product(
                    str(src_topic.get("product") or ""), intent.product, allow_empty=True
                ):
                    continue
                enqueue_or_update(
                    src_topic,
                    cur_state,
                    "xref",
                    xref_to_dep_seed=cur_is_non_shared_dep_seed,
                )

            # 2d. Outgoing XREFS (from seeds or matching/empty version topics)
            if cur_key in seed_keys or not cur_ver or _norm_eq(cur_ver, intent.version):
                for edge in xrefs_by_src.get(cur_key, ()):
                    if edge.get("metadata", {}).get("scope") == "external":
                        continue
                    for nbr in self._resolve_target_topics(str(edge["target"]), intent):
                        enqueue_or_update(nbr, cur_state, "xref")

            # 2e. Outgoing KEYREFS from current node
            for edge in keyrefs_by_src.get(cur_key, ()):
                raw_kref = str(edge.get("target") or "").strip()
                kname = raw_kref.split("/", 1)[0].strip()
                if not kname:
                    continue
                for kd in self._resolve_keydefs(kname, intent, cur_prod, cur_ver):
                    cur_state.expanded_keys.add(kname)
                    href = str(kd.get("href") or "").strip()
                    if href and "://" not in href:
                        map_fp = GraphStore._extract_file_path_from_key(
                            str(kd.get("map_node_key") or "")
                        )
                        href_file = href.split("#", 1)[0]
                        resolved_fp = (
                            _resolve_target_path(map_fp, href_file)
                            if map_fp
                            else normalize_path(href_file)
                        )
                        targets = self._resolve_target_topics(resolved_fp, intent)
                        for nbr in targets:
                            self._record_key_expansion(
                                expansions_map,
                                key_def=kd,
                                target_file_path=str(nbr.get("file_path") or ""),
                                target_node_key=str(nbr["node_key"]),
                                source_node_key=cur_key,
                            )
                            enqueue_or_update(nbr, cur_state, "keyref", key_name=kname)
                        if not targets:
                            self._record_key_expansion(
                                expansions_map,
                                key_def=kd,
                                target_file_path=resolved_fp,
                                target_node_key="",
                                source_node_key=cur_key,
                            )
                    else:
                        self._record_key_expansion(
                            expansions_map,
                            key_def=kd,
                            target_file_path="",
                            target_node_key="",
                            source_node_key=cur_key,
                        )

            # 2f. Reverse KEYREFS (keydefs whose href targets current topic)
            for kd in keydefs_by_target_file.get(cur_fp, []):
                kname = str(kd.get("key_name") or "").strip()
                if not kname:
                    continue
                kd_ver = str(kd.get("version") or "").strip()
                if kd_ver and cur_ver and not _norm_eq(kd_ver, cur_ver) and not _norm_eq(kd_ver, intent.version):
                    continue
                for ke in keyref_edges:
                    raw_kref = str(ke.get("target") or "").strip()
                    if raw_kref != kname and not raw_kref.startswith(f"{kname}/"):
                        continue
                    src_topic = topics_by_key.get(str(ke["source"]))
                    if src_topic is None:
                        continue
                    if not _matches_product(
                        str(src_topic.get("product") or ""), intent.product, allow_empty=True
                    ):
                        continue
                    self._record_key_expansion(
                        expansions_map,
                        key_def=kd,
                        target_file_path=cur_fp,
                        target_node_key=cur_key,
                        source_node_key=str(src_topic["node_key"]),
                    )
                    enqueue_or_update(
                        src_topic,
                        cur_state,
                        "keyref",
                        key_name=kname,
                        uses_dep_keyref=cur_is_non_shared_dep_seed,
                    )

        # 3. Ensure cross-edges between already-visited nodes mark conref / xref-to-deprecated-seed
        impacted_keys = set(states.keys())
        for st in states.values():
            nk = str(st.topic["node_key"])
            fp = str(st.topic.get("file_path") or "")
            for edge in conref_edges:
                if edge["source"] == nk:
                    targets = self._resolve_target_topics(str(edge["target"]), intent)
                    if any(str(t["node_key"]) in impacted_keys for t in targets):
                        st.has_outgoing_conref_to_impacted = True
                elif edge_targets_node(edge, nk, fp):
                    if str(edge["source"]) in impacted_keys:
                        st.via_types.add("conref")
                        st.has_incoming_conref = True

            for edge in xref_edges:
                if edge["source"] == nk:
                    targets = self._resolve_target_topics(str(edge["target"]), intent)
                    for t in targets:
                        t_key = str(t["node_key"])
                        if (
                            intent.type == ChangeType.DEPRECATE
                            and t_key in seed_keys
                            and len(get_shared_versions(str(t.get("file_path") or ""))) <= 1
                        ):
                            st.xref_targets_deprecated_seed = True

        # 4. Inspect XML & classify every impacted topic
        impacted_topics: list[ImpactedTopic] = []
        summary: dict[str, int] = {
            ImpactClassification.AUTO_FIXABLE.value: 0,
            ImpactClassification.NEEDS_REVIEW.value: 0,
            ImpactClassification.KEEP_AS_IS.value: 0,
            ImpactClassification.NEEDS_SCREENSHOT.value: 0,
        }

        for nk in sorted(
            states.keys(),
            key=lambda k: (
                states[k].hop_distance,
                str(states[k].topic.get("file_path") or ""),
                k,
            ),
        ):
            st = states[nk]
            topic = st.topic
            fp = str(topic.get("file_path") or "")
            shared_versions = get_shared_versions(fp)
            is_shared = len(shared_versions) > 1

            if nk not in inspections:
                inspections[nk] = self._inspect_topic_xml(fp, intent, seed_tokens)
            insp = inspections[nk]

            classification, action, reason, deprecate, conref_flagged = self._classify_topic(
                state=st,
                intent=intent,
                is_shared=is_shared,
                shared_versions=shared_versions,
                inspection=insp,
            )

            # Enforce global safety invariants unconditionally
            if is_shared:
                deprecate = False
            if conref_flagged and classification == ImpactClassification.AUTO_FIXABLE:
                classification = ImpactClassification.NEEDS_REVIEW

            details = dict(st.details)
            if insp is not None:
                if not insp.parsed_ok:
                    details["xml_parse_error"] = insp.parse_error
                if insp.screenshot_matches:
                    details["screenshot_matches"] = insp.screenshot_matches
                if insp.error_contexts:
                    details["error_contexts"] = insp.error_contexts

            summary[classification.value] += 1
            impacted_topics.append(
                ImpactedTopic(
                    node_key=nk,
                    file_path=fp,
                    id=str(topic.get("id") or ""),
                    title=str(topic.get("title") or ""),
                    product=str(topic.get("product") or ""),
                    version=str(topic.get("version") or ""),
                    status=str(topic.get("status") or ""),
                    classification=classification,
                    action=action,
                    reason=reason,
                    hop_distance=st.hop_distance,
                    via=st.via,
                    edge_chain=list(st.edge_chain),
                    is_shared=is_shared,
                    shared_versions=shared_versions,
                    deprecate=deprecate,
                    conref_flagged=conref_flagged,
                    expanded_keys=sorted(st.expanded_keys),
                    details=details,
                )
            )

        excluded_list = sorted(
            excluded_map.values(),
            key=lambda item: (item["file_path"], item["node_key"]),
        )
        key_expansions_list = sorted(
            expansions_map.values(),
            key=lambda item: (
                item["key_name"],
                item["map_node_key"],
                item["target_file_path"],
                item["source_node_key"],
            ),
        )

        impacted_keydefs_list = sorted(
            impacted_keydefs_map.values(),
            key=lambda kd: (kd.map_file_path, kd.line, kd.key_name),
        )

        return ImpactReport(
            change_id=intent.change_id,
            change_type=intent.type.value,
            product=intent.product,
            version=intent.version,
            replacement_version=intent.replacement_version,
            replacement_topic=intent.replacement_topic,
            total_impacted=len(impacted_topics),
            summary=summary,
            impacted_topics=impacted_topics,
            impacted_keydefs=impacted_keydefs_list,
            excluded_topics=excluded_list,
            key_expansions=key_expansions_list,
        )

    def _classify_topic(
        self,
        *,
        state: _TraversalState,
        intent: ChangeIntent,
        is_shared: bool,
        shared_versions: list[str],
        inspection: _XmlInspection | None,
    ) -> tuple[ImpactClassification, str, str, bool, bool]:
        """Classify a single impacted topic and determine action/flags."""
        conref_involved = (
            state.via == "conref"
            or "conref" in state.via_types
            or "conref" in state.edge_chain
            or state.has_outgoing_conref_to_impacted
        )

        # 1. Conref rule (Global Rule: never auto-fix conref; always flag for human)
        if conref_involved:
            shared_note = (
                f" (shared across versions {', '.join(shared_versions)}; deprecate=False)"
                if is_shared
                else ""
            )
            if (
                intent.type in (ChangeType.COMMAND_CHANGE, ChangeType.TERMINOLOGY_CHANGE)
                and state.has_incoming_conref
                and not state.has_outgoing_conref_to_impacted
            ):
                state.details["is_conref_source"] = True
                return (
                    ImpactClassification.NEEDS_REVIEW,
                    "fix-conref-source",
                    (
                        "Conref source topic referenced by incoming @conref edges; "
                        f"flagged for human approval before fixing once{shared_note}."
                    ),
                    False,
                    True,
                )
            return (
                ImpactClassification.NEEDS_REVIEW,
                "flag-conref",
                f"Impacted via conref relationship; human review required{shared_note}.",
                False,
                True,
            )

        # 2. Screenshot alt-text rule
        if inspection is not None and inspection.has_screenshot_match:
            return (
                ImpactClassification.NEEDS_SCREENSHOT,
                "retake-screenshot",
                "Image alt text references deprecated/changed command, term, or version.",
                False,
                False,
            )

        # 3. Error-example rule
        if (
            inspection is not None
            and inspection.parsed_ok
            and inspection.has_error_match
            and not inspection.has_normal_match
        ):
            return (
                ImpactClassification.KEEP_AS_IS,
                "keep-as-is",
                "Matches occur only inside error examples or troubleshooting diagnostics.",
                False,
                False,
            )

        # 3b. Code-block / variable identifier protection for terminology changes
        if (
            intent.type == ChangeType.TERMINOLOGY_CHANGE
            and inspection is not None
            and inspection.parsed_ok
            and inspection.has_code_variable_match
            and not inspection.has_normal_match
        ):
            state.details["code_variable_only"] = True
            return (
                ImpactClassification.KEEP_AS_IS,
                "do-not-fix",
                "Matches occur only inside code blocks or variable-like code identifiers.",
                False,
                False,
            )

        # 4. Shared multi-version topic protection (never deprecate=True)
        if is_shared:
            if (
                intent.type in (ChangeType.COMMAND_CHANGE, ChangeType.TERMINOLOGY_CHANGE)
                and inspection is not None
                and inspection.has_normal_match
            ):
                return (
                    ImpactClassification.NEEDS_REVIEW,
                    "manual-review",
                    (
                        f"Shared across versions {', '.join(shared_versions)} and contains "
                        "matching text; review before editing."
                    ),
                    False,
                    False,
                )
            if state.xref_targets_deprecated_seed:
                return (
                    ImpactClassification.NEEDS_REVIEW,
                    "manual-review",
                    (
                        f"Shared across versions {', '.join(shared_versions)} and links to "
                        "deprecated topic; review before updating."
                    ),
                    False,
                    False,
                )
            return (
                ImpactClassification.KEEP_AS_IS,
                "keep-as-is",
                f"Shared across versions ({', '.join(shared_versions)}); must not be deprecated.",
                False,
                False,
            )

        has_replacement = bool(intent.replacement_version or intent.replacement_topic)

        # 5. Non-shared xref pointing to deprecated seed
        if state.xref_targets_deprecated_seed and has_replacement:
            return (
                ImpactClassification.AUTO_FIXABLE,
                "update-xref",
                "References a deprecated seed topic via <xref>; replacement target available.",
                False,
                False,
            )

        # 6. Keyref / keydef usage
        if state.uses_deprecated_keyref or (
            state.via == "keyref" and state.expanded_keys and not state.is_seed
        ):
            return (
                ImpactClassification.NEEDS_REVIEW,
                "update-keydef",
                f"Uses keyref(s) {', '.join(sorted(state.expanded_keys))} requiring keydef review.",
                False,
                False,
            )

        # 7. Non-shared seed topic classification
        if state.is_seed:
            if intent.type == ChangeType.DEPRECATE:
                if has_replacement:
                    return (
                        ImpactClassification.AUTO_FIXABLE,
                        "deprecate",
                        f"Topic scoped to deprecated {intent.product} {intent.version}.",
                        True,
                        False,
                    )
                return (
                    ImpactClassification.NEEDS_REVIEW,
                    "manual-review",
                    "Deprecated seed lacks replacement version or replacement topic.",
                    False,
                    False,
                )

            if intent.type == ChangeType.COMMAND_CHANGE:
                if inspection is not None and inspection.parsed_ok:
                    if inspection.has_normal_match:
                        return (
                            ImpactClassification.AUTO_FIXABLE,
                            "update-command",
                            f"Contains command '{intent.old_command}' outside error examples.",
                            False,
                            False,
                        )
                    return (
                        ImpactClassification.KEEP_AS_IS,
                        "keep-as-is",
                        f"No actionable occurrences of '{intent.old_command}' found.",
                        False,
                        False,
                    )
                if intent.target_topics:
                    return (
                        ImpactClassification.AUTO_FIXABLE,
                        "update-command",
                        "Targeted by command change intent.",
                        False,
                        False,
                    )

            if intent.type == ChangeType.TERMINOLOGY_CHANGE:
                if inspection is not None and inspection.parsed_ok:
                    if inspection.has_normal_match:
                        return (
                            ImpactClassification.AUTO_FIXABLE,
                            "update-terminology",
                            f"Contains term '{intent.old_term}' outside error examples.",
                            False,
                            False,
                        )
                    return (
                        ImpactClassification.KEEP_AS_IS,
                        "keep-as-is",
                        f"No actionable occurrences of '{intent.old_term}' found.",
                        False,
                        False,
                    )
                if intent.target_topics:
                    return (
                        ImpactClassification.AUTO_FIXABLE,
                        "update-terminology",
                        "Targeted by terminology change intent.",
                        False,
                        False,
                    )

            if intent.type in (ChangeType.VERSION_BUMP, ChangeType.PRODUCT_RENAME):
                if inspection is not None and inspection.parsed_ok:
                    if inspection.has_normal_match:
                        act = (
                            "update-version"
                            if intent.type == ChangeType.VERSION_BUMP
                            else "update-product"
                        )
                        return (
                            ImpactClassification.AUTO_FIXABLE,
                            act,
                            "Contains version/product references eligible for update.",
                            False,
                            False,
                        )
                    return (
                        ImpactClassification.KEEP_AS_IS,
                        "keep-as-is",
                        "No matching version/product references in topic body.",
                        False,
                        False,
                    )

        # 8. Fallback for unmatched/ambiguous cases
        return (
            ImpactClassification.NEEDS_REVIEW,
            "manual-review",
            "Impacted indirectly or context could not be verified automatically.",
            False,
            False,
        )


def analyze_impact(
    store: GraphStore | ChangeIntent | None = None,
    intent: ChangeIntent | Path | str | None = None,
    repo_path: Path | str | None = None,
    *,
    db_path: Path | str | None = None,
) -> ImpactReport:
    """Run impact analysis using an existing GraphStore or a repository/database path."""
    eff_store: GraphStore | None
    eff_intent: ChangeIntent | None
    eff_repo: Path | str | None = repo_path

    if isinstance(store, ChangeIntent):
        # Support positional call: analyze_impact(intent, repo_path)
        eff_store = None
        eff_intent = store
        if intent is not None and eff_repo is None and not isinstance(intent, ChangeIntent):
            eff_repo = intent
    else:
        eff_store = store
        eff_intent = intent if isinstance(intent, ChangeIntent) else None

    if eff_intent is None:
        raise ValueError("ChangeIntent is required for analyze_impact()")

    if eff_store is not None:
        return ImpactEngine(eff_store, repo_path=eff_repo).analyze(eff_intent)

    if db_path is not None:
        resolved_db = Path(db_path)
    elif eff_repo is not None:
        resolved_db = Path(eff_repo) / ".docgraph" / "docgraph.db"
    else:
        resolved_db = Path(".docgraph") / "docgraph.db"

    with GraphStore(resolved_db) as opened_store:
        return ImpactEngine(opened_store, repo_path=eff_repo).analyze(eff_intent)
