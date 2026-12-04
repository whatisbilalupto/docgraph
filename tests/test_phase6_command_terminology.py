"""Phase 6 command_change and terminology_change impact + editor + CLI tests."""

from __future__ import annotations

import hashlib
import json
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
    """Stage all files, commit, and return the resulting main HEAD SHA."""
    _run_git(repo_path, "add", "-A")
    _run_git(repo_path, "commit", "-m", message)
    return _run_git(repo_path, "rev-parse", "main")


def _snapshot_tree_hashes(repo_path: Path) -> dict[str, str]:
    """Return relative POSIX path -> SHA-256 hex digest for corpus files."""
    snapshot: dict[str, str] = {}
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path).as_posix()
        if rel.startswith(".git/") or rel.startswith(".docgraph/"):
            continue
        snapshot[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def _write_xml_topic(
    path: Path,
    *,
    root_tag: str = "topic",
    topic_id: str,
    title: str,
    body_tag: str = "body",
    body_xml: str,
    product: str = "NimbusX",
    version: str = "3.0",
    status: str = "published",
) -> Path:
    """Write a valid DITA topic/task/troubleshooting XML file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<{root_tag} id="{topic_id}">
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
  <{body_tag}>
    {body_xml}
  </{body_tag}>
</{root_tag}>
""",
        encoding="utf-8",
    )
    return path


def _write_map_with_keydefs(
    path: Path,
    *,
    map_id: str,
    title: str,
    topic_hrefs: list[str],
    keydefs_xml: str = "",
    product: str = "NimbusX",
    version: str = "3.0",
) -> Path:
    """Write a valid DITA map XML file with optional <keydef> elements."""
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
  {keydefs_xml}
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


def _classification_value(classification: Any) -> str:
    """Normalize an ImpactClassification enum or string to its lowercase string value."""
    if hasattr(classification, "value"):
        return str(classification.value)
    return str(classification)


def _field(obj: Any, *names: str) -> Any:
    """Read the first matching attribute or dict key from obj."""
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            return getattr(obj, name)
    raise AssertionError(f"Object {obj!r} missing any of fields {names}")


def _find_topic_record(report: Any, suffix: str) -> Any:
    """Find an ImpactedTopic in report.impacted_topics by file_path suffix."""
    norm_suffix = suffix.replace("\\", "/")
    for item in report.impacted_topics:
        fp = str(item.file_path).replace("\\", "/")
        if fp == norm_suffix or fp.endswith(f"/{norm_suffix}") or fp.endswith(norm_suffix):
            return item
    raise AssertionError(
        f"Expected '{suffix}' in report.impacted_topics, got "
        f"{[t.file_path for t in report.impacted_topics]}"
    )


def _setup_five_place_command_repo(repo: Path) -> str:
    """Create a git-backed DITA repo containing `--output` in all 5 places."""
    _init_git_repo(repo)

    # Place 1: Task topic -> auto-fixable
    _write_xml_topic(
        repo / "task_deploy.dita",
        root_tag="task",
        topic_id="task_deploy",
        title="Deploying NimbusX Services",
        body_tag="taskbody",
        body_xml=(
            "<steps>"
            "<step><cmd>Run <codeph>nimbusx deploy --output json</codeph></cmd></step>"
            "</steps>"
        ),
    )

    # Place 2: Troubleshooting error topic -> keep-as-is
    _write_xml_topic(
        repo / "troubleshoot_error.dita",
        root_tag="troubleshooting",
        topic_id="troubleshoot_error",
        title="Troubleshooting Deployment Output Errors",
        body_tag="troublebody",
        body_xml=(
            "<troubleSolution>"
            "<cause><p><codeph>Error: --output is deprecated</codeph></p></cause>"
            "</troubleSolution>"
        ),
    )

    # Place 3: Screenshot topic -> needs-screenshot
    _write_xml_topic(
        repo / "ui_screenshot.dita",
        root_tag="topic",
        topic_id="ui_screenshot",
        title="Deployment Terminal Screenshot",
        body_tag="body",
        body_xml=(
            "<p>Verify the terminal output matches the capture below.</p>"
            '<image href="deploy.png" alt="Terminal showing nimbusx deploy --output json"/>'
        ),
    )

    # Place 4: Keydef in map.ditamap + consumer topic using <ph keyref="deploy-cmd"/>
    _write_xml_topic(
        repo / "key_consumer.dita",
        root_tag="topic",
        topic_id="key_consumer",
        title="Automated Deploy Script",
        body_tag="body",
        body_xml='<p>Execute <ph keyref="deploy-cmd"/> in CI pipelines.</p>',
    )

    # Place 5: Conref source + conref consumer
    _write_xml_topic(
        repo / "shared_cmd.dita",
        root_tag="topic",
        topic_id="shared_cmd",
        title="Shared Deploy Command Snippet",
        body_tag="body",
        body_xml='<p id="cmd_snippet">Use <codeph>nimbusx deploy --output json</codeph></p>',
    )
    _write_xml_topic(
        repo / "consumer_cmd.dita",
        root_tag="topic",
        topic_id="consumer_cmd",
        title="Consumer Deployment Guide",
        body_tag="body",
        body_xml='<p conref="shared_cmd.dita#shared_cmd/cmd_snippet"/>',
    )

    _write_map_with_keydefs(
        repo / "map.ditamap",
        map_id="nimbusx_30_map",
        title="NimbusX 3.0 Guide",
        keydefs_xml=(
            '<keydef keys="deploy-cmd">'
            "<topicmeta><keywords><keyword>nimbusx deploy --output json</keyword></keywords></topicmeta>"
            "</keydef>"
        ),
        topic_hrefs=[
            "task_deploy.dita",
            "troubleshoot_error.dita",
            "ui_screenshot.dita",
            "key_consumer.dita",
            "shared_cmd.dita",
            "consumer_cmd.dita",
        ],
    )

    return _commit_all(repo, "Initial 5-place command_change DITA corpus")


def _setup_terminology_repo(repo: Path) -> str:
    """Create a git-backed DITA repo with prose, code-block variables, and mixed topics."""
    _init_git_repo(repo)

    # 1. Pure prose topic -> auto-fixable, updated to console
    _write_xml_topic(
        repo / "overview.dita",
        root_tag="topic",
        topic_id="overview",
        title="NimbusX Overview",
        body_xml="<p>Open the NimbusX dashboard to view pods.</p>",
    )

    # 2. Code-block variable & varname topic -> keep-as-is, NOT modified
    _write_xml_topic(
        repo / "config_vars.dita",
        root_tag="topic",
        topic_id="config_vars",
        title="Configuration Environment Variables",
        body_xml=(
            "<p>Configure the following environment settings before startup:</p>"
            "<codeblock>export dashboard_url=https://localhost\n$dashboard_port = 8080</codeblock>"
            "<p>Export <varname>dashboard_token</varname> in your shell profile.</p>"
        ),
    )

    # 3. Mixed topic: BOTH prose ("Open the dashboard") AND <codeblock>dashboard_url=...</codeblock>
    _write_xml_topic(
        repo / "mixed_topic.dita",
        root_tag="topic",
        topic_id="mixed_topic",
        title="Cluster Monitoring Setup",
        body_xml=(
            "<p>Open the dashboard to monitor cluster health.</p>"
            "<codeblock>dashboard_url=https://localhost\nexport dashboard_port=8080</codeblock>"
        ),
    )

    _write_map_with_keydefs(
        repo / "map.ditamap",
        map_id="nimbusx_30_term_map",
        title="NimbusX 3.0 Terminology Corpus",
        topic_hrefs=[
            "overview.dita",
            "config_vars.dita",
            "mixed_topic.dita",
        ],
    )

    return _commit_all(repo, "Initial terminology_change DITA corpus")


# ---------------------------------------------------------------------------
# 1. 5-place fixture impact classification test for command_change
# ---------------------------------------------------------------------------


def test_five_place_command_change_impact_classifications(tmp_path: Path) -> None:
    """5-place command_change (`--output` -> `--format`) classifies every place accurately."""
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    _setup_five_place_command_repo(repo)
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-CMD-5PLACE",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report = analyze_impact(intent, repo)

    # Place 1: Task topic -> auto-fixable
    task_rec = _find_topic_record(report, "task_deploy.dita")
    assert _classification_value(task_rec.classification) == "auto-fixable"

    # Place 2: Troubleshooting error topic -> keep-as-is
    error_rec = _find_topic_record(report, "troubleshoot_error.dita")
    assert _classification_value(error_rec.classification) == "keep-as-is"

    # Place 3: Screenshot topic -> needs-screenshot
    shot_rec = _find_topic_record(report, "ui_screenshot.dita")
    assert _classification_value(shot_rec.classification) == "needs-screenshot"

    # Place 4: Keydef in map.ditamap recorded in report.impacted_keydefs as auto-fixable (update-keydef)
    assert hasattr(report, "impacted_keydefs"), "ImpactReport must expose impacted_keydefs"
    impacted_keydefs = list(report.impacted_keydefs)
    assert len(impacted_keydefs) >= 1, "Expected deploy-cmd in report.impacted_keydefs"
    deploy_kd = next(
        (
            kd
            for kd in impacted_keydefs
            if _field(kd, "key_name", "keys") == "deploy-cmd"
        ),
        None,
    )
    assert deploy_kd is not None, f"deploy-cmd missing from impacted_keydefs: {impacted_keydefs!r}"
    assert _classification_value(_field(deploy_kd, "classification")) == "auto-fixable"
    assert _field(deploy_kd, "action") == "update-keydef"

    # Consumer topic uses keyref (will be resolved via single keydef update)
    key_consumer_rec = _find_topic_record(report, "key_consumer.dita")
    assert "deploy-cmd" in key_consumer_rec.expanded_keys

    # Place 5: Conref source & conref consumer -> BOTH needs-review, conref_flagged=True
    shared_rec = _find_topic_record(report, "shared_cmd.dita")
    assert _classification_value(shared_rec.classification) == "needs-review"
    assert shared_rec.conref_flagged is True
    assert shared_rec.action == "fix-conref-source"

    consumer_rec = _find_topic_record(report, "consumer_cmd.dita")
    assert _classification_value(consumer_rec.classification) == "needs-review"
    assert consumer_rec.conref_flagged is True
    assert consumer_rec.action == "flag-conref"


# ---------------------------------------------------------------------------
# 2. Apply command_change editor rules (approve_conref_sources=False & True)
# ---------------------------------------------------------------------------


def test_apply_command_change_default_flags_conrefs_and_fixes_eligible(tmp_path: Path) -> None:
    """command_change editor updates task & keydef once, skips error/screenshot/conrefs, creates PR."""
    from docgraph.editor import ApplyResult, PRBatch, apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    main_sha_before = _setup_five_place_command_repo(repo)
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-CMD-APPLY-01",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report = analyze_impact(intent, repo)
    result = apply_change(
        repo_path=repo,
        intent=intent,
        report=report,
        dry_run=False,
        create_pr=True,
        approve_conref_sources=False,
    )

    assert isinstance(result, ApplyResult)
    assert result.dry_run is False

    # Place 1: task_deploy.dita <codeph> updated from --output to --format
    task_root = _parse_xml(repo / "task_deploy.dita")
    task_codephs = [
        "".join(el.itertext())
        for el in task_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "codeph"
    ]
    assert task_codephs == ["nimbusx deploy --format json"]

    # Place 2: troubleshoot_error.dita <codeph> error message UNTOUCHED
    error_root = _parse_xml(repo / "troubleshoot_error.dita")
    error_codephs = [
        "".join(el.itertext())
        for el in error_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "codeph"
    ]
    assert error_codephs == ["Error: --output is deprecated"]

    # Place 3: ui_screenshot.dita <image alt="..."> UNTOUCHED
    shot_root = _parse_xml(repo / "ui_screenshot.dita")
    alts = [
        el.attrib.get("alt", "")
        for el in shot_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "image"
    ]
    assert alts == ["Terminal showing nimbusx deploy --output json"]

    # Place 4: map.ditamap <keydef keys="deploy-cmd"> updated ONCE to --format
    map_root = _parse_xml(repo / "map.ditamap")
    deploy_keywords = [
        "".join(kw.itertext()).strip()
        for kd in map_root.iter()
        if isinstance(kd.tag, str)
        and _localname(kd) == "keydef"
        and kd.attrib.get("keys") == "deploy-cmd"
        for kw in kd.iter()
        if isinstance(kw.tag, str) and _localname(kw) == "keyword"
    ]
    assert deploy_keywords == ["nimbusx deploy --format json"]

    # key_consumer.dita still uses <ph keyref="deploy-cmd"/> without literal injection
    kc_root = _parse_xml(repo / "key_consumer.dita")
    kc_keyrefs = [
        el.attrib.get("keyref", "")
        for el in kc_root.iter()
        if isinstance(el.tag, str) and el.attrib.get("keyref")
    ]
    assert kc_keyrefs == ["deploy-cmd"]

    # Place 5: shared_cmd.dita & consumer_cmd.dita NOT auto-edited when approve_conref_sources=False
    shared_text = (repo / "shared_cmd.dita").read_text(encoding="utf-8")
    assert "nimbusx deploy --output json" in shared_text
    assert "--format" not in shared_text

    consumer_root = _parse_xml(repo / "consumer_cmd.dita")
    conrefs = [
        el.attrib.get("conref", "")
        for el in consumer_root.iter()
        if isinstance(el.tag, str) and el.attrib.get("conref")
    ]
    assert conrefs == ["shared_cmd.dita#shared_cmd/cmd_snippet"]

    assert len(result.flagged_conrefs) >= 1
    flagged_blob = " ".join(repr(item) for item in result.flagged_conrefs)
    assert "shared_cmd.dita" in flagged_blob
    assert "consumer_cmd.dita" in flagged_blob

    # PR branch created (never main)
    assert _run_git(repo, "rev-parse", "main") == main_sha_before
    assert len(result.prs) >= 1
    assert all(isinstance(pr, PRBatch) for pr in result.prs)
    pr_branch = result.prs[0].branch_name
    assert pr_branch != "main"

    diff_names = set(_run_git(repo, "diff", "--name-only", f"main..{pr_branch}").splitlines())
    assert "task_deploy.dita" in diff_names
    assert "map.ditamap" in diff_names
    assert "troubleshoot_error.dita" not in diff_names
    assert "ui_screenshot.dita" not in diff_names
    assert "shared_cmd.dita" not in diff_names
    assert "consumer_cmd.dita" not in diff_names


def test_apply_command_change_approve_conref_sources_fixes_source_once(tmp_path: Path) -> None:
    """When approve_conref_sources=True, conref source is fixed ONCE and consumer stays untouched."""
    from docgraph.editor import apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    main_sha_before = _setup_five_place_command_repo(repo)
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-CMD-CONREF-APPROVED",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report = analyze_impact(intent, repo)
    result = apply_change(
        repo_path=repo,
        intent=intent,
        report=report,
        dry_run=False,
        create_pr=True,
        approve_conref_sources=True,
    )

    # Conref source fixed ONCE
    shared_root = _parse_xml(repo / "shared_cmd.dita")
    shared_codephs = [
        "".join(el.itertext())
        for el in shared_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "codeph"
    ]
    assert shared_codephs == ["nimbusx deploy --format json"]

    # Conref consumer remains untouched (still references source via @conref)
    consumer_root = _parse_xml(repo / "consumer_cmd.dita")
    conrefs = [
        el.attrib.get("conref", "")
        for el in consumer_root.iter()
        if isinstance(el.tag, str) and el.attrib.get("conref")
    ]
    assert conrefs == ["shared_cmd.dita#shared_cmd/cmd_snippet"]

    assert _run_git(repo, "rev-parse", "main") == main_sha_before
    assert len(result.prs) >= 1
    pr_branch = result.prs[0].branch_name
    assert pr_branch != "main"
    diff_names = set(_run_git(repo, "diff", "--name-only", f"main..{pr_branch}").splitlines())
    assert "shared_cmd.dita" in diff_names
    assert "consumer_cmd.dita" not in diff_names


# ---------------------------------------------------------------------------
# 3. Terminology change & code block / varname DO NOT FIX rules
# ---------------------------------------------------------------------------


def test_terminology_change_protects_codeblock_and_varname(tmp_path: Path) -> None:
    """terminology_change updates prose, skips pure codeblock/varname, and preserves codeblock in mixed topics."""
    from docgraph.editor import ApplyResult, apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    main_sha_before = _setup_terminology_repo(repo)
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-TERM-01",
        type=ChangeType.TERMINOLOGY_CHANGE,
        product="NimbusX",
        version="3.0",
        old_term="dashboard",
        new_term="console",
    )

    report = analyze_impact(intent, repo)

    # Impact classifications
    overview_rec = _find_topic_record(report, "overview.dita")
    assert _classification_value(overview_rec.classification) == "auto-fixable"

    config_rec = _find_topic_record(report, "config_vars.dita")
    assert _classification_value(config_rec.classification) == "keep-as-is"

    mixed_rec = _find_topic_record(report, "mixed_topic.dita")
    assert _classification_value(mixed_rec.classification) == "auto-fixable"

    # Apply changes
    config_bytes_before = (repo / "config_vars.dita").read_bytes()
    result = apply_change(
        repo_path=repo,
        intent=intent,
        report=report,
        dry_run=False,
        create_pr=True,
    )
    assert isinstance(result, ApplyResult)

    # 1. Prose topic updated to console
    overview_root = _parse_xml(repo / "overview.dita")
    overview_ps = [
        " ".join("".join(el.itertext()).split())
        for el in overview_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "p"
    ]
    assert overview_ps == ["Open the NimbusX console to view pods."]

    # 2. Code-block variable / varname topic UNTOUCHED
    assert (repo / "config_vars.dita").read_bytes() == config_bytes_before
    config_text = (repo / "config_vars.dita").read_text(encoding="utf-8")
    assert "export dashboard_url=https://localhost" in config_text
    assert "$dashboard_port = 8080" in config_text
    assert "<varname>dashboard_token</varname>" in config_text
    assert "console" not in config_text

    # 3. Mixed topic: prose updated to console, <codeblock> variable dashboard_url UNTOUCHED
    mixed_root = _parse_xml(repo / "mixed_topic.dita")
    mixed_ps = [
        " ".join("".join(el.itertext()).split())
        for el in mixed_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "p"
    ]
    assert mixed_ps == ["Open the console to monitor cluster health."]

    mixed_codeblocks = [
        "".join(el.itertext())
        for el in mixed_root.iter()
        if isinstance(el.tag, str) and _localname(el) == "codeblock"
    ]
    assert len(mixed_codeblocks) == 1
    assert "dashboard_url=https://localhost" in mixed_codeblocks[0]
    assert "dashboard_port=8080" in mixed_codeblocks[0]
    assert "console_url" not in mixed_codeblocks[0]
    assert "console_port" not in mixed_codeblocks[0]

    # PR branch created, main untouched
    assert _run_git(repo, "rev-parse", "main") == main_sha_before
    assert len(result.prs) >= 1
    pr_branch = result.prs[0].branch_name
    assert pr_branch != "main"
    diff_names = set(_run_git(repo, "diff", "--name-only", f"main..{pr_branch}").splitlines())
    assert "overview.dita" in diff_names
    assert "mixed_topic.dita" in diff_names
    assert "config_vars.dita" not in diff_names


# ---------------------------------------------------------------------------
# 4. CLI `docgraph impact` & `docgraph apply` for command_change
# ---------------------------------------------------------------------------


def test_cli_impact_and_apply_command_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI `docgraph impact` and `docgraph apply` run cleanly for command_change and exit 0."""
    from docgraph.cli.main import app

    repo = tmp_path / "repo"
    main_sha_before = _setup_five_place_command_repo(repo)

    change_yaml = tmp_path / "command_change.yaml"
    change_yaml.write_text(
        """change_id: CHG-CLI-CMD-01
change_type: command_change
product: NimbusX
version: "3.0"
old_command: "--output"
new_command: "--format"
""",
        encoding="utf-8",
    )

    monkeypatch.chdir(repo)
    runner = CliRunner()

    # 1. Index via CLI
    index_res = runner.invoke(app, ["index", "--repo", str(repo)])
    assert index_res.exit_code == 0, index_res.output

    # 2. `docgraph impact` human & JSON output
    impact_res = runner.invoke(app, ["impact", "--change", str(change_yaml), "--repo", str(repo)])
    assert impact_res.exit_code == 0, impact_res.output

    impact_json_res = runner.invoke(
        app,
        ["impact", "--change", str(change_yaml), "--repo", str(repo), "--json"],
    )
    assert impact_json_res.exit_code == 0, impact_json_res.output
    impact_payload = json.loads(impact_json_res.output)
    assert impact_payload["change_type"] == "command_change"
    assert len(impact_payload.get("impacted_keydefs", [])) >= 1

    # 3. `docgraph apply --dry-run` leaves repo & git unmodified
    hashes_before = _snapshot_tree_hashes(repo)
    branches_before = _run_git(repo, "branch", "--list")

    dry_res = runner.invoke(
        app,
        ["apply", "--change", str(change_yaml), "--repo", str(repo), "--dry-run"],
    )
    assert dry_res.exit_code == 0, dry_res.output
    assert _snapshot_tree_hashes(repo) == hashes_before
    assert _run_git(repo, "branch", "--list") == branches_before
    assert _run_git(repo, "rev-parse", "main") == main_sha_before

    # 4. `docgraph apply` applies safe command_change edits on a PR branch
    apply_res = runner.invoke(
        app,
        ["apply", "--change", str(change_yaml), "--repo", str(repo)],
    )
    assert apply_res.exit_code == 0, apply_res.output
    assert _run_git(repo, "rev-parse", "main") == main_sha_before

    assert "nimbusx deploy --format json" in (repo / "task_deploy.dita").read_text(encoding="utf-8")
    assert "nimbusx deploy --format json" in (repo / "map.ditamap").read_text(encoding="utf-8")
    assert "Error: --output is deprecated" in (repo / "troubleshoot_error.dita").read_text(
        encoding="utf-8"
    )
    assert "nimbusx deploy --output json" in (repo / "ui_screenshot.dita").read_text(
        encoding="utf-8"
    )
    assert "nimbusx deploy --output json" in (repo / "shared_cmd.dita").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 5. Regression tests: keydef boundary & identifier safety
# ---------------------------------------------------------------------------


def test_keydef_prefix_flag_not_corrupted_by_command_change(tmp_path: Path) -> None:
    """command_change (`--output` -> `--format`) must not match or corrupt `--output-dir` in a <keydef>."""
    from docgraph.editor import apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    _init_git_repo(repo)

    _write_xml_topic(
        repo / "deploy_flags.dita",
        root_tag="topic",
        topic_id="deploy_flags",
        title="Deployment Flags",
        body_xml=(
            '<p>Format: <ph keyref="deploy-cmd"/>; output directory: <ph keyref="dir-flag"/>.</p>'
        ),
    )
    _write_map_with_keydefs(
        repo / "map.ditamap",
        map_id="nimbusx_30_keydef_cmd",
        title="NimbusX 3.0 Keydef Flags",
        keydefs_xml=(
            '<keydef keys="deploy-cmd">'
            "<topicmeta><keywords><keyword>nimbusx deploy --output json</keyword></keywords></topicmeta>"
            "</keydef>\n"
            '  <keydef keys="dir-flag">'
            "<topicmeta><keywords><keyword>nimbusx deploy --output-dir ./out</keyword></keywords></topicmeta>"
            "</keydef>"
        ),
        topic_hrefs=["deploy_flags.dita"],
    )
    _commit_all(repo, "Initial keydef prefix flag corpus")
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-REG-KEYDEF-CMD",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report = analyze_impact(intent, repo)

    impacted_key_names = [_field(kd, "key_name", "keys") for kd in report.impacted_keydefs]
    assert "deploy-cmd" in impacted_key_names
    assert "dir-flag" not in impacted_key_names

    apply_change(
        repo_path=repo,
        intent=intent,
        report=report,
        dry_run=False,
        create_pr=True,
    )

    map_root = _parse_xml(repo / "map.ditamap")
    keydef_keywords: dict[str, list[str]] = {}
    for kd in map_root.iter():
        if isinstance(kd.tag, str) and _localname(kd) == "keydef":
            kname = kd.attrib.get("keys", "")
            keydef_keywords[kname] = [
                "".join(kw.itertext()).strip()
                for kw in kd.iter()
                if isinstance(kw.tag, str) and _localname(kw) == "keyword"
            ]

    assert keydef_keywords["deploy-cmd"] == ["nimbusx deploy --format json"]
    assert keydef_keywords["dir-flag"] == ["nimbusx deploy --output-dir ./out"]
    assert "--format-dir" not in (repo / "map.ditamap").read_text(encoding="utf-8")


def test_keydef_variable_identifier_not_corrupted_by_terminology_change(tmp_path: Path) -> None:
    """terminology_change (`dashboard` -> `console`) must not match or corrupt `dashboard_url` in a <keydef>."""
    from docgraph.editor import apply_change
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"
    _init_git_repo(repo)

    _write_xml_topic(
        repo / "overview.dita",
        root_tag="topic",
        topic_id="overview",
        title="NimbusX Overview",
        body_xml='<p>Open <ph keyref="ui-name"/> or set <ph keyref="dash-var"/>.</p>',
    )
    _write_map_with_keydefs(
        repo / "map.ditamap",
        map_id="nimbusx_30_keydef_term",
        title="NimbusX 3.0 Keydef Terminology",
        keydefs_xml=(
            '<keydef keys="ui-name">'
            "<topicmeta><keywords><keyword>NimbusX dashboard</keyword></keywords></topicmeta>"
            "</keydef>\n"
            '  <keydef keys="dash-var">'
            "<topicmeta><keywords><keyword>dashboard_url</keyword></keywords></topicmeta>"
            "</keydef>"
        ),
        topic_hrefs=["overview.dita"],
    )
    _commit_all(repo, "Initial keydef terminology variable corpus")
    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-REG-KEYDEF-TERM",
        type=ChangeType.TERMINOLOGY_CHANGE,
        product="NimbusX",
        version="3.0",
        old_term="dashboard",
        new_term="console",
    )
    report = analyze_impact(intent, repo)

    impacted_key_names = [_field(kd, "key_name", "keys") for kd in report.impacted_keydefs]
    assert "ui-name" in impacted_key_names
    assert "dash-var" not in impacted_key_names

    apply_change(
        repo_path=repo,
        intent=intent,
        report=report,
        dry_run=False,
        create_pr=True,
    )

    map_root = _parse_xml(repo / "map.ditamap")
    keydef_keywords: dict[str, list[str]] = {}
    for kd in map_root.iter():
        if isinstance(kd.tag, str) and _localname(kd) == "keydef":
            kname = kd.attrib.get("keys", "")
            keydef_keywords[kname] = [
                "".join(kw.itertext()).strip()
                for kw in kd.iter()
                if isinstance(kw.tag, str) and _localname(kw) == "keyword"
            ]

    assert keydef_keywords["ui-name"] == ["NimbusX console"]
    assert keydef_keywords["dash-var"] == ["dashboard_url"]
    assert "console_url" not in (repo / "map.ditamap").read_text(encoding="utf-8")
