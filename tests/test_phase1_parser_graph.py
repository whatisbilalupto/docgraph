"""Phase 1 parser and SQLite knowledge graph store tests."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
CIRCULAR_DIR = FIXTURES_DIR / "circular"

EDGE_TYPES = ("INCLUDES", "XREFS", "CONREFS", "KEYREFS", "REPLACED_BY")


def _get_field(obj: Any, *names: str) -> Any:
    """Read the first matching attribute or mapping key from a parsed object."""
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            return getattr(obj, name)
    raise AttributeError(f"{type(obj).__name__} has none of attributes/keys: {names}")


def _extract_str(item: Any, *names: str) -> str:
    """Extract a string value from a plain string, dict, or model instance."""
    if isinstance(item, str):
        return item
    return str(_get_field(item, *names))


@pytest.fixture()
def graph_db_path(tmp_path: Path) -> Path:
    """Return a temporary SQLite database path for GraphStore tests."""
    return tmp_path / "docgraph_phase1.db"


# ---------------------------------------------------------------------------
# Parser Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        (
            "topic_install_v2.dita",
            {
                "id": "topic_install_v2",
                "title": "Installing NimbusX 2.0",
                "product": "NimbusX",
                "version": "2.0",
                "audience": "administrator",
                "status": "deprecated",
            },
        ),
        (
            "topic_install_v3.dita",
            {
                "id": "topic_install_v3",
                "title": "Installing NimbusX 3.0",
                "product": "NimbusX",
                "version": "3.0",
                "audience": "administrator",
                "status": "published",
            },
        ),
        (
            "topic_quickstart.dita",
            {
                "id": "topic_quickstart",
                "title": "NimbusX Quickstart Guide",
                "product": "NimbusX",
                "version": "3.0",
                "audience": "developer",
                "status": "published",
            },
        ),
        (
            "topic_troubleshoot.dita",
            {
                "id": "topic_troubleshoot",
                "title": "Troubleshooting NimbusX Startup Issues",
                "product": "NimbusX",
                "version": "3.0",
                "audience": "support",
                "status": "review",
            },
        ),
        (
            "topic_shared.dita",
            {
                "id": "topic_shared",
                "title": "Shared NimbusX Notices and Warnings",
                "product": "NimbusX",
                "version": "3.0",
                "audience": "all",
                "status": "published",
            },
        ),
    ],
)
def test_parser_extracts_topic_metadata(filename: str, expected: dict[str, str]) -> None:
    """parse_dita_file extracts id, title, file_path, product, version, audience, status."""
    from docgraph.parser import parse_dita_file

    topic_path = FIXTURES_DIR / filename
    parsed = parse_dita_file(topic_path)

    for field_name, expected_value in expected.items():
        assert _get_field(parsed, field_name) == expected_value

    file_path = str(_get_field(parsed, "file_path"))
    assert file_path.endswith(filename)


def test_parser_extracts_valid_and_broken_xrefs() -> None:
    """parse_dita_file extracts both valid and broken xref href targets."""
    from docgraph.parser import parse_dita_file

    install_v2 = parse_dita_file(FIXTURES_DIR / "topic_install_v2.dita")
    v2_hrefs = [_extract_str(x, "href", "target", "target_href") for x in _get_field(install_v2, "xrefs")]
    assert "topic_quickstart.dita" in v2_hrefs

    install_v3 = parse_dita_file(FIXTURES_DIR / "topic_install_v3.dita")
    v3_hrefs = [_extract_str(x, "href", "target", "target_href") for x in _get_field(install_v3, "xrefs")]
    assert "topic_troubleshoot.dita" in v3_hrefs

    quickstart = parse_dita_file(FIXTURES_DIR / "topic_quickstart.dita")
    qs_hrefs = [_extract_str(x, "href", "target", "target_href") for x in _get_field(quickstart, "xrefs")]
    assert "topic_install_v3.dita" in qs_hrefs

    troubleshoot = parse_dita_file(FIXTURES_DIR / "topic_troubleshoot.dita")
    ts_hrefs = [_extract_str(x, "href", "target", "target_href") for x in _get_field(troubleshoot, "xrefs")]
    assert "nonexistent_recovery.dita" in ts_hrefs


def test_parser_extracts_conrefs_with_element_target_id() -> None:
    """parse_dita_file extracts conrefs including element-level conref_target_id."""
    from docgraph.parser import parse_dita_file

    troubleshoot = parse_dita_file(FIXTURES_DIR / "topic_troubleshoot.dita")
    conrefs = _get_field(troubleshoot, "conrefs")
    assert len(conrefs) == 1

    conref = conrefs[0]
    assert _get_field(conref, "conref_target_id") == "shared_warning"

    raw_or_file = _extract_str(
        conref,
        "target_file",
        "target_href",
        "href",
        "conref",
        "raw",
    )
    assert "topic_shared.dita" in raw_or_file


def test_parser_extracts_keyrefs_from_xref_and_ph(tmp_path: Path) -> None:
    """parse_dita_file extracts keyrefs from both <xref keyref=.../> and <ph keyref=.../>."""
    from docgraph.parser import parse_dita_file

    keyref_topic = tmp_path / "topic_keyrefs.dita"
    keyref_topic.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<topic id="topic_keyrefs">
  <title>Using Keyrefs</title>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>NimbusX</prodname>
        <vrmlist><vrm version="3.0"/></vrmlist>
      </prodinfo>
      <audience type="developer"/>
      <othermeta name="status" content="published"/>
    </metadata>
  </prolog>
  <body>
    <p>Install <ph keyref="product-name"/> before continuing.</p>
    <p>See <xref keyref="cli-reference">CLI Reference</xref> for options.</p>
  </body>
</topic>
""",
        encoding="utf-8",
    )

    parsed = parse_dita_file(keyref_topic)
    keyrefs = _get_field(parsed, "keyrefs")
    extracted_keys = {
        _extract_str(k, "key", "keyref", "target_key", "name")
        for k in keyrefs
    }
    assert {"product-name", "cli-reference"}.issubset(extracted_keys)


def test_parser_extracts_maps_topicrefs_and_keydefs() -> None:
    """parse_dita_file extracts map id, title, topicrefs, and keydefs."""
    from docgraph.parser import parse_dita_file

    map_v2 = parse_dita_file(FIXTURES_DIR / "map_v2.ditamap")
    assert _get_field(map_v2, "id") == "map_v2"
    assert _get_field(map_v2, "title") == "NimbusX 2.0 Documentation"
    v2_topicrefs = [
        _extract_str(ref, "href", "target", "target_href")
        for ref in _get_field(map_v2, "topicrefs")
    ]
    assert v2_topicrefs == [
        "topic_install_v2.dita",
        "topic_quickstart.dita",
        "topic_shared.dita",
    ]
    assert list(_get_field(map_v2, "keydefs")) == []

    map_v3 = parse_dita_file(FIXTURES_DIR / "map_v3.ditamap")
    assert _get_field(map_v3, "id") == "map_v3"
    assert _get_field(map_v3, "title") == "NimbusX 3.0 Documentation"
    v3_topicrefs = [
        _extract_str(ref, "href", "target", "target_href")
        for ref in _get_field(map_v3, "topicrefs")
    ]
    assert v3_topicrefs == [
        "topic_install_v3.dita",
        "topic_quickstart.dita",
        "topic_troubleshoot.dita",
        "topic_shared.dita",
    ]
    v3_keydefs = _get_field(map_v3, "keydefs")
    assert len(v3_keydefs) == 1
    assert _extract_str(v3_keydefs[0], "keys", "key", "name") == "product-name"


def test_parser_handles_invalid_xml_safely() -> None:
    """parse_dita_file raises DitaParseError and safe_parse_dita_file returns (None, ParseErrorInfo)."""
    from docgraph.parser import (
        DitaParseError,
        ParseErrorInfo,
        parse_dita_file,
        safe_parse_dita_file,
    )

    invalid_path = FIXTURES_DIR / "invalid_xml.dita"

    with pytest.raises(DitaParseError):
        parse_dita_file(invalid_path)

    parsed, err = safe_parse_dita_file(invalid_path)
    assert parsed is None
    assert isinstance(err, ParseErrorInfo)
    assert str(_get_field(err, "file_path")).endswith("invalid_xml.dita")


# ---------------------------------------------------------------------------
# Graph Store Tests
# ---------------------------------------------------------------------------


def test_graph_store_creates_expected_sqlite_tables(graph_db_path: Path) -> None:
    """GraphStore initializes topics, maps, keys, and edges tables in SQLite."""
    from docgraph.graph import GraphStore

    store = GraphStore(graph_db_path)
    try:
        with sqlite3.connect(graph_db_path) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        assert {"topics", "maps", "keys", "edges"}.issubset(tables)
    finally:
        if hasattr(store, "close"):
            store.close()


def test_make_node_key_distinguishes_versions_and_products() -> None:
    """make_node_key(file_path, product, version) uniquely keys across versions/products."""
    from docgraph.graph import make_node_key

    key_v2 = make_node_key("topic_shared.dita", "NimbusX", "2.0")
    key_v3 = make_node_key("topic_shared.dita", "NimbusX", "3.0")
    key_other_prod = make_node_key("topic_shared.dita", "NimbusPro", "3.0")

    assert key_v2 != key_v3
    assert key_v3 != key_other_prod
    assert key_v2 == make_node_key("topic_shared.dita", "NimbusX", "2.0")


def test_graph_store_supports_all_five_edge_types(graph_db_path: Path) -> None:
    """GraphStore stores and retrieves all 5 edge types: INCLUDES, XREFS, CONREFS, KEYREFS, REPLACED_BY."""
    from docgraph.graph import GraphStore, make_node_key

    store = GraphStore(graph_db_path)
    try:
        src = make_node_key("map_v3.ditamap", "NimbusX", "3.0")
        dst = make_node_key("topic_install_v3.dita", "NimbusX", "3.0")

        for idx, edge_type in enumerate(EDGE_TYPES):
            target = f"{dst}#{idx}"
            store.add_edge(src, target, edge_type)

        with sqlite3.connect(graph_db_path) as conn:
            stored_types = {
                row[0]
                for row in conn.execute("SELECT DISTINCT edge_type FROM edges").fetchall()
            }
        assert set(EDGE_TYPES).issubset(stored_types)
    finally:
        if hasattr(store, "close"):
            store.close()


def test_shared_topic_across_v2_and_v3_creates_two_nodes(graph_db_path: Path) -> None:
    """Ingesting topic_shared.dita under (NimbusX, 2.0) and (NimbusX, 3.0) creates 2 distinct topic nodes."""
    from docgraph.graph import GraphStore, make_node_key
    from docgraph.parser import parse_dita_file

    shared_parsed = parse_dita_file(FIXTURES_DIR / "topic_shared.dita")

    store = GraphStore(graph_db_path)
    try:
        store.upsert_topic(shared_parsed, product="NimbusX", version="2.0")
        store.upsert_topic(shared_parsed, product="NimbusX", version="3.0")

        key_v2 = make_node_key(str(_get_field(shared_parsed, "file_path")), "NimbusX", "2.0")
        key_v3 = make_node_key(str(_get_field(shared_parsed, "file_path")), "NimbusX", "3.0")
        assert key_v2 != key_v3

        with sqlite3.connect(graph_db_path) as conn:
            rows = conn.execute(
                "SELECT product, version FROM topics WHERE id = ?",
                ("topic_shared",),
            ).fetchall()

        assert len(rows) == 2
        assert {tuple(r) for r in rows} == {("NimbusX", "2.0"), ("NimbusX", "3.0")}
    finally:
        if hasattr(store, "close"):
            store.close()


def test_circular_xref_traversal_does_not_loop(graph_db_path: Path) -> None:
    """BFS traversal on circular_a.dita -> circular_b.dita -> circular_a.dita terminates and visits each once."""
    from docgraph.graph import GraphStore, make_node_key
    from docgraph.parser import parse_dita_file

    topic_a = parse_dita_file(CIRCULAR_DIR / "circular_a.dita")
    topic_b = parse_dita_file(CIRCULAR_DIR / "circular_b.dita")

    assert "circular_b.dita" in [
        _extract_str(x, "href", "target", "target_href")
        for x in _get_field(topic_a, "xrefs")
    ]
    assert "circular_a.dita" in [
        _extract_str(x, "href", "target", "target_href")
        for x in _get_field(topic_b, "xrefs")
    ]

    key_a = make_node_key(str(_get_field(topic_a, "file_path")), "NimbusX", "3.0")
    key_b = make_node_key(str(_get_field(topic_b, "file_path")), "NimbusX", "3.0")

    store = GraphStore(graph_db_path)
    try:
        store.upsert_topic(topic_a)
        store.upsert_topic(topic_b)
        store.add_edge(key_a, key_b, "XREFS")
        store.add_edge(key_b, key_a, "XREFS")

        visited = list(store.traverse(key_a))
        visited_keys = [
            v if isinstance(v, str) else _extract_str(v, "node_key", "key")
            for v in visited
        ]

        assert len(visited_keys) == len(set(visited_keys))
        assert set(visited_keys) == {key_a, key_b}
    finally:
        if hasattr(store, "close"):
            store.close()
