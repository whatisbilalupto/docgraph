"""Phase 14 tests: hardening corner cases and V2 preparation."""

from __future__ import annotations

from pathlib import Path
import subprocess

from lxml import etree
import pytest

from docgraph.editor import (
    TopicReferencedError,
    apply_change,
    delete_topic,
    merge_topics_stub,
    rename_or_move_topic,
    split_topic_stub,
)
from docgraph.graph import GraphStore
from docgraph.impact import ImpactClassification, analyze_impact
from docgraph.indexer import index_repo
from docgraph.intent import (
    IntentValidationError,
    detect_conflicting_intents,
    parse_change_dict,
    parse_jira_ticket,
)
from docgraph.parser import parse_dita_file
from docgraph.placement import ApprovalRequiredError, suggest_placement
from docgraph.validator import ConcurrentEditError, capture_file_hashes

REPO_ROOT = Path(__file__).resolve().parent.parent


def _init_git(repo: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@docgraph.local"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "DocGraph Test"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)


def _write_topic(
    path: Path,
    topic_id: str,
    title: str,
    body: str,
    *,
    product: str = "NimbusX",
    version: str = "3.0",
    audience: str = "admin",
    status: str = "active",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">
<topic id="{topic_id}" product="{product}" status="{status}">
  <title>{title}</title>
  <shortdesc>{title} shortdesc.</shortdesc>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>{product}</prodname>
        <vrmlist><vrm version="{version}"/></vrmlist>
      </prodinfo>
      <audience type="{audience}"/>
      <othermeta name="status" content="{status}"/>
    </metadata>
  </prolog>
  <body>{body}</body>
</topic>
""",
        encoding="utf-8",
    )
    return path


def _write_map(path: Path, map_id: str, title: str, hrefs: list[str], extra: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    refs = "\n  ".join(f'<topicref href="{h}"/>' for h in hrefs)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">
<map id="{map_id}">
  <title>{title}</title>
  {extra}
  {refs}
</map>
""",
        encoding="utf-8",
    )
    return path


def test_shared_v2_v3_not_deprecated(tmp_path: Path) -> None:
    """Shared topic referenced in both v2 and v3 maps must never be deprecated."""
    _write_topic(tmp_path / "install-v2.dita", "install_v2", "Install v2", "<p>v2</p>", version="2.0")
    _write_topic(tmp_path / "install-v3.dita", "install_v3", "Install v3", "<p>v3</p>", version="3.0")
    _write_topic(tmp_path / "shared.dita", "shared", "Shared Prereqs", "<p>Shared</p>", version="3.0")
    _write_map(
        tmp_path / "map_v2.ditamap",
        "map_v2",
        "NimbusX 2.0",
        ["install-v2.dita", "shared.dita"],
        '<topicmeta><prodinfo><prodname>NimbusX</prodname><vrmlist><vrm version="2.0"/></vrmlist></prodinfo></topicmeta>',
    )
    _write_map(
        tmp_path / "map_v3.ditamap",
        "map_v3",
        "NimbusX 3.0",
        ["install-v3.dita", "shared.dita"],
        '<topicmeta><prodinfo><prodname>NimbusX</prodname><vrmlist><vrm version="3.0"/></vrmlist></prodinfo></topicmeta>',
    )

    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)
    intent = parse_change_dict(
        {
            "change_id": "H-01",
            "type": "deprecate",
            "product": "NimbusX",
            "version": "2.0",
            "replacement_version": "3.0",
            "replacement_topic": "install-v3.dita",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)

    by_fp = {t.file_path: t for t in report.impacted_topics}
    assert by_fp["install-v2.dita"].deprecate is True
    assert by_fp["shared.dita"].is_shared is True
    assert by_fp["shared.dita"].deprecate is False


def test_deprecate_no_replacement_fails() -> None:
    """Deprecating without replacement_version must raise IntentValidationError."""
    with pytest.raises(IntentValidationError, match="Replacement required"):
        parse_change_dict(
            {
                "change_id": "H-02",
                "type": "deprecate",
                "product": "NimbusX",
                "version": "2.0",
            }
        )


def test_conref_chain_transitive_flagged(tmp_path: Path) -> None:
    """Transitive conref chain A->B->C is discovered and flagged for human review."""
    _write_topic(tmp_path / "a.dita", "a", "Topic A", '<p conref="b.dita#b/frag"/>', version="2.0")
    _write_topic(tmp_path / "b.dita", "b", "Topic B", '<p id="frag">B <ph conref="c.dita#c/leaf"/></p>', version="3.0")
    _write_topic(tmp_path / "c.dita", "c", "Topic C", '<ph id="leaf">Leaf</ph>', version="3.0")
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-03",
            "type": "deprecate",
            "product": "NimbusX",
            "version": "2.0",
            "replacement_version": "3.0",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)

    by_fp = {t.file_path: t for t in report.impacted_topics}
    assert {"a.dita", "b.dita", "c.dita"} <= set(by_fp)
    assert by_fp["b.dita"].conref_flagged is True
    assert by_fp["c.dita"].conref_flagged is True


def test_key_per_map_resolution(tmp_path: Path) -> None:
    """Same key name defined differently in v2 vs v3 maps resolves per map/version."""
    _write_topic(tmp_path / "t2.dita", "t2", "T2", '<p><ph keyref="cli-flag"/></p>', version="2.0")
    _write_topic(tmp_path / "t3.dita", "t3", "T3", '<p><ph keyref="cli-flag"/></p>', version="3.0")
    _write_map(
        tmp_path / "map_v2.ditamap",
        "map_v2",
        "NimbusX 2.0",
        ["t2.dita"],
        '<topicmeta><prodinfo><prodname>NimbusX</prodname><vrmlist><vrm version="2.0"/></vrmlist></prodinfo></topicmeta>'
        '<keydef keys="cli-flag"><topicmeta><keywords><keyword>--output</keyword></keywords></topicmeta></keydef>',
    )
    _write_map(
        tmp_path / "map_v3.ditamap",
        "map_v3",
        "NimbusX 3.0",
        ["t3.dita"],
        '<topicmeta><prodinfo><prodname>NimbusX</prodname><vrmlist><vrm version="3.0"/></vrmlist></prodinfo></topicmeta>'
        '<keydef keys="cli-flag"><topicmeta><keywords><keyword>--format</keyword></keywords></topicmeta></keydef>',
    )
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    with GraphStore(db) as store:
        keys = store.get_keys(key_name="cli-flag")
    by_ver = {k["version"]: k["value"] for k in keys}
    assert by_ver["2.0"] == "--output"
    assert by_ver["3.0"] == "--format"


def test_copy_paste_drift_duplicate_vs_distinct(tmp_path: Path) -> None:
    """Near-identical copy (>0.85) is blocked; drifted/distinct topic (<0.85) is allowed."""
    _write_topic(
        tmp_path / "existing.dita",
        "existing",
        "Install NimbusX on Kubernetes",
        "<p>Run kubectl apply -f nimbusx.yaml and verify pods are running in production.</p>",
        version="3.0",
    )
    _write_map(tmp_path / "guide_v3.ditamap", "guide_v3", "NimbusX 3.0 Admin", ["existing.dita"])
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    dup = _write_topic(
        tmp_path / "dup.dita",
        "dup",
        "Install NimbusX on Kubernetes",
        "<p>Run kubectl apply -f nimbusx.yaml and verify pods are running in production.</p>",
        version="3.0",
    )
    drifted = _write_topic(
        tmp_path / "drifted.dita",
        "drifted",
        "Configure Storage Volumes for Backups",
        "<p>Attach encrypted S3 object buckets and schedule nightly snapshot retention policies.</p>",
        version="3.0",
    )

    with GraphStore(db) as store:
        p_dup = suggest_placement(store, dup, repo_path=tmp_path)
        p_drift = suggest_placement(store, drifted, repo_path=tmp_path)

    assert p_dup.blocked is True and p_dup.status == "blocked_duplicate"
    assert p_drift.blocked is False and p_drift.status == "proposed"


def test_circular_xref_and_conref_terminates(tmp_path: Path) -> None:
    """Circular A <-> B xrefs terminate cleanly in impact analysis."""
    _write_topic(tmp_path / "a.dita", "a", "A", '<p><xref href="b.dita">B</xref></p>', version="2.0")
    _write_topic(tmp_path / "b.dita", "b", "B", '<p><xref href="a.dita">A</xref></p>', version="3.0")
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-06",
            "type": "deprecate",
            "product": "NimbusX",
            "version": "2.0",
            "replacement_version": "3.0",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)
    assert {t.file_path for t in report.impacted_topics} == {"a.dita", "b.dita"}


def test_screenshot_alt_text_needs_screenshot(tmp_path: Path) -> None:
    """Image alt-text referencing changed command is classified needs-screenshot."""
    _write_topic(
        tmp_path / "shot.dita",
        "shot",
        "CLI Screenshot",
        '<p><image href="cli.png" alt="nimbusx deploy --output json"/></p>',
        version="2.0",
    )
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)
    intent = parse_change_dict(
        {
            "change_id": "H-07",
            "type": "command_change",
            "product": "NimbusX",
            "version": "2.0",
            "old_command": "--output",
            "new_command": "--format",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)
    assert report.impacted_topics[0].classification == ImpactClassification.NEEDS_SCREENSHOT


def test_vague_jira_asks_clarifying_questions() -> None:
    """Vague Jira ticket without product/version raises IntentValidationError with questions."""
    with pytest.raises(IntentValidationError) as exc_info:
        parse_jira_ticket({"key": "DOC-999", "summary": "Update docs please"})
    assert len(exc_info.value.questions) >= 2


def test_conflicting_tickets_detected() -> None:
    """detect_conflicting_intents flags conflicting commands and replacements."""
    i1 = parse_change_dict(
        {
            "change_id": "DOC-1",
            "type": "command_change",
            "product": "NimbusX",
            "version": "3.0",
            "old_command": "--output",
            "new_command": "--format",
        }
    )
    i2 = parse_change_dict(
        {
            "change_id": "DOC-2",
            "type": "command_change",
            "product": "NimbusX",
            "version": "3.0",
            "old_command": "--output",
            "new_command": "--fmt",
        }
    )
    conflicts = detect_conflicting_intents([i1, i2])
    assert len(conflicts) == 1
    assert conflicts[0]["conflict_type"] == "conflicting_command_target"


def test_huge_pr_split_over_100_files(tmp_path: Path) -> None:
    """105 impacted files split into 3 PR batches, each <= 50 files."""
    for i in range(105):
        _write_topic(tmp_path / f"v2-{i:03d}.dita", f"v2_{i:03d}", f"V2 Topic {i}", "<p>Old</p>", version="2.0")
    _write_map(tmp_path / "map_v2.ditamap", "map_v2", "V2", [f"v2-{i:03d}.dita" for i in range(105)])
    _init_git(tmp_path)
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-HUGE",
            "type": "deprecate",
            "product": "NimbusX",
            "version": "2.0",
            "replacement_version": "3.0",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)
    res = apply_change(tmp_path, intent, report, max_pr_files=50)
    assert len(res.prs) == 3
    assert all(len(pr.files) <= 50 for pr in res.prs)


def test_partial_approval_only_edits_approved_files(tmp_path: Path) -> None:
    """Passing rejected_files/approved_files modifies only approved files."""
    t1 = _write_topic(tmp_path / "t1.dita", "t1", "T1", "<p><codeph>--output</codeph></p>", version="2.0")
    t2 = _write_topic(tmp_path / "t2.dita", "t2", "T2", "<p><codeph>--output</codeph></p>", version="2.0")
    _init_git(tmp_path)
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-PART",
            "type": "command_change",
            "product": "NimbusX",
            "version": "2.0",
            "old_command": "--output",
            "new_command": "--format",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)

    res = apply_change(tmp_path, intent, report, rejected_files=["t2.dita"])
    assert "t1.dita" in res.modified_files
    assert "t2.dita" not in res.modified_files
    assert "--format" in t1.read_text(encoding="utf-8")
    assert "--output" in t2.read_text(encoding="utf-8")


def test_branch_handling_never_commits_to_main(tmp_path: Path) -> None:
    """PR creation never commits directly to main."""
    _write_topic(tmp_path / "t1.dita", "t1", "T1", "<p><codeph>--output</codeph></p>", version="2.0")
    _init_git(tmp_path)
    main_before = subprocess.check_output(["git", "rev-parse", "main"], cwd=tmp_path, text=True).strip()
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-BR",
            "type": "command_change",
            "product": "NimbusX",
            "version": "2.0",
            "old_command": "--output",
            "new_command": "--format",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)
    res = apply_change(tmp_path, intent, report)
    main_after = subprocess.check_output(["git", "rev-parse", "main"], cwd=tmp_path, text=True).strip()
    assert main_before == main_after
    assert len(res.prs) == 1 and res.prs[0].branch_name != "main"


def test_product_rename_excludes_archived_topics(tmp_path: Path) -> None:
    """product_rename updates active topics and leaves archived topics untouched."""
    active = _write_topic(tmp_path / "active.dita", "act", "NimbusX Guide", "<p>Use NimbusX CLI.</p>", status="active")
    archived = _write_topic(
        tmp_path / "old.dita", "old", "NimbusX Legacy", "<p>Use NimbusX 1.0.</p>", status="archived"
    )
    _init_git(tmp_path)
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-REN",
            "type": "product_rename",
            "product": "NimbusX",
            "version": "3.0",
            "new_product": "CloudCore",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)
    res = apply_change(tmp_path, intent, report)
    assert "active.dita" in res.modified_files
    assert "old.dita" not in res.modified_files
    assert "CloudCore" in active.read_text(encoding="utf-8")
    assert "CloudCore" not in archived.read_text(encoding="utf-8")


def test_version_bump_excludes_changelog_topics(tmp_path: Path) -> None:
    """version_bump updates active topics and excludes changelog/release-notes."""
    active = _write_topic(tmp_path / "guide.dita", "guide", "Guide", "<p>Setup</p>", version="3.0")
    changelog = _write_topic(tmp_path / "changelog.dita", "chg", "Changelog", "<p>v3.0 notes</p>", version="3.0")
    _init_git(tmp_path)
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    intent = parse_change_dict(
        {
            "change_id": "H-BUMP",
            "type": "version_bump",
            "product": "NimbusX",
            "version": "3.0",
            "replacement_version": "3.1",
        }
    )
    with GraphStore(db) as store:
        report = analyze_impact(store, intent, repo_path=tmp_path)
    res = apply_change(tmp_path, intent, report)
    assert "guide.dita" in res.modified_files
    assert "changelog.dita" not in res.modified_files
    assert parse_dita_file(active).version == "3.1"
    assert parse_dita_file(changelog).version == "3.0"


def test_rename_move_file_updates_hrefs_and_flags_conrefs(tmp_path: Path) -> None:
    """Moving a topic updates xrefs/topicrefs and flags conrefs without auto-editing them."""
    _write_topic(tmp_path / "old-dir" / "target.dita", "target", "Target", '<p id="p1">Text</p>')
    xref_src = _write_topic(
        tmp_path / "guide" / "ref.dita",
        "ref",
        "Ref",
        '<p><xref href="../old-dir/target.dita">Target</xref></p>',
    )
    conref_src = _write_topic(
        tmp_path / "guide" / "conref.dita",
        "cref",
        "Conref",
        '<p conref="../old-dir/target.dita#target/p1"/>',
    )
    _write_map(tmp_path / "map.ditamap", "m1", "Map", ["old-dir/target.dita", "guide/ref.dita"])
    _init_git(tmp_path)

    with pytest.raises(ApprovalRequiredError):
        rename_or_move_topic(tmp_path, "old-dir/target.dita", "new-dir/target.dita", approved=False)

    res = rename_or_move_topic(tmp_path, "old-dir/target.dita", "new-dir/target.dita", approved=True)
    assert (tmp_path / "new-dir" / "target.dita").exists()
    assert not (tmp_path / "old-dir" / "target.dita").exists()
    assert "../new-dir/target.dita" in xref_src.read_text(encoding="utf-8")
    assert "../old-dir/target.dita#target/p1" in conref_src.read_text(encoding="utf-8")
    assert len(res.flagged_conrefs) == 1


def test_delete_topic_blocked_if_referenced_and_allowed_if_unreferenced(tmp_path: Path) -> None:
    """Deleting a referenced topic is blocked; unreferenced topic can be deleted with approval."""
    _write_topic(tmp_path / "used.dita", "used", "Used", "<p>Used</p>")
    _write_topic(tmp_path / "caller.dita", "caller", "Caller", '<p><xref href="used.dita">U</xref></p>')
    unused = _write_topic(tmp_path / "unused.dita", "unused", "Unused", "<p>Unused</p>")
    _init_git(tmp_path)
    db = tmp_path / ".docgraph" / "docgraph.db"
    index_repo(tmp_path, db_path=db)

    with GraphStore(db) as store:
        with pytest.raises(TopicReferencedError):
            delete_topic(tmp_path, store, "used.dita", approved=True)
        res = delete_topic(tmp_path, store, "unused.dita", approved=True)
    assert res.counts["total_files_changed"] == 1
    assert not unused.exists()


def test_split_merge_stubs_and_v2_roadmap_exists() -> None:
    """V2 split/merge stubs return structured proposals and V2_ROADMAP.md exists."""
    s = split_topic_stub("big-topic.dita", ["Part 1", "Part 2"])
    m = merge_topics_stub(["a.dita", "b.dita"], "Merged Topic")
    assert s.planned_for == "v2" and s.operation == "split"
    assert m.planned_for == "v2" and m.operation == "merge"
    roadmap = REPO_ROOT / "V2_ROADMAP.md"
    assert roadmap.is_file() and "V2" in roadmap.read_text(encoding="utf-8")
