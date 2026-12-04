"""Phase 4 impact analysis engine and CLI tests."""

from __future__ import annotations

import inspect
import json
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
    status: str = "published",
) -> Path:
    """Write a minimal valid DITA topic XML file under tmp_path."""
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
    body_xml: str,
    product: str = "NimbusX",
    version: str = "3.0",
) -> Path:
    """Write a minimal valid DITA map XML file under tmp_path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<map id="{map_id}" title="{title}">
  <topicmeta>
    <prodinfo>
      <prodname>{product}</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
  </topicmeta>
  {body_xml}
</map>
""",
        encoding="utf-8",
    )
    return path


def _classification_value(classification: Any) -> str:
    """Normalize an ImpactClassification enum or string to its lowercase string value."""
    if hasattr(classification, "value"):
        return str(classification.value)
    return str(classification)


def _extract_impacted_topics(report: Any) -> list[Any]:
    """Return the list of ImpactedTopic objects from an ImpactReport."""
    for attr in ("impacted_topics", "topics", "items"):
        if hasattr(report, attr):
            return list(getattr(report, attr))
    raise AttributeError(f"{type(report).__name__} has no impacted_topics/topics attribute")


def _find_by_file_path(items: list[Any], suffix: str) -> Any | None:
    """Find the first impacted topic whose file_path ends with or equals suffix."""
    norm_suffix = suffix.replace("\\", "/")
    for item in items:
        fp = str(getattr(item, "file_path", "")).replace("\\", "/")
        if fp == norm_suffix or fp.endswith(f"/{norm_suffix}") or fp.endswith(norm_suffix):
            return item
    return None


def _run_analyze_impact(intent: Any, repo_path: Path, db_path: Path | None = None) -> Any:
    """Invoke analyze_impact using keyword arguments compatible with its signature."""
    from docgraph.impact import analyze_impact

    sig = inspect.signature(analyze_impact)
    kwargs: dict[str, Any] = {}
    params = sig.parameters
    if "intent" in params:
        kwargs["intent"] = intent
    elif "change_intent" in params:
        kwargs["change_intent"] = intent
    if "repo_path" in params:
        kwargs["repo_path"] = repo_path
    if db_path is not None and "db_path" in params:
        kwargs["db_path"] = db_path
    if kwargs:
        return analyze_impact(**kwargs)
    return analyze_impact(intent, repo_path)


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------


def test_impact_package_exports() -> None:
    """docgraph.impact must export all required Phase 4 public symbols."""
    import docgraph.impact as impact_pkg

    expected_exports = [
        "ImpactClassification",
        "ImpactedTopic",
        "ImpactReport",
        "ImpactEngine",
        "analyze_impact",
    ]
    for symbol in expected_exports:
        assert hasattr(impact_pkg, symbol), f"Missing export in docgraph.impact: {symbol}"

    enum_cls = impact_pkg.ImpactClassification
    enum_values = {str(member.value) for member in enum_cls}
    assert {
        "auto-fixable",
        "needs-review",
        "keep-as-is",
        "needs-screenshot",
    }.issubset(enum_values)


# ---------------------------------------------------------------------------
# 1. BFS transitive conref chain + xref + shared topic + changelog exclusion
# ---------------------------------------------------------------------------


def test_bfs_transitive_conref_xref_and_shared_topic(tmp_path: Path) -> None:
    """BFS finds xrefs (auto-fixable), conref chains (A->B->C, needs-review),
    protects shared topics (is_shared=True, deprecate=False), and excludes unrelated/changelog."""
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"

    _write_topic(
        repo / "install-v2.dita",
        topic_id="install_v2",
        title="Installing NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        status="deprecated",
        body_xml=(
            "<p>Install NimbusX 2.0 using legacy packages.</p>"
            '<p conref="troubleshoot.dita#troubleshoot/ts_warn"/>'
        ),
    )
    _write_topic(
        repo / "quickstart.dita",
        topic_id="quickstart",
        title="NimbusX Quickstart",
        product="NimbusX",
        version="3.0",
        body_xml='<p>If upgrading from 2.0, see <xref href="install-v2.dita">Install 2.0</xref>.</p>',
    )
    _write_topic(
        repo / "troubleshoot.dita",
        topic_id="troubleshoot",
        title="Troubleshooting NimbusX",
        product="NimbusX",
        version="2.0",
        body_xml='<note id="ts_warn" conref="shared.dita#shared/warn"/>',
    )
    _write_topic(
        repo / "shared.dita",
        topic_id="shared",
        title="Shared NimbusX Notices",
        product="NimbusX",
        version="3.0",
        body_xml='<note id="warn" type="warning">Always back up before upgrading.</note>',
    )
    _write_topic(
        repo / "unrelated.dita",
        topic_id="unrelated",
        title="NimbusX Telemetry Overview",
        product="NimbusX",
        version="3.0",
        body_xml="<p>Telemetry metrics are emitted every 60 seconds.</p>",
    )
    _write_topic(
        repo / "changelog.dita",
        topic_id="changelog",
        title="NimbusX Changelog",
        product="NimbusX",
        version="2.0",
        body_xml='<p>Added <xref href="install-v2.dita">Install 2.0</xref> in v2.0.</p>',
    )

    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0 Docs",
        product="NimbusX",
        version="2.0",
        body_xml=(
            '<topicref href="install-v2.dita"/>\n'
            '  <topicref href="troubleshoot.dita"/>\n'
            '  <topicref href="shared.dita"/>\n'
            '  <topicref href="changelog.dita"/>'
        ),
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Docs",
        product="NimbusX",
        version="3.0",
        body_xml=(
            '<topicref href="quickstart.dita"/>\n'
            '  <topicref href="shared.dita"/>\n'
            '  <topicref href="unrelated.dita"/>'
        ),
    )

    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-BFS-1",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        replacement_topic="install-v3.dita",
        eol_date="2027-01-01",
    )

    report = _run_analyze_impact(intent, repo)
    impacted = _extract_impacted_topics(report)

    seed = _find_by_file_path(impacted, "install-v2.dita")
    assert seed is not None, "Seed topic install-v2.dita must be in impacted topics"

    qs = _find_by_file_path(impacted, "quickstart.dita")
    assert qs is not None, "quickstart.dita (xref to install-v2) must be impacted"
    assert _classification_value(qs.classification) == "auto-fixable"

    ts = _find_by_file_path(impacted, "troubleshoot.dita")
    assert ts is not None, "troubleshoot.dita (conref chain hop 1) must be impacted"
    assert _classification_value(ts.classification) == "needs-review"
    assert ts.conref_flagged is True

    shared = _find_by_file_path(impacted, "shared.dita")
    assert shared is not None, "shared.dita (conref chain hop 2) must be transitively impacted"
    assert shared.is_shared is True
    assert shared.deprecate is False
    assert _classification_value(shared.classification) == "needs-review"
    assert shared.conref_flagged is True

    assert _find_by_file_path(impacted, "unrelated.dita") is None
    assert _find_by_file_path(impacted, "changelog.dita") is None


# ---------------------------------------------------------------------------
# 2. Error-example classified keep-as-is
# ---------------------------------------------------------------------------


def test_error_example_classified_keep_as_is(tmp_path: Path) -> None:
    """Topics matching only inside error examples (<msgblock> / <codeph> Error:) are keep-as-is."""
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"

    _write_topic(
        repo / "cli-errors.dita",
        topic_id="cli_errors",
        title="CLI Error Reference",
        product="NimbusX",
        version="3.0",
        body_xml="<msgblock>Error: --output is deprecated</msgblock>",
    )
    _write_topic(
        repo / "legacy-errors.dita",
        topic_id="legacy_errors",
        title="Legacy Failure Codes",
        product="NimbusX",
        version="3.0",
        body_xml="<p>When the agent crashes, you see <codeph>Error: nimbusx-v2 failed</codeph>.</p>",
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Docs",
        product="NimbusX",
        version="3.0",
        body_xml='<topicref href="cli-errors.dita"/>\n  <topicref href="legacy-errors.dita"/>',
    )

    index_repo(repo)

    cmd_intent = ChangeIntent(
        change_id="CHG-ERR-1",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report_msg = _run_analyze_impact(cmd_intent, repo)
    impacted_msg = _extract_impacted_topics(report_msg)

    cli_err_topic = _find_by_file_path(impacted_msg, "cli-errors.dita")
    assert cli_err_topic is not None
    assert _classification_value(cli_err_topic.classification) == "keep-as-is"

    v2_err_intent = ChangeIntent(
        change_id="CHG-ERR-2",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="nimbusx-v2",
        new_command="nimbusx",
    )
    report_codeph = _run_analyze_impact(v2_err_intent, repo)
    impacted_codeph = _extract_impacted_topics(report_codeph)

    legacy_err_topic = _find_by_file_path(impacted_codeph, "legacy-errors.dita")
    assert legacy_err_topic is not None
    assert _classification_value(legacy_err_topic.classification) == "keep-as-is"


# ---------------------------------------------------------------------------
# 3. Screenshot alt-text classified needs-screenshot
# ---------------------------------------------------------------------------


def test_screenshot_alt_text_classified_needs_screenshot(tmp_path: Path) -> None:
    """Topic matching change inside <image alt=.../> is classified as needs-screenshot."""
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"

    _write_topic(
        repo / "deploy-guide.dita",
        topic_id="deploy_guide",
        title="Deploying via Console",
        product="NimbusX",
        version="3.0",
        body_xml='<fig><image href="img/deploy.png" alt="Run nimbusx deploy --output json"/></fig>',
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Docs",
        product="NimbusX",
        version="3.0",
        body_xml='<topicref href="deploy-guide.dita"/>',
    )

    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-IMG-1",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report = _run_analyze_impact(intent, repo)
    impacted = _extract_impacted_topics(report)

    deploy_topic = _find_by_file_path(impacted, "deploy-guide.dita")
    assert deploy_topic is not None
    assert _classification_value(deploy_topic.classification) == "needs-screenshot"


# ---------------------------------------------------------------------------
# 4. Keyref expansion
# ---------------------------------------------------------------------------


def test_keyref_expansion_finds_linked_topic_and_value(tmp_path: Path) -> None:
    """Impact engine expands <keydef> href and keyword values for <xref keyref=/> and <ph keyref=/>."""
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    # Subcase A: <keydef keys="deploy-cmd" href="cmd-deploy.dita"/> + <xref keyref="deploy-cmd"/>
    repo_href = tmp_path / "repo_href"
    _write_topic(
        repo_href / "cmd-deploy.dita",
        topic_id="cmd_deploy",
        title="Deploy Command",
        product="NimbusX",
        version="3.0",
        body_xml="<p>Run <cmdname>nimbusx deploy --output json</cmdname>.</p>",
    )
    _write_topic(
        repo_href / "workflow.dita",
        topic_id="workflow",
        title="Deployment Workflow",
        product="NimbusX",
        version="3.0",
        body_xml='<p>See <xref keyref="deploy-cmd">Deploy Command</xref> for flags.</p>',
    )
    _write_map(
        repo_href / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Docs",
        product="NimbusX",
        version="3.0",
        body_xml=(
            '<keydef keys="deploy-cmd" href="cmd-deploy.dita"/>\n'
            '  <topicref href="cmd-deploy.dita"/>\n'
            '  <topicref href="workflow.dita"/>'
        ),
    )
    index_repo(repo_href)

    intent_href = ChangeIntent(
        change_id="CHG-KEY-HREF",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report_href = _run_analyze_impact(intent_href, repo_href)
    impacted_href = _extract_impacted_topics(report_href)

    assert _find_by_file_path(impacted_href, "cmd-deploy.dita") is not None
    workflow_item = _find_by_file_path(impacted_href, "workflow.dita")
    assert workflow_item is not None, (
        "workflow.dita uses <xref keyref='deploy-cmd'/> pointing to cmd-deploy.dita and must be impacted"
    )

    # Subcase B: <keydef keys="deploy-cmd"> with value "nimbusx deploy --output" + <ph keyref="deploy-cmd"/>
    repo_val = tmp_path / "repo_val"
    _write_topic(
        repo_val / "inline-cmd.dita",
        topic_id="inline_cmd",
        title="Inline Deploy Usage",
        product="NimbusX",
        version="3.0",
        body_xml='<p>Execute <ph keyref="deploy-cmd"/> in your terminal.</p>',
    )
    _write_map(
        repo_val / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Docs",
        product="NimbusX",
        version="3.0",
        body_xml=(
            '<keydef keys="deploy-cmd">\n'
            "    <topicmeta><keywords><keyword>nimbusx deploy --output</keyword></keywords></topicmeta>\n"
            "  </keydef>\n"
            '  <topicref href="inline-cmd.dita"/>'
        ),
    )
    index_repo(repo_val)

    intent_val = ChangeIntent(
        change_id="CHG-KEY-VAL",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    report_val = _run_analyze_impact(intent_val, repo_val)
    impacted_val = _extract_impacted_topics(report_val)

    inline_item = _find_by_file_path(impacted_val, "inline-cmd.dita")
    assert inline_item is not None, (
        "inline-cmd.dita uses <ph keyref='deploy-cmd'/> expanding to 'nimbusx deploy --output'"
    )


# ---------------------------------------------------------------------------
# 5. Circular references do not infinite-loop
# ---------------------------------------------------------------------------


def test_circular_references_do_not_infinite_loop(tmp_path: Path) -> None:
    """Circular A <-> B xrefs and conrefs terminate cleanly without duplicate topic entries."""
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"

    _write_topic(
        repo / "circular_a.dita",
        topic_id="circular_a",
        title="Circular A",
        product="NimbusX",
        version="2.0",
        body_xml=(
            '<p id="shared_a">Content A</p>'
            '<p>See <xref href="circular_b.dita">Circular B</xref>.</p>'
            '<p conref="circular_b.dita#circular_b/shared_b"/>'
        ),
    )
    _write_topic(
        repo / "circular_b.dita",
        topic_id="circular_b",
        title="Circular B",
        product="NimbusX",
        version="2.0",
        body_xml=(
            '<p id="shared_b" conref="circular_a.dita#circular_a/shared_a"/>'
            '<p>Back to <xref href="circular_a.dita">Circular A</xref>.</p>'
        ),
    )
    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="Circular Map",
        product="NimbusX",
        version="2.0",
        body_xml='<topicref href="circular_a.dita"/>\n  <topicref href="circular_b.dita"/>',
    )

    index_repo(repo)

    intent = ChangeIntent(
        change_id="CHG-CIRC-1",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
        target_topics=["circular_a.dita"],
    )

    report = _run_analyze_impact(intent, repo)
    impacted = _extract_impacted_topics(report)

    paths = [str(getattr(item, "file_path", "")).replace("\\", "/") for item in impacted]
    assert len(paths) == len(set(paths)), f"Duplicate entries found in circular traversal: {paths}"
    assert _find_by_file_path(impacted, "circular_a.dita") is not None
    assert _find_by_file_path(impacted, "circular_b.dita") is not None


# ---------------------------------------------------------------------------
# 6. Product/version filtering
# ---------------------------------------------------------------------------


def test_product_and_version_filtering_excludes_other_products_and_versions(tmp_path: Path) -> None:
    """Topics for a different product or unrelated target version are not matched as seeds."""
    from docgraph.indexer import index_repo
    from docgraph.intent import ChangeIntent, ChangeType

    repo = tmp_path / "repo"

    _write_topic(
        repo / "nimbus-v2.dita",
        topic_id="nimbus_v2",
        title="NimbusX 2.0 Setup",
        product="NimbusX",
        version="2.0",
        body_xml="<p>Run <cmdname>nimbusx --output text</cmdname> on NimbusX 2.0.</p>",
    )
    _write_topic(
        repo / "nimbus-v3.dita",
        topic_id="nimbus_v3",
        title="NimbusX 3.0 Setup",
        product="NimbusX",
        version="3.0",
        body_xml="<p>Run <cmdname>nimbusx --output json</cmdname> on NimbusX 3.0.</p>",
    )
    _write_topic(
        repo / "otherprod-v2.dita",
        topic_id="otherprod_v2",
        title="OtherProd 2.0 Setup",
        product="OtherProd",
        version="2.0",
        body_xml="<p>Run <cmdname>otherprod --output text</cmdname> on OtherProd 2.0.</p>",
    )
    _write_topic(
        repo / "otherprod-v3.dita",
        topic_id="otherprod_v3",
        title="OtherProd 3.0 Setup",
        product="OtherProd",
        version="3.0",
        body_xml="<p>Run <cmdname>otherprod --output json</cmdname> on OtherProd 3.0.</p>",
    )

    index_repo(repo)

    deprecate_intent = ChangeIntent(
        change_id="CHG-FILTER-DEP",
        type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
    )
    dep_report = _run_analyze_impact(deprecate_intent, repo)
    dep_impacted = _extract_impacted_topics(dep_report)

    assert _find_by_file_path(dep_impacted, "nimbus-v2.dita") is not None
    assert _find_by_file_path(dep_impacted, "nimbus-v3.dita") is None
    assert _find_by_file_path(dep_impacted, "otherprod-v2.dita") is None
    assert _find_by_file_path(dep_impacted, "otherprod-v3.dita") is None

    cmd_intent = ChangeIntent(
        change_id="CHG-FILTER-CMD",
        type=ChangeType.COMMAND_CHANGE,
        product="NimbusX",
        version="3.0",
        old_command="--output",
        new_command="--format",
    )
    cmd_report = _run_analyze_impact(cmd_intent, repo)
    cmd_impacted = _extract_impacted_topics(cmd_report)

    assert _find_by_file_path(cmd_impacted, "nimbus-v3.dita") is not None
    assert _find_by_file_path(cmd_impacted, "nimbus-v2.dita") is None
    assert _find_by_file_path(cmd_impacted, "otherprod-v2.dita") is None
    assert _find_by_file_path(cmd_impacted, "otherprod-v3.dita") is None


# ---------------------------------------------------------------------------
# 7. CLI `docgraph impact --change change.yaml --output impact.json`
# ---------------------------------------------------------------------------


def test_cli_impact_writes_valid_json_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI `docgraph impact --change change.yaml --output impact.json` exits 0 and writes ImpactReport JSON."""
    from docgraph.cli.main import app
    from docgraph.impact import ImpactReport
    from docgraph.indexer import index_repo

    repo = tmp_path / "repo"
    _write_topic(
        repo / "install-v2.dita",
        topic_id="install_v2",
        title="Installing NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        body_xml="<p>Legacy NimbusX 2.0 installation instructions.</p>",
    )
    _write_topic(
        repo / "quickstart.dita",
        topic_id="quickstart",
        title="Quickstart",
        product="NimbusX",
        version="3.0",
        body_xml='<p>Legacy link: <xref href="install-v2.dita">Install 2.0</xref>.</p>',
    )
    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        body_xml='<topicref href="install-v2.dita"/>',
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0",
        product="NimbusX",
        version="3.0",
        body_xml='<topicref href="quickstart.dita"/>',
    )

    index_repo(repo)

    change_yaml = repo / "change.yaml"
    change_yaml.write_text(
        """change_id: CHG-CLI-IMPACT
change_type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: install-v3.dita
eol_date: "2027-01-01"
""",
        encoding="utf-8",
    )
    output_json = repo / "impact.json"

    monkeypatch.chdir(repo)
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["impact", "--change", "change.yaml", "--output", "impact.json"],
    )
    assert result.exit_code == 0, result.output
    assert output_json.exists(), "Expected impact.json to be written by CLI"

    payload = json.loads(output_json.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)

    if hasattr(ImpactReport, "model_validate"):
        validated = ImpactReport.model_validate(payload)
        impacted = _extract_impacted_topics(validated)
    else:
        impacted = payload.get("impacted_topics") or payload.get("topics") or []

    assert len(impacted) >= 2
