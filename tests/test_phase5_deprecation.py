"""Phase 5 Deprecation Mode B, safe XML patching, PR splitting, and CLI apply tests."""

from __future__ import annotations

import hashlib
import inspect
from pathlib import Path
import subprocess
from typing import Any

from lxml import etree
import pytest
from typer.testing import CliRunner


def _run_git(repo_path: Path, *args: str) -> str:
    """Run a git command inside repo_path and return stripped stdout."""
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_path,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.stdout.strip()


def _init_git_repo(repo_path: Path) -> None:
    """Initialize a git repo on branch 'main' with local user config."""
    repo_path.mkdir(parents=True, exist_ok=True)
    _run_git(repo_path, "init")
    _run_git(repo_path, "branch", "-M", "main")
    _run_git(repo_path, "config", "user.email", "docgraph-test@example.com")
    _run_git(repo_path, "config", "user.name", "DocGraph Test")
    (repo_path / ".gitignore").write_text(".docgraph/\n", encoding="utf-8")


def _commit_all(repo_path: Path, message: str = "Initial corpus") -> str:
    """Stage all files, commit, and return the resulting HEAD SHA."""
    _run_git(repo_path, "add", "-A")
    _run_git(repo_path, "commit", "-m", message)
    return _run_git(repo_path, "rev-parse", "main")


def _snapshot_tree_hashes(repo_path: Path) -> dict[str, str]:
    """Return relative POSIX path -> SHA-256 hex digest for tracked/corpus files."""
    snapshot: dict[str, str] = {}
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path).as_posix()
        if rel.startswith(".git/") or rel.startswith(".docgraph/"):
            continue
        snapshot[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def _write_topic(
    path: Path,
    *,
    topic_id: str,
    title: str,
    body_xml: str,
    product: str = "NimbusX",
    version: str = "3.0",
    status: str = "published",
) -> Path:
    """Write a valid DITA topic XML file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<topic id="{topic_id}">
  <title>{title}</title>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>{product}</prodname>
        <vrmlist><vrm version="{version}"/></vrmlist>
      </prodinfo>
      <audience type="developer"/>
      <othermeta name="status" content="{status}"/>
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
    product: str = "NimbusX",
    version: str = "3.0",
) -> Path:
    """Write a valid DITA map XML file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    refs = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_hrefs)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<map id="{map_id}" title="{title}">
  <topicmeta>
    <prodinfo>
      <prodname>{product}</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
  </topicmeta>
  {refs}
</map>
""",
        encoding="utf-8",
    )
    return path


def _parse_xml(path: Path) -> etree._Element:
    """Parse an XML file using a hardened lxml parser and return root element."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    return etree.parse(str(path), parser).getroot()


def _localname(el: etree._Element) -> str:
    """Return local XML tag name without namespace prefix."""
    return etree.QName(el.tag).localname


def _get_othermeta(root: etree._Element) -> dict[str, str]:
    """Extract name->content mapping from all <othermeta> elements."""
    meta: dict[str, str] = {}
    for el in root.iter():
        if isinstance(el.tag, str) and _localname(el) == "othermeta":
            name = (el.attrib.get("name") or "").strip()
            if name:
                meta[name] = (el.attrib.get("content") or "").strip()
    return meta


def _get_topicref_hrefs(map_root: etree._Element) -> list[str]:
    """Extract all @href attributes from <topicref> elements in a map."""
    return [
        (el.attrib.get("href") or "").strip()
        for el in map_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "topicref" and el.attrib.get("href")
    ]


def _setup_demo_repo(repo: Path) -> str:
    """Create the Phase 5 demo git repo and commit on 'main'. Return initial main SHA."""
    _init_git_repo(repo)

    _write_topic(
        repo / "install-v2.dita",
        topic_id="install_v2",
        title="Installing NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        body_xml="<p>Follow these legacy steps to install NimbusX 2.0 on Linux.</p>",
    )
    _write_topic(
        repo / "install-v3.dita",
        topic_id="install_v3",
        title="Installing NimbusX 3.0",
        product="NimbusX",
        version="3.0",
        body_xml="<p>Follow these steps to install NimbusX 3.0 on Linux.</p>",
    )
    _write_topic(
        repo / "v2_snippet.dita",
        topic_id="v2_snippet",
        title="NimbusX 2.0 Reusable Snippet",
        product="NimbusX",
        version="2.0",
        body_xml='<note id="legacy_note" type="note">Legacy NimbusX 2.0 configuration hint.</note>',
    )
    _write_topic(
        repo / "quickstart.dita",
        topic_id="quickstart",
        title="NimbusX 3.0 Quickstart",
        product="NimbusX",
        version="3.0",
        body_xml='<p>First complete <xref href="install-v2.dita">Installing NimbusX 2.0</xref>.</p>',
    )
    _write_topic(
        repo / "troubleshoot.dita",
        topic_id="troubleshoot",
        title="Troubleshooting NimbusX 3.0",
        product="NimbusX",
        version="3.0",
        body_xml=(
            '<note id="ts_shared_warn" conref="shared.dita#shared/warn"/>'
            '<note id="ts_v2_warn" conref="v2_snippet.dita#v2_snippet/legacy_note"/>'
            "<p>Check server logs when startup fails.</p>"
        ),
    )
    _write_topic(
        repo / "shared.dita",
        topic_id="shared",
        title="Shared NimbusX Safety Notices",
        product="NimbusX",
        version="3.0",
        body_xml='<note id="warn" type="warning">Always back up your cluster before upgrading.</note>',
    )
    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0 Guide",
        product="NimbusX",
        version="2.0",
        topic_hrefs=["install-v2.dita", "shared.dita"],
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Guide",
        product="NimbusX",
        version="3.0",
        topic_hrefs=[
            "install-v3.dita",
            "quickstart.dita",
            "troubleshoot.dita",
            "shared.dita",
        ],
    )

    return _commit_all(repo, "Initial NimbusX v2 and v3 DITA corpus")


def _call_editor_fn(
    fn: Any,
    *,
    intent: Any,
    report: Any,
    repo_path: Path,
    dry_run: bool,
) -> Any:
    """Invoke apply_deprecation_mode_b or apply_change compatibly with its signature."""
    sig = inspect.signature(fn)
    params = sig.parameters
    kwargs: dict[str, Any] = {}

    if "intent" in params:
        kwargs["intent"] = intent
    elif "change_intent" in params:
        kwargs["change_intent"] = intent

    if "impact_report" in params:
        kwargs["impact_report"] = report
    elif "report" in params:
        kwargs["report"] = report

    if "repo_path" in params:
        kwargs["repo_path"] = repo_path
    elif "repo" in params:
        kwargs["repo"] = repo_path

    if "dry_run" in params:
        kwargs["dry_run"] = dry_run

    return fn(**kwargs)


def _batch_branch_name(batch: Any) -> str:
    """Extract the git branch name from a PRBatch instance."""
    for attr in ("branch_name", "branch", "name"):
        val = getattr(batch, attr, None)
        if val:
            return str(val)
    raise AssertionError(f"PRBatch has no branch_name/branch attribute: {batch!r}")


def _batch_files(batch: Any) -> list[str]:
    """Extract the file list from a PRBatch instance."""
    for attr in ("files", "changed_files", "paths"):
        val = getattr(batch, attr, None)
        if val is not None:
            return [str(item) for item in val]
    raise AssertionError(f"PRBatch has no files attribute: {batch!r}")


# ---------------------------------------------------------------------------
# 0. Exports contract
# ---------------------------------------------------------------------------


def test_editor_package_exports() -> None:
    """docgraph.editor must export all Phase 5 functions and data models."""
    from docgraph.editor import (
        ApplyResult,
        FixedXref,
        FlaggedConref,
        PRBatch,
        apply_change,
        apply_deprecation_mode_b,
    )

    assert callable(apply_change)
    assert callable(apply_deprecation_mode_b)
    assert ApplyResult is not None
    assert PRBatch is not None
    assert FixedXref is not None
    assert FlaggedConref is not None


# ---------------------------------------------------------------------------
# 1. Demo Deprecation Mode B end-to-end
# ---------------------------------------------------------------------------


def test_demo_deprecation_mode_b_end_to_end(tmp_path: Path) -> None:
    """Full Mode B deprecation flow: topic banner/meta, maps, archive, xrefs, conrefs, report, PR."""
    from docgraph.editor import ApplyResult, PRBatch, apply_deprecation_mode_b
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType
    from docgraph.parser import safe_parse_dita_file

    repo = tmp_path / "repo"
    main_sha_before = _setup_demo_repo(repo)
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-DEMO-20",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        replacement_topic="install-v3.dita",
        eol_date="2026-12-31",
        action_mode="mode_b",
    )
    report = analyze_impact(intent, repo)
    result = _call_editor_fn(
        apply_deprecation_mode_b,
        intent=intent,
        report=report,
        repo_path=repo,
        dry_run=False,
    )

    assert isinstance(result, ApplyResult)
    assert result.dry_run is False

    # 1a. File kept & valid XML with status="deprecated" and required othermeta tags
    install_v2_path = repo / "install-v2.dita"
    assert install_v2_path.is_file(), "Mode B must keep deprecated file on disk"
    v2_root = _parse_xml(install_v2_path)
    parsed_v2, parse_err = safe_parse_dita_file(install_v2_path, root_dir=repo)
    assert parse_err is None and parsed_v2 is not None
    assert parsed_v2.status == "deprecated"

    v2_meta = _get_othermeta(v2_root)
    assert (
        v2_root.attrib.get("status") == "deprecated" or v2_meta.get("status") == "deprecated"
    )
    assert v2_meta.get("deprecated-version") == "2.0"
    assert "install-v3.dita" in v2_meta.get("replaced-by", "")
    assert v2_meta.get("eol-date") == "2026-12-31"

    # 1b. Deprecation banner <note type="warning"> at top of <body> with <xref> to install-v3.dita
    body_el = next(
        (el for el in v2_root if isinstance(el.tag, str) and _localname(el) == "body"),
        None,
    )
    assert body_el is not None
    body_children = [el for el in body_el if isinstance(el.tag, str)]
    assert len(body_children) >= 1
    first_child = body_children[0]
    assert _localname(first_child) == "note"
    assert first_child.attrib.get("type") == "warning"
    banner_xrefs = [
        el
        for el in first_child.iter()
        if isinstance(el.tag, str) and _localname(el) == "xref"
    ]
    assert any("install-v3.dita" in (x.attrib.get("href") or "") for x in banner_xrefs)

    # 1c. Active maps clean: install-v2.dita removed, map_v3 keeps shared/v3 topics
    map_v2_root = _parse_xml(repo / "map_v2.ditamap")
    map_v2_hrefs = _get_topicref_hrefs(map_v2_root)
    assert all("install-v2.dita" not in href for href in map_v2_hrefs)
    assert any("shared.dita" in href for href in map_v2_hrefs)

    map_v3_root = _parse_xml(repo / "map_v3.ditamap")
    map_v3_hrefs = _get_topicref_hrefs(map_v3_root)
    assert all("install-v2.dita" not in href for href in map_v3_hrefs)
    assert any("shared.dita" in href for href in map_v3_hrefs)
    assert any("install-v3.dita" in href for href in map_v3_hrefs)
    assert any("quickstart.dita" in href for href in map_v3_hrefs)
    assert any("troubleshoot.dita" in href for href in map_v3_hrefs)

    # 1d. Archive map exists, parses cleanly, and references install-v2.dita
    archive_path = repo / "archive-2.0.ditamap"
    assert archive_path.is_file(), "Expected archive-2.0.ditamap to be created"
    archive_root = _parse_xml(archive_path)
    assert _localname(archive_root) == "map"
    archive_hrefs = _get_topicref_hrefs(archive_root)
    assert any("install-v2.dita" in href for href in archive_hrefs)

    # 1e. Shared topic NOT deprecated and no banner injected
    shared_root = _parse_xml(repo / "shared.dita")
    parsed_shared, shared_err = safe_parse_dita_file(repo / "shared.dita", root_dir=repo)
    assert shared_err is None and parsed_shared is not None
    assert parsed_shared.status != "deprecated"
    assert shared_root.attrib.get("status") != "deprecated"
    shared_meta = _get_othermeta(shared_root)
    assert "deprecated-version" not in shared_meta
    assert "eol-date" not in shared_meta
    shared_notes = [
        el for el in shared_root.iter() if isinstance(el.tag, str) and _localname(el) == "note"
    ]
    assert len(shared_notes) == 1
    assert shared_notes[0].attrib.get("id") == "warn"

    # 1f. Xref fixed in quickstart.dita
    quickstart_root = _parse_xml(repo / "quickstart.dita")
    qs_xrefs = [
        el.attrib.get("href", "")
        for el in quickstart_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "xref"
    ]
    assert any("install-v3.dita" in href for href in qs_xrefs)
    assert all("install-v2.dita" not in href for href in qs_xrefs)

    # 1g. Conref flagged (NOT auto-fixed)
    troubleshoot_root = _parse_xml(repo / "troubleshoot.dita")
    ts_conrefs = [
        (el.attrib.get("conref") or "")
        for el in troubleshoot_root.iter()
        if isinstance(el.tag, str) and el.attrib.get("conref")
    ]
    assert "shared.dita#shared/warn" in ts_conrefs
    assert "v2_snippet.dita#v2_snippet/legacy_note" in ts_conrefs
    assert len(result.flagged_conrefs) >= 1
    flagged_blob = " ".join(repr(item) for item in result.flagged_conrefs)
    assert "troubleshoot.dita" in flagged_blob
    assert "v2_snippet.dita" in flagged_blob

    # 1h. deprecation-report.md exists and matches result.counts
    report_path = repo / "deprecation-report.md"
    assert report_path.is_file(), "Expected deprecation-report.md to be generated"
    report_text = report_path.read_text(encoding="utf-8")
    assert "troubleshoot.dita" in report_text
    assert "v2_snippet.dita" in report_text

    assert isinstance(result.counts, dict)
    for key in ("deprecated", "xrefs_fixed", "conrefs_flagged", "maps_cleaned"):
        assert key in result.counts, f"Missing '{key}' in result.counts"
        assert isinstance(result.counts[key], int)
        assert result.counts[key] >= 1, f"Expected result.counts[{key!r}] >= 1"
        assert str(result.counts[key]) in report_text

    assert result.counts["conrefs_flagged"] == len(result.flagged_conrefs)
    assert result.counts["xrefs_fixed"] == len(result.fixed_xrefs)

    # 1i. PR branch created; main commit SHA completely unchanged; diff shows changes
    assert len(result.prs) >= 1
    assert all(isinstance(pr, PRBatch) for pr in result.prs)

    main_sha_after = _run_git(repo, "rev-parse", "main")
    assert main_sha_after == main_sha_before, "Editor must NEVER commit directly to main"

    pr_branch = _batch_branch_name(result.prs[0])
    assert pr_branch != "main"
    branches_output = _run_git(repo, "branch", "--list", pr_branch)
    assert pr_branch in branches_output

    diff_names = set(_run_git(repo, "diff", "--name-only", f"main..{pr_branch}").splitlines())
    assert "install-v2.dita" in diff_names
    assert "quickstart.dita" in diff_names
    assert "map_v2.ditamap" in diff_names
    assert "archive-2.0.ditamap" in diff_names
    assert "deprecation-report.md" in diff_names
    assert "shared.dita" not in diff_names


# ---------------------------------------------------------------------------
# 2. apply_change dispatcher
# ---------------------------------------------------------------------------


def test_apply_change_dispatches_deprecate_mode_b(tmp_path: Path) -> None:
    """apply_change dispatches ChangeType.DEPRECATE with action_mode='mode_b'."""
    from docgraph.editor import ApplyResult, apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    main_sha_before = _setup_demo_repo(repo)
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-DISPATCH-01",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        replacement_topic="install-v3.dita",
        eol_date="2026-12-31",
        action_mode="mode_b",
    )
    report = analyze_impact(intent, repo)
    result = _call_editor_fn(
        apply_change,
        intent=intent,
        report=report,
        repo_path=repo,
        dry_run=False,
    )

    assert isinstance(result, ApplyResult)
    assert result.counts["deprecated"] >= 1
    assert (repo / "archive-2.0.ditamap").is_file()
    assert (repo / "deprecation-report.md").is_file()
    assert _run_git(repo, "rev-parse", "main") == main_sha_before


# ---------------------------------------------------------------------------
# 3. Dry-run mode
# ---------------------------------------------------------------------------


def test_dry_run_leaves_repo_and_git_unmodified(tmp_path: Path) -> None:
    """dry_run=True returns planned counts/details without modifying disk or git."""
    from docgraph.editor import ApplyResult, apply_deprecation_mode_b
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    main_sha_before = _setup_demo_repo(repo)
    index_repo(repo)

    hashes_before = _snapshot_tree_hashes(repo)
    branches_before = _run_git(repo, "branch", "--list")

    intent = ChangeIntent(
        change_id="CHG-DRYRUN-01",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        replacement_topic="install-v3.dita",
        eol_date="2026-12-31",
        action_mode="mode_b",
    )
    report = analyze_impact(intent, repo)
    result = _call_editor_fn(
        apply_deprecation_mode_b,
        intent=intent,
        report=report,
        repo_path=repo,
        dry_run=True,
    )

    assert isinstance(result, ApplyResult)
    assert result.dry_run is True
    assert result.counts["deprecated"] >= 1
    assert result.counts["xrefs_fixed"] >= 1
    assert result.counts["conrefs_flagged"] >= 1
    assert result.counts["maps_cleaned"] >= 1
    assert len(result.flagged_conrefs) >= 1
    assert len(result.fixed_xrefs) >= 1

    # Verify zero filesystem or git mutations
    assert _snapshot_tree_hashes(repo) == hashes_before
    assert not (repo / "archive-2.0.ditamap").exists()
    assert not (repo / "deprecation-report.md").exists()
    assert _run_git(repo, "rev-parse", "main") == main_sha_before
    assert _run_git(repo, "branch", "--list") == branches_before
    assert _run_git(repo, "status", "--porcelain") == ""


# ---------------------------------------------------------------------------
# 4. PR splitting when > 50 files
# ---------------------------------------------------------------------------


def test_pr_splitting_over_50_files(tmp_path: Path) -> None:
    """When > 50 files are changed, Mode B splits commits into PR batches of <= 50 files."""
    from docgraph.editor import PRBatch, apply_deprecation_mode_b
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo_55"
    _init_git_repo(repo)

    v2_hrefs: list[str] = []
    for idx in range(1, 56):
        fname = f"v2_topic_{idx:02d}.dita"
        v2_hrefs.append(fname)
        _write_topic(
            repo / fname,
            topic_id=f"v2_topic_{idx:02d}",
            title=f"Legacy NimbusX 2.0 Topic {idx}",
            product="NimbusX",
            version="2.0",
            body_xml=f"<p>Legacy NimbusX 2.0 topic {idx} content.</p>",
        )

    _write_topic(
        repo / "install-v3.dita",
        topic_id="install_v3",
        title="Installing NimbusX 3.0",
        product="NimbusX",
        version="3.0",
        body_xml="<p>Current NimbusX 3.0 installation guide.</p>",
    )
    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        topic_hrefs=v2_hrefs,
    )

    main_sha_before = _commit_all(repo, "Initial 55 v2 topics")
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-SPLIT-55",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        replacement_topic="install-v3.dita",
        eol_date="2026-12-31",
        action_mode="mode_b",
    )
    report = analyze_impact(intent, repo)
    result = _call_editor_fn(
        apply_deprecation_mode_b,
        intent=intent,
        report=report,
        repo_path=repo,
        dry_run=False,
    )

    assert result.counts["deprecated"] == 55
    assert len(result.prs) >= 2, f"Expected >= 2 PR batches for >50 files, got {len(result.prs)}"
    assert _run_git(repo, "rev-parse", "main") == main_sha_before

    all_diff_files: set[str] = set()
    for batch in result.prs:
        assert isinstance(batch, PRBatch)
        batch_files = _batch_files(batch)
        assert 1 <= len(batch_files) <= 50, f"PRBatch exceeded 50 files: {len(batch_files)}"

        branch = _batch_branch_name(batch)
        assert branch != "main"
        diff_files = [
            line
            for line in _run_git(repo, "diff", "--name-only", f"main..{branch}").splitlines()
            if line.strip()
        ]
        assert 1 <= len(diff_files) <= 50, (
            f"Git diff on branch {branch!r} exceeded 50 files: {len(diff_files)}"
        )
        all_diff_files.update(diff_files)

    for fname in v2_hrefs:
        assert fname in all_diff_files, f"Expected {fname} in PR branch diffs"


# ---------------------------------------------------------------------------
# 5. CLI `docgraph apply --change change.yaml`
# ---------------------------------------------------------------------------


def test_cli_apply_dry_run_and_real_apply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI `docgraph apply --change change.yaml` supports --dry-run and real Mode B apply."""
    from docgraph.cli.main import app
    from docgraph.indexer import index_repo

    repo = tmp_path / "repo"
    main_sha_before = _setup_demo_repo(repo)
    index_repo(repo)

    change_yaml = tmp_path / "change.yaml"
    change_yaml.write_text(
        """change_id: CHG-CLI-APPLY
change_type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: install-v3.dita
eol_date: "2026-12-31"
action_mode: mode_b
""",
        encoding="utf-8",
    )

    hashes_before = _snapshot_tree_hashes(repo)
    branches_before = _run_git(repo, "branch", "--list")

    monkeypatch.chdir(repo)
    runner = CliRunner()

    # Dry-run via CLI
    dry_res = runner.invoke(
        app,
        ["apply", "--change", str(change_yaml), "--dry-run"],
    )
    assert dry_res.exit_code == 0, dry_res.output
    assert _snapshot_tree_hashes(repo) == hashes_before
    assert not (repo / "archive-2.0.ditamap").exists()
    assert not (repo / "deprecation-report.md").exists()
    assert _run_git(repo, "rev-parse", "main") == main_sha_before
    assert _run_git(repo, "branch", "--list") == branches_before

    # Real apply via CLI
    real_res = runner.invoke(
        app,
        ["apply", "--change", str(change_yaml)],
    )
    assert real_res.exit_code == 0, real_res.output
    assert (repo / "archive-2.0.ditamap").is_file()
    assert (repo / "deprecation-report.md").is_file()
    assert _run_git(repo, "rev-parse", "main") == main_sha_before

    v2_root = _parse_xml(repo / "install-v2.dita")
    v2_meta = _get_othermeta(v2_root)
    assert v2_root.attrib.get("status") == "deprecated" or v2_meta.get("status") == "deprecated"
    assert v2_meta.get("eol-date") == "2026-12-31"

    qs_root = _parse_xml(repo / "quickstart.dita")
    qs_hrefs = [
        el.attrib.get("href", "")
        for el in qs_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "xref"
    ]
    assert any("install-v3.dita" in h for h in qs_hrefs)

    ts_root = _parse_xml(repo / "troubleshoot.dita")
    ts_conrefs = [
        el.attrib.get("conref", "")
        for el in ts_root.iter()
        if isinstance(el.tag, str) and el.attrib.get("conref")
    ]
    assert "v2_snippet.dita#v2_snippet/legacy_note" in ts_conrefs
