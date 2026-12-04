"""Dataclass models for parsed DITA topics, maps, links, and parse errors."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class XrefLink:
    """Represents a cross-reference (<xref>) element in a DITA topic."""

    href: str
    target_file: str
    target_id: str | None = None
    keyref: str | None = None
    format: str | None = None
    scope: str | None = None
    line: int = 0
    element_tag: str = "xref"
    text: str = ""


@dataclass
class ConrefLink:
    """Represents a content reference (@conref) element in a DITA topic."""

    conref: str
    target_file: str
    target_topic_id: str | None = None
    conref_target_id: str | None = None
    element_tag: str = ""
    line: int = 0


@dataclass
class KeyrefLink:
    """Represents a key reference (@keyref) element in a DITA topic."""

    keyref: str
    element_tag: str
    line: int = 0
    text: str = ""


@dataclass
class TopicrefLink:
    """Represents a topic reference (<topicref>, <chapter>, <appendix>, <mapref>) in a DITA map."""

    href: str
    keyref: str | None = None
    keys: str | None = None
    navtitle: str = ""
    format: str | None = None
    scope: str | None = None
    line: int = 0


@dataclass
class KeydefItem:
    """Represents a key definition (<keydef>) in a DITA map."""

    keys: str
    href: str = ""
    value: str = ""
    element_tag: str = "keydef"
    line: int = 0


@dataclass
class ParsedTopic:
    """Structured representation of a parsed DITA topic file."""

    id: str
    title: str
    file_path: str
    product: str = ""
    version: str = ""
    audience: str = ""
    status: str = ""
    topic_type: str = "topic"
    xrefs: list[XrefLink] = field(default_factory=list)
    conrefs: list[ConrefLink] = field(default_factory=list)
    keyrefs: list[KeyrefLink] = field(default_factory=list)
    element_ids: list[str] = field(default_factory=list)
    othermeta: dict[str, str] = field(default_factory=dict)
    file_hash: str = ""


@dataclass
class ParsedMap:
    """Structured representation of a parsed DITA map or bookmap file."""

    id: str
    title: str
    file_path: str
    product: str = ""
    version: str = ""
    audience: str = ""
    status: str = ""
    map_type: str = "map"
    topicrefs: list[TopicrefLink] = field(default_factory=list)
    keydefs: list[KeydefItem] = field(default_factory=list)
    file_hash: str = ""


@dataclass
class ParseErrorInfo:
    """Error information returned when safe parsing fails on a DITA file."""

    file_path: str
    error: str
