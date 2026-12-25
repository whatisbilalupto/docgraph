"""DITA XML and DITA map parser package."""

from docgraph.parser.dita_parser import (
    MAP_ROOT_TAGS,
    TOPIC_ROOT_TAGS,
    DitaParseError,
    extract_conref_parts,
    localname,
    make_secure_xml_parser,
    normalize_file_path,
    parse_dita_file,
    safe_parse_dita_file,
)
from docgraph.parser.models import (
    ConrefLink,
    KeydefItem,
    KeyrefLink,
    ParsedMap,
    ParsedTopic,
    ParseErrorInfo,
    TopicrefLink,
    XrefLink,
)

__all__ = [
    "ConrefLink",
    "DitaParseError",
    "KeydefItem",
    "KeyrefLink",
    "MAP_ROOT_TAGS",
    "ParseErrorInfo",
    "ParsedMap",
    "ParsedTopic",
    "TOPIC_ROOT_TAGS",
    "TopicrefLink",
    "XrefLink",
    "extract_conref_parts",
    "localname",
    "make_secure_xml_parser",
    "normalize_file_path",
    "parse_dita_file",
    "safe_parse_dita_file",
]
