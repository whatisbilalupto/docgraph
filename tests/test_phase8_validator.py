"""Phase 8 DITA structural/link validator, edit safety guard, and CLI validate tests."""

from __future__ import annotations

from enum import Enum
import hashlib
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner


def _write_topic(
    path: Path,
    *,
    topic_id: str,
    title: str,
    body_xml: str,
    product: str = "NimbusX",
    version: str = "3.0",
    audience: str = "developer",
    status: str = "published",
    root_status_attr: str | None = None,
    include_othermeta_status: bool = True,
) -> Path:
    """Write a valid DITA topic XML file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    status_attr = f' status="{root_status_attr}"' if root_status_attr is not None else ""
    othermeta_status = (
        f'<othermeta name="status" content="{status}"/>'
        if include_othermeta_status
        else ""
    )
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<topic id="{topic_id}"{status_attr}>
  <title>{title}</title>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>{product}</prodname>
        <vrmlist><vrm version="{version}"/></vrmlist>
      </prodinfo>
      <audience type="{audience}"/>
      {othermeta_status}
    </metadata>
  </prolog>
  <body>
    {body_xml}
  </body>
</topic>
""",
        encoding="utf-8",
    )
    return path


def _write_map(
    path: Path,
    *,
    map_id: str,
    title: str,
    topic_hrefs: list[str],
    keydefs_xml: str = "",
    product: str = "NimbusX",
    version: str = "3.0",
) -> Path:
    """Write a valid DITA map XML file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    refs_xml = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_hrefs)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<map id="{map_id}" title="{title}">
  <topicmeta>
    <prodinfo>
      <prodname>{product}</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
  </topicmeta>
  {keydefs_xml}
  {refs_xml}
</map>
""",
        encoding="utf-8",
    )
    return path


def _code_value(code: Any) -> str:
    """Normalize an IssueCode enum or string to its lowercase string value."""
    if hasattr(code, "value"):
        return str(code.value)
    return str(code)


def _snapshot_dita_bytes(repo: Path) -> dict[str, bytes]:
    """Capture exact raw bytes for every non-metadata file in repo."""
    snapshot: dict[str, bytes] = {}
    for p in sorted(repo.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(repo).as_posix()
        if rel.startswith(".git/") or rel.startswith(".docgraph/"):
            continue
        snapshot[rel] = p.read_bytes()
    return snapshot


def _build_valid_repo(repo: Path) -> Path:
    """Create a fully valid DITA repository including an archive map for a deprecated topic."""
    _write_topic(
        repo / "shared.dita",
        topic_id="shared",
        title="Shared Notes",
        body_xml='<note id="shared_warn" type="warning">Always verify configuration.</note>',
    )
    _write_topic(
        repo / "target.dita",
        topic_id="target",
        title="Target Configuration",
        body_xml=(
            '<section id="cfg_section">'
            "<title>Configuration</title>"
            "<p>Use <codeph>nimbusx-ctl apply</codeph> to configure.</p>"
            "</section>"
        ),
    )
    _write_topic(
        repo / "install.dita",
        topic_id="install",
        title="Install NimbusX",
        body_xml=(
            '<p>Run <ph keyref="cli-cmd"/> to install.</p>'
            '<p>See <xref href="target.dita">Target Configuration</xref> '
            'and <xref href="target.dita#target/cfg_section">Configuration section</xref>.</p>'
            '<p>External docs: <xref href="https://docs.example.com/nimbusx" '
            'scope="external" format="html">Example Docs</xref>.</p>'
            '<note conref="shared.dita#shared/shared_warn"/>'
        ),
    )
    _write_topic(
        repo / "old-v2.dita",
        topic_id="old_v2",
        title="Legacy Install 2.0",
        version="2.0",
        status="deprecated",
        root_status_attr="deprecated",
        body_xml="<p>Legacy 2.0 installation steps.</p>",
    )

    keydefs_xml = """
  <keydef keys="cli-cmd">
    <topicmeta>
      <keywords>
        <keyword>nimbusx-ctl</keyword>
      </keywords>
    </topicmeta>
  </keydef>"""
    _write_map(
        repo / "guide-v3.ditamap",
        map_id="guide_v3",
        title="NimbusX 3.0 Guide",
        keydefs_xml=keydefs_xml,
        topic_hrefs=["install.dita", "shared.dita", "target.dita"],
    )
    _write_map(
        repo / "archive-2.0.ditamap",
        map_id="archive_2_0",
        title="NimbusX 2.0 Archive",
        version="2.0",
        topic_hrefs=["old-v2.dita"],
    )
    return repo


# ---------------------------------------------------------------------------
# 0. Exports & utility contract
# ---------------------------------------------------------------------------


def test_validator_package_exports() -> None:
    """docgraph.validator must export all Phase 8 classes, enums, exceptions, and functions."""
    from docgraph.validator import (
        ConcurrentEditError,
        DitaValidator,
        EditSafetyGuard,
        IssueCode,
        ValidationIssue,
        ValidationReport,
        ValidationSeverity,
        capture_file_hashes,
        compute_sha256,
        validate_repo,
        verify_file_hashes,
    )

    assert issubclass(ConcurrentEditError, Exception)
    assert issubclass(ValidationSeverity, Enum)
    assert issubclass(IssueCode, Enum)
    assert ValidationIssue is not None
    assert ValidationReport is not None
    assert DitaValidator is not None
    assert EditSafetyGuard is not None
    assert callable(validate_repo)
    assert callable(capture_file_hashes)
    assert callable(verify_file_hashes)
    assert callable(compute_sha256)

    issue_codes = {item.value for item in IssueCode}
    for expected in (
        "invalid_xml",
        "broken_xref",
        "deprecated_in_active_map",
        "undefined_keyref",
        "missing_conref_id",
    ):
        assert expected in issue_codes


def test_compute_sha256_matches_hashlib(tmp_path: Path) -> None:
    """compute_sha256 must return the exact SHA-256 hex digest of a file's bytes."""
    from docgraph.validator import compute_sha256

    sample = tmp_path / "sample.dita"
    sample.write_text("<topic id='s'><title>Sample</title><body/></topic>\n", encoding="utf-8")

    expected = hashlib.sha256(sample.read_bytes()).hexdigest()
    assert compute_sha256(sample) == expected


# ---------------------------------------------------------------------------
# 1. Valid repo passes
# ---------------------------------------------------------------------------


def test_valid_repo_passes(tmp_path: Path) -> None:
    """Valid repo with keydef+keyref, xrefs, conref, and archive map with deprecated topic passes."""
    from docgraph.validator import DitaValidator, ValidationReport, validate_repo

    repo = _build_valid_repo(tmp_path / "valid_repo")

    report = validate_repo(repo)
    assert isinstance(report, ValidationReport)
    assert report.valid is True
    assert report.issues == []

    validator_report = DitaValidator(repo).validate()
    assert validator_report.valid is True
    assert validator_report.issues == []


# ---------------------------------------------------------------------------
# 2. Invalid / malformed XML fails cleanly (does not crash)
# ---------------------------------------------------------------------------


def test_malformed_xml_fails_cleanly_and_validates_rest_of_repo(tmp_path: Path) -> None:
    """Malformed XML produces invalid_xml without crashing and still validates remaining files."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "malformed_repo"
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "broken.dita").write_text(
        "<topic id='broken'><title>Unclosed<body><p>Broken XML</topic>",
        encoding="utf-8",
    )
    _write_topic(
        repo / "valid.dita",
        topic_id="valid",
        title="Valid Topic",
        body_xml="<p>All good here.</p>",
    )
    _write_topic(
        repo / "other_broken_xref.dita",
        topic_id="other_broken_xref",
        title="Topic With Broken Xref",
        body_xml='<p>See <xref href="missing_target.dita">Missing</xref>.</p>',
    )
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        topic_hrefs=["valid.dita", "other_broken_xref.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is False

    invalid_xml_issues = [i for i in report.issues if _code_value(i.code) == "invalid_xml"]
    broken_xref_issues = [i for i in report.issues if _code_value(i.code) == "broken_xref"]

    assert len(invalid_xml_issues) >= 1
    assert any("broken.dita" in i.file_path for i in invalid_xml_issues)
    assert len(broken_xref_issues) >= 1
    assert any("other_broken_xref.dita" in i.file_path for i in broken_xref_issues)
    assert not any(i.file_path == "valid.dita" for i in report.issues)


def test_malformed_ditamap_fails_cleanly(tmp_path: Path) -> None:
    """Malformed .ditamap XML is reported as invalid_xml without raising an exception."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "malformed_map_repo"
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "broken.ditamap").write_text("<map id='m'><topicref href='a.dita'", encoding="utf-8")
    _write_topic(
        repo / "a.dita",
        topic_id="a",
        title="Topic A",
        body_xml="<p>Valid topic.</p>",
    )

    report = validate_repo(repo)
    assert report.valid is False
    assert any(
        _code_value(i.code) == "invalid_xml" and "broken.ditamap" in i.file_path
        for i in report.issues
    )


# ---------------------------------------------------------------------------
# 3. Broken xref fails (external https://... xref does NOT fail)
# ---------------------------------------------------------------------------


def test_broken_xref_missing_file_and_missing_element_id(tmp_path: Path) -> None:
    """Broken file xref and broken #topic/elem_id xref both fail as broken_xref; external URLs pass."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "broken_xref_repo"
    _write_topic(
        repo / "target.dita",
        topic_id="target",
        title="Target Topic",
        body_xml='<p id="real_elem">Existing element.</p>',
    )
    _write_topic(
        repo / "ref_missing_file.dita",
        topic_id="ref_missing_file",
        title="Ref Missing File",
        body_xml='<p>See <xref href="missing.dita">Missing File</xref>.</p>',
    )
    _write_topic(
        repo / "ref_missing_elem.dita",
        topic_id="ref_missing_elem",
        title="Ref Missing Element",
        body_xml='<p>See <xref href="target.dita#target/missing_elem">Missing Elem</xref>.</p>',
    )
    _write_topic(
        repo / "ref_external.dita",
        topic_id="ref_external",
        title="External Ref",
        body_xml=(
            '<p>Visit <xref href="https://example.com/docs" '
            'scope="external" format="html">External Docs</xref>.</p>'
        ),
    )
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        topic_hrefs=[
            "target.dita",
            "ref_missing_file.dita",
            "ref_missing_elem.dita",
            "ref_external.dita",
        ],
    )

    report = validate_repo(repo)
    assert report.valid is False

    broken_xrefs = [i for i in report.issues if _code_value(i.code) == "broken_xref"]
    assert len(broken_xrefs) == 2
    assert any("ref_missing_file.dita" in i.file_path for i in broken_xrefs)
    assert any("ref_missing_elem.dita" in i.file_path for i in broken_xrefs)
    assert not any("ref_external.dita" in i.file_path for i in report.issues)


def test_external_https_xref_does_not_fail(tmp_path: Path) -> None:
    """External https:// xrefs must not trigger broken_xref failures."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "external_xref_repo"
    _write_topic(
        repo / "links.dita",
        topic_id="links",
        title="External Links",
        body_xml=(
            '<p><xref href="https://docs.example.com/v3" scope="external" format="html">Docs</xref></p>'
            '<p><xref href="https://status.example.com">Status</xref></p>'
        ),
    )
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        topic_hrefs=["links.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is True
    assert report.issues == []


# ---------------------------------------------------------------------------
# 4. Deprecated topic in active map fails (while archive map passes)
# ---------------------------------------------------------------------------


def test_deprecated_topic_in_active_map_fails(tmp_path: Path) -> None:
    """Active map referencing a topic with status='deprecated' fails with deprecated_in_active_map."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "deprecated_active_repo"
    _write_topic(
        repo / "old.dita",
        topic_id="old_topic",
        title="Old Topic",
        status="deprecated",
        root_status_attr="deprecated",
        body_xml="<p>Deprecated content.</p>",
    )
    _write_map(
        repo / "user-guide.ditamap",
        map_id="user_guide",
        title="User Guide",
        topic_hrefs=["old.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is False

    dep_issues = [
        i for i in report.issues if _code_value(i.code) == "deprecated_in_active_map"
    ]
    assert len(dep_issues) >= 1
    assert any("user-guide.ditamap" in i.file_path or "old.dita" in i.file_path for i in dep_issues)


def test_deprecated_root_attr_only_in_active_map_fails(tmp_path: Path) -> None:
    """Root status='deprecated' attribute without othermeta still triggers deprecated_in_active_map."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "deprecated_attr_repo"
    _write_topic(
        repo / "legacy.dita",
        topic_id="legacy",
        title="Legacy Topic",
        root_status_attr="deprecated",
        include_othermeta_status=False,
        body_xml="<p>Legacy content.</p>",
    )
    _write_map(
        repo / "active.ditamap",
        map_id="active",
        title="Active Guide",
        topic_hrefs=["legacy.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is False
    assert any(_code_value(i.code) == "deprecated_in_active_map" for i in report.issues)


def test_deprecated_topic_in_archive_map_only_passes(tmp_path: Path) -> None:
    """Archive map referencing a deprecated topic passes validation when active maps omit it."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "deprecated_archive_repo"
    _write_topic(
        repo / "current.dita",
        topic_id="current",
        title="Current Topic",
        status="published",
        body_xml="<p>Current docs.</p>",
    )
    _write_topic(
        repo / "old.dita",
        topic_id="old_topic",
        title="Old Topic",
        version="2.0",
        status="deprecated",
        root_status_attr="deprecated",
        body_xml="<p>Archived deprecated content.</p>",
    )
    _write_map(
        repo / "user-guide.ditamap",
        map_id="user_guide",
        title="User Guide",
        topic_hrefs=["current.dita"],
    )
    _write_map(
        repo / "archive-2.0.ditamap",
        map_id="archive_2_0",
        title="Archive 2.0",
        version="2.0",
        topic_hrefs=["old.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is True
    assert report.issues == []


# ---------------------------------------------------------------------------
# 5. Undefined keyref fails
# ---------------------------------------------------------------------------


def test_undefined_keyref_fails(tmp_path: Path) -> None:
    """Topic using an undefined keyref fails with undefined_keyref while defined keyref passes."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "undefined_keyref_repo"
    _write_topic(
        repo / "topic.dita",
        topic_id="topic_keyref",
        title="Keyref Test",
        body_xml=(
            '<p>Defined: <ph keyref="known-key"/>.</p>'
            '<p>Missing: <ph keyref="nonexistent-key"/>.</p>'
        ),
    )
    keydefs_xml = """
  <keydef keys="known-key">
    <topicmeta>
      <keywords>
        <keyword>NimbusX</keyword>
      </keywords>
    </topicmeta>
  </keydef>"""
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        keydefs_xml=keydefs_xml,
        topic_hrefs=["topic.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is False

    keyref_issues = [i for i in report.issues if _code_value(i.code) == "undefined_keyref"]
    assert len(keyref_issues) == 1
    assert "topic.dita" in keyref_issues[0].file_path
    assert "nonexistent-key" in keyref_issues[0].message


# ---------------------------------------------------------------------------
# 6. Missing conref element ID fails
# ---------------------------------------------------------------------------


def test_missing_conref_element_id_fails(tmp_path: Path) -> None:
    """Conref targeting a missing element ID fails with missing_conref_id."""
    from docgraph.validator import validate_repo

    repo = tmp_path / "missing_conref_repo"
    _write_topic(
        repo / "shared.dita",
        topic_id="shared",
        title="Shared Snippets",
        body_xml='<note id="real_note">Real shared note.</note>',
    )
    _write_topic(
        repo / "consumer.dita",
        topic_id="consumer",
        title="Consumer Topic",
        body_xml='<note conref="shared.dita#shared/does_not_exist"/>',
    )
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        topic_hrefs=["shared.dita", "consumer.dita"],
    )

    report = validate_repo(repo)
    assert report.valid is False

    conref_issues = [i for i in report.issues if _code_value(i.code) == "missing_conref_id"]
    assert len(conref_issues) == 1
    assert "consumer.dita" in conref_issues[0].file_path
    assert "does_not_exist" in conref_issues[0].message


# ---------------------------------------------------------------------------
# 7. File hash unchanged during edit else abort (ConcurrentEditError)
# ---------------------------------------------------------------------------


def test_capture_and_verify_file_hashes_raises_concurrent_edit_error(tmp_path: Path) -> None:
    """verify_file_hashes passes when files match and raises ConcurrentEditError after external edit."""
    from docgraph.validator import (
        ConcurrentEditError,
        capture_file_hashes,
        compute_sha256,
        verify_file_hashes,
    )

    repo = _build_valid_repo(tmp_path / "hash_repo")
    target_paths = sorted(
        p for p in repo.rglob("*") if p.is_file() and p.suffix.lower() in {".dita", ".ditamap"}
    )
    hashes = capture_file_hashes(target_paths, root_dir=repo)

    assert isinstance(hashes, dict)
    assert "install.dita" in hashes
    assert hashes["install.dita"] == compute_sha256(repo / "install.dita")

    # Unmodified files pass verification cleanly
    verify_file_hashes(hashes, root_dir=repo)

    # Modify a file externally -> must raise ConcurrentEditError
    install_path = repo / "install.dita"
    install_path.write_text(
        install_path.read_text(encoding="utf-8") + "\n<!-- external modification -->\n",
        encoding="utf-8",
    )

    with pytest.raises(ConcurrentEditError):
        verify_file_hashes(hashes, root_dir=repo)


def test_edit_safety_guard_detects_external_modification(tmp_path: Path) -> None:
    """EditSafetyGuard captures hashes and raises ConcurrentEditError on external edit."""
    from docgraph.validator import ConcurrentEditError, EditSafetyGuard

    repo = _build_valid_repo(tmp_path / "guard_repo")
    guard = EditSafetyGuard([repo / "install.dita", repo / "target.dita"], root_dir=repo)
    guard.verify_or_abort()

    target_path = repo / "target.dita"
    target_path.write_text(
        target_path.read_text(encoding="utf-8") + "\n<!-- concurrent edit -->\n",
        encoding="utf-8",
    )
    with pytest.raises(ConcurrentEditError):
        guard.verify_or_abort()


def test_deprecation_editor_aborts_on_concurrent_edit_leaving_files_uncorrupted(
    tmp_path: Path,
) -> None:
    """Deprecation editor aborts with ConcurrentEditError on hash mismatch without corrupting files."""
    from docgraph.editor import apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType
    from docgraph.validator import ConcurrentEditError, capture_file_hashes

    repo = tmp_path / "editor_dep_abort_repo"
    _write_topic(
        repo / "install-v2.dita",
        topic_id="install_v2",
        title="Install 2.0",
        version="2.0",
        body_xml="<p>Run <codeph>nimbusx-ctl setup</codeph>.</p>",
    )
    _write_topic(
        repo / "install-v3.dita",
        topic_id="install_v3",
        title="Install 3.0",
        version="3.0",
        body_xml="<p>Run <codeph>nimbusx-ctl init</codeph>.</p>",
    )
    _write_topic(
        repo / "quickstart.dita",
        topic_id="quickstart",
        title="Quickstart",
        version="3.0",
        body_xml='<p>See <xref href="install-v2.dita">Install 2.0</xref>.</p>',
    )
    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0 Guide",
        version="2.0",
        topic_hrefs=["install-v2.dita"],
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Guide",
        version="3.0",
        topic_hrefs=["install-v3.dita", "quickstart.dita"],
    )

    index_repo(repo)
    intent = ChangeIntent(
        change_id="CHG-ABORT-DEP",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        replacement_topic="install-v3.dita",
        eol_date="2026-12-31",
        action_mode="mode_b",
    )
    report = analyze_impact(intent, repo)

    target_paths = sorted(
        p for p in repo.rglob("*") if p.is_file() and p.suffix.lower() in {".dita", ".ditamap"}
    )
    hashes = capture_file_hashes(target_paths, root_dir=repo)

    # Simulate external edit to quickstart.dita after capturing hashes
    quickstart_path = repo / "quickstart.dita"
    quickstart_path.write_text(
        quickstart_path.read_text(encoding="utf-8") + "<!-- external edit -->\n",
        encoding="utf-8",
    )
    snapshot_before_abort = _snapshot_dita_bytes(repo)

    with pytest.raises(ConcurrentEditError):
        apply_change(
            repo,
            intent,
            report,
            dry_run=False,
            create_pr=False,
            expected_hashes=hashes,
        )

    assert _snapshot_dita_bytes(repo) == snapshot_before_abort
    assert not (repo / "archive-2.0.ditamap").exists()


def test_command_editor_aborts_on_concurrent_edit_leaving_files_uncorrupted(
    tmp_path: Path,
) -> None:
    """Command/terminology editor aborts with ConcurrentEditError on hash mismatch without partial writes."""
    from docgraph.editor import apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType
    from docgraph.validator import ConcurrentEditError, capture_file_hashes

    repo = tmp_path / "editor_cmd_abort_repo"
    _write_topic(
        repo / "install.dita",
        topic_id="install",
        title="Install",
        body_xml="<p>Run <codeph>nimbusx-cli init</codeph> to bootstrap.</p>",
    )
    keydefs_xml = """
  <keydef keys="cli-cmd">
    <topicmeta>
      <keywords>
        <keyword>nimbusx-cli</keyword>
      </keywords>
    </topicmeta>
  </keydef>"""
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="NimbusX 3.0 Guide",
        keydefs_xml=keydefs_xml,
        topic_hrefs=["install.dita"],
    )

    index_repo(repo)
    intent = ChangeIntent(
        change_id="CHG-ABORT-CMD",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="nimbusx-cli",
        new_command="nimbusxctl",
        action_mode="mode_b",
    )
    report = analyze_impact(intent, repo)

    target_paths = sorted(
        p for p in repo.rglob("*") if p.is_file() and p.suffix.lower() in {".dita", ".ditamap"}
    )
    hashes = capture_file_hashes(target_paths, root_dir=repo)

    # Simulate external edit to install.dita after capturing hashes
    install_path = repo / "install.dita"
    install_path.write_text(
        install_path.read_text(encoding="utf-8") + "<!-- external concurrent change -->\n",
        encoding="utf-8",
    )
    snapshot_before_abort = _snapshot_dita_bytes(repo)

    with pytest.raises(ConcurrentEditError):
        apply_change(
            repo,
            intent,
            report,
            dry_run=False,
            create_pr=False,
            expected_hashes=hashes,
        )

    assert _snapshot_dita_bytes(repo) == snapshot_before_abort


# ---------------------------------------------------------------------------
# 8. CLI `docgraph validate --repo <path>`
# ---------------------------------------------------------------------------


def test_cli_validate_exits_0_on_valid_repo(tmp_path: Path) -> None:
    """CLI `docgraph validate --repo <path>` exits 0 on a valid DITA repository."""
    from docgraph.cli.main import app

    repo = _build_valid_repo(tmp_path / "cli_valid_repo")
    runner = CliRunner()
    result = runner.invoke(app, ["validate", "--repo", str(repo)])

    assert result.exit_code == 0, result.output


def test_cli_validate_exits_1_on_broken_xref(tmp_path: Path) -> None:
    """CLI `docgraph validate --repo <path>` exits 1 when repo has a broken xref."""
    from docgraph.cli.main import app

    repo = tmp_path / "cli_broken_xref_repo"
    _write_topic(
        repo / "bad.dita",
        topic_id="bad",
        title="Broken Xref Topic",
        body_xml='<p>See <xref href="missing.dita">Missing</xref>.</p>',
    )
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        topic_hrefs=["bad.dita"],
    )

    runner = CliRunner()
    result = runner.invoke(app, ["validate", "--repo", str(repo)])

    assert result.exit_code == 1, result.output
    assert "broken_xref" in result.output.lower() or "missing.dita" in result.output.lower()


def test_cli_validate_exits_1_on_deprecated_in_active_map(tmp_path: Path) -> None:
    """CLI `docgraph validate --repo <path>` exits 1 when an active map references a deprecated topic."""
    from docgraph.cli.main import app

    repo = tmp_path / "cli_dep_active_repo"
    _write_topic(
        repo / "old.dita",
        topic_id="old",
        title="Old Topic",
        status="deprecated",
        root_status_attr="deprecated",
        body_xml="<p>Old content.</p>",
    )
    _write_map(
        repo / "guide.ditamap",
        map_id="guide",
        title="Guide",
        topic_hrefs=["old.dita"],
    )

    runner = CliRunner()
    result = runner.invoke(app, ["validate", "--repo", str(repo)])

    assert result.exit_code == 1, result.output
    assert "deprecated" in result.output.lower()
