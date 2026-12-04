"""Phase 0 scaffold and fixture verification tests."""

from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

EXPECTED_SUBPACKAGES = [
    "parser",
    "graph",
    "indexer",
    "intent",
    "impact",
    "editor",
    "validator",
    "mcp",
    "cli",
    "api",
    "agent",
]

PRIMARY_TOPICS = [
    "topic_install_v2.dita",
    "topic_install_v3.dita",
    "topic_quickstart.dita",
    "topic_troubleshoot.dita",
    "topic_shared.dita",
]

DITA_MAPS = [
    "map_v2.ditamap",
    "map_v3.ditamap",
]


@pytest.mark.parametrize("subpackage", EXPECTED_SUBPACKAGES)
def test_docgraph_subpackage_exists(subpackage: str) -> None:
    """Every planned docgraph subpackage directory and __init__.py must exist."""
    pkg_dir = REPO_ROOT / "docgraph" / subpackage
    assert pkg_dir.is_dir(), f"Missing subpackage directory: {pkg_dir}"
    assert (pkg_dir / "__init__.py").is_file(), f"Missing __init__.py in {pkg_dir}"


def test_required_root_files_and_dirs_exist() -> None:
    """Core Phase 0 scaffold files and directories must exist at repository root."""
    assert (REPO_ROOT / "docgraph" / "__init__.py").is_file()
    assert (REPO_ROOT / "dashboard" / "package.json").is_file()
    assert (REPO_ROOT / "pyproject.toml").is_file()
    assert (REPO_ROOT / "pytest.ini").is_file()
    assert (REPO_ROOT / "README.md").is_file()
    assert (REPO_ROOT / "DEMO.md").is_file()
    assert (REPO_ROOT / "examples").is_dir()


def test_primary_topics_exist_and_have_nimbusx_prolog() -> None:
    """All 5 primary DITA topics must parse cleanly and contain NimbusX prolog metadata."""
    assert len(PRIMARY_TOPICS) == 5
    for filename in PRIMARY_TOPICS:
        path = FIXTURES_DIR / filename
        assert path.is_file(), f"Missing topic fixture: {path}"
        tree = ET.parse(path)
        root = tree.getroot()
        assert root.tag == "topic"

        prolog = root.find("prolog")
        assert prolog is not None, f"{filename} missing <prolog>"
        prodname = prolog.find("./metadata/prodinfo/prodname")
        vrm = prolog.find("./metadata/prodinfo/vrmlist/vrm")
        audience = prolog.find("./metadata/audience")
        status = prolog.find("./metadata/othermeta[@name='status']")

        assert prodname is not None and prodname.text == "NimbusX"
        assert vrm is not None and vrm.attrib.get("version")
        assert audience is not None and audience.attrib.get("type")
        assert status is not None and status.attrib.get("content")


def test_maps_exist_with_topicrefs_and_keydef() -> None:
    """Both DITA maps must exist, reference valid topics via <topicref>, and include 1 <keydef>."""
    assert len(DITA_MAPS) == 2
    keydefs: list[ET.Element] = []

    for filename in DITA_MAPS:
        path = FIXTURES_DIR / filename
        assert path.is_file(), f"Missing map fixture: {path}"
        root = ET.parse(path).getroot()
        assert root.tag == "map"

        topicrefs = root.findall(".//topicref")
        assert len(topicrefs) >= 1, f"{filename} must reference at least one topic"
        for ref in topicrefs:
            href = ref.attrib.get("href", "")
            assert (FIXTURES_DIR / href).is_file(), f"{filename} references missing topic {href}"

        keydefs.extend(root.findall(".//keydef"))

    assert len(keydefs) == 1
    assert keydefs[0].attrib.get("keys") == "product-name"


def test_conref_and_xref_counts_across_topics() -> None:
    """Fixtures must contain exactly 1 shared conref, 3 valid xrefs, and 1 broken xref."""
    conrefs: list[str] = []
    valid_xrefs: list[str] = []
    broken_xrefs: list[str] = []

    for filename in PRIMARY_TOPICS:
        root = ET.parse(FIXTURES_DIR / filename).getroot()
        for elem in root.iter():
            conref = elem.attrib.get("conref")
            if conref:
                conrefs.append(conref)

        for xref in root.findall(".//xref"):
            href = xref.attrib.get("href", "")
            target_file = href.split("#", 1)[0]
            if (FIXTURES_DIR / target_file).is_file():
                valid_xrefs.append(href)
            else:
                broken_xrefs.append(href)

    assert len(conrefs) == 1
    assert conrefs[0] == "topic_shared.dita#topic_shared/shared_warning"

    shared_root = ET.parse(FIXTURES_DIR / "topic_shared.dita").getroot()
    assert shared_root.find(".//*[@id='shared_warning']") is not None

    assert len(valid_xrefs) == 3
    assert len(broken_xrefs) == 1
    assert broken_xrefs[0] == "nonexistent_recovery.dita"


def test_duplicate_and_invalid_xml_fixtures() -> None:
    """Fixtures must include 1 duplicate topic and 1 malformed XML topic."""
    dup_path = FIXTURES_DIR / "topic_duplicate.dita"
    orig_path = FIXTURES_DIR / "topic_quickstart.dita"
    assert dup_path.is_file()

    dup_text = " ".join(ET.parse(dup_path).getroot().itertext()).split()
    orig_text = " ".join(ET.parse(orig_path).getroot().itertext()).split()
    similarity = SequenceMatcher(None, " ".join(orig_text), " ".join(dup_text)).ratio()
    assert similarity > 0.85

    invalid_path = FIXTURES_DIR / "invalid_xml.dita"
    assert invalid_path.is_file()
    with pytest.raises(ET.ParseError):
        ET.parse(invalid_path)
