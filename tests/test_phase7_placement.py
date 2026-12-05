"""Phase 7 New Topic Placement, Duplicate Blocking, Approval Gate, and Orphan Detection tests."""

from __future__ import annotations

import hashlib
from pathlib import Path

from lxml import etree
import pytest
from typer.testing import CliRunner


def _parse_xml(path: Path) -> etree._Element:
    """Parse an XML file with a hardened lxml parser and return its root element."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    return etree.parse(str(path), parser).getroot()


def _localname(el: etree._Element) -> str:
    """Return local XML tag name without namespace prefix."""
    return etree.QName(el.tag).localname


def _write_topic(
    path: Path,
    *,
    topic_id: str,
    title: str,
    body_xml: str,
    root_tag: str = "topic",
    body_tag: str = "body",
    product: str | None = "ProductX",
    version: str | None = "v3",
    audience: str | None = "admin",
    status: str = "published",
    shortdesc: str = "",
) -> Path:
    """Write a DITA topic XML file with optional metadata elements."""
    path.parent.mkdir(parents=True, exist_ok=True)
    prodinfo_block = ""
    if product is not None or version is not None:
        prodname_xml = f"<prodname>{product}</prodname>" if product is not None else ""
        vrm_xml = (
            f'<vrmlist><vrm version="{version}"/></vrmlist>'
            if version is not None
            else ""
        )
        prodinfo_block = f"<prodinfo>{prodname_xml}{vrm_xml}</prodinfo>"

    audience_xml = f'<audience type="{audience}"/>' if audience is not None else ""
    shortdesc_xml = f"<shortdesc>{shortdesc}</shortdesc>" if shortdesc else ""

    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<{root_tag} id="{topic_id}">
  <title>{title}</title>
  {shortdesc_xml}
  <prolog>
    <metadata>
      {prodinfo_block}
      {audience_xml}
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


def _write_bookmap(
    path: Path,
    *,
    map_id: str,
    title: str,
    chapters_xml: str,
    keydefs_xml: str = "",
    product: str = "ProductX",
    version: str = "v3",
    audience: str = "admin",
) -> Path:
    """Write a DITA bookmap XML file with chapter structure and metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<bookmap id="{map_id}" title="{title}">
  <title>{title}</title>
  <topicmeta>
    <prodinfo>
      <prodname>{product}</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
    <audience type="{audience}"/>
  </topicmeta>
  {keydefs_xml}
  {chapters_xml}
</bookmap>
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
    product: str = "ProductX",
    version: str = "v3",
    audience: str = "admin",
) -> Path:
    """Write a flat DITA map XML file with metadata and topicrefs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    refs_xml = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_hrefs)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<map id="{map_id}" title="{title}">
  <title>{title}</title>
  <topicmeta>
    <prodinfo>
      <prodname>{product}</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
    <audience type="{audience}"/>
  </topicmeta>
  {keydefs_xml}
  {refs_xml}
</map>
""",
        encoding="utf-8",
    )
    return path


def _build_productx_repo(repo: Path) -> Path:
    """Create and index the ProductX multi-map DITA repository fixture."""
    from docgraph.indexer import index_repo

    # Ch 1-3 topics for user-guide-v3
    _write_topic(
        repo / "overview.dita",
        topic_id="overview",
        title="ProductX Overview",
        body_xml="<p>Introduction to ProductX architecture, licensing, and core services.</p>",
    )
    _write_topic(
        repo / "configuration.dita",
        topic_id="configuration",
        title="System Configuration",
        body_xml="<p>Configure YAML settings, environment variables, and logging paths.</p>",
    )
    _write_topic(
        repo / "security-rbac.dita",
        topic_id="security_rbac",
        title="Security and Role-Based Access Control",
        body_xml="<p>Configure TLS certificates, audit logging, and RBAC role bindings.</p>",
    )

    # Ch 4 topics for user-guide-v3
    _write_topic(
        repo / "k8s-prereqs.dita",
        root_tag="task",
        body_tag="taskbody",
        topic_id="k8s_prereqs",
        title="Kubernetes Deployment Prerequisites",
        shortdesc="Prepare your Kubernetes cluster, RBAC permissions, and storage classes before deploying ProductX.",
        body_xml=(
            '<section id="k8s-prereqs-checklist">'
            "<p>Verify your Kubernetes cluster meets CPU, memory, and ingress controller "
            'requirements using <ph keyref="k8s-cli"/> before running workloads.</p>'
            "</section>"
            "<steps>"
            "<step><cmd>Check cluster nodes with <codeph>kubectl get nodes</codeph>.</cmd></step>"
            "<step><cmd>Create the target Kubernetes namespace with "
            "<codeph>kubectl apply -f namespace.yaml</codeph>.</cmd></step>"
            "<step><cmd>Verify storage class availability and Helm v3 client access.</cmd></step>"
            "</steps>"
        ),
    )
    _write_topic(
        repo / "k8s-upgrade.dita",
        root_tag="task",
        body_tag="taskbody",
        topic_id="k8s_upgrade",
        title="Upgrading Existing Workloads",
        body_xml=(
            "<steps>"
            "<step><cmd>Back up database state prior to rolling upgrade.</cmd></step>"
            "<step><cmd>Monitor rollout status until all replicas are healthy.</cmd></step>"
            "</steps>"
        ),
    )

    # user-guide-v3.ditamap (ProductX, v3, admin) -> expected top-1
    _write_bookmap(
        repo / "user-guide-v3.ditamap",
        map_id="user_guide_v3",
        title="ProductX v3 User Guide",
        product="ProductX",
        version="v3",
        audience="admin",
        keydefs_xml=(
            '<keydef keys="k8s-cli">'
            "<topicmeta><keywords><keyword>kubectl</keyword></keywords></topicmeta>"
            "</keydef>"
        ),
        chapters_xml=(
            '<chapter navtitle="Ch 1: Overview">\n'
            '    <topicref href="overview.dita"/>\n'
            "  </chapter>\n"
            '  <chapter navtitle="Ch 2: Configuration">\n'
            '    <topicref href="configuration.dita"/>\n'
            "  </chapter>\n"
            '  <chapter navtitle="Ch 3: Security and RBAC">\n'
            '    <topicref href="security-rbac.dita"/>\n'
            "  </chapter>\n"
            '  <chapter navtitle="Ch 4: Kubernetes Deployment">\n'
            '    <topicref href="k8s-prereqs.dita"/>\n'
            '    <topicref href="k8s-upgrade.dita"/>\n'
            "  </chapter>"
        ),
    )

    # admin-guide-v3.ditamap (ProductX, v3, admin) -> lower score than user-guide-v3
    _write_topic(
        repo / "admin-backup.dita",
        topic_id="admin_backup",
        title="Cluster Backup and Disaster Recovery",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml=(
            "<p>Administrators can export configuration snapshots and run "
            "<codeph>kubectl apply -f backup-job.yaml</codeph> during maintenance windows.</p>"
        ),
    )
    _write_map(
        repo / "admin-guide-v3.ditamap",
        map_id="admin_guide_v3",
        title="ProductX v3 Administration Guide",
        product="ProductX",
        version="v3",
        audience="admin",
        topic_hrefs=["admin-backup.dita"],
    )

    # reference-v3.ditamap (ProductX, v3, admin) -> lowest score
    _write_topic(
        repo / "cli-reference.dita",
        root_tag="reference",
        body_tag="refbody",
        topic_id="cli_reference",
        title="CLI Flags Reference",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml=(
            "<section>"
            "<p>Reference manual for global flags: <codeph>--timeout</codeph>, "
            "<codeph>--verbose</codeph>, and <codeph>--config</codeph>.</p>"
            "</section>"
        ),
    )
    _write_map(
        repo / "reference-v3.ditamap",
        map_id="reference_v3",
        title="ProductX v3 CLI Reference",
        product="ProductX",
        version="v3",
        audience="admin",
        topic_hrefs=["cli-reference.dita"],
    )

    # user-guide-v2.ditamap (ProductX, v2, admin) -> wrong version, MUST NOT be proposed
    _write_topic(
        repo / "k8s-prereqs-v2.dita",
        root_tag="task",
        body_tag="taskbody",
        topic_id="k8s_prereqs_v2",
        title="Kubernetes Deployment Prerequisites v2",
        product="ProductX",
        version="v2",
        audience="admin",
        body_xml=(
            '<p>Legacy v2 Kubernetes cluster setup using <ph keyref="k8s-cli"/> '
            "and <codeph>kubectl apply -f namespace.yaml</codeph>.</p>"
        ),
    )
    _write_bookmap(
        repo / "user-guide-v2.ditamap",
        map_id="user_guide_v2",
        title="ProductX v2 User Guide",
        product="ProductX",
        version="v2",
        audience="admin",
        keydefs_xml=(
            '<keydef keys="k8s-cli">'
            "<topicmeta><keywords><keyword>kubectl</keyword></keywords></topicmeta>"
            "</keydef>"
        ),
        chapters_xml=(
            '<chapter navtitle="Ch 4: Kubernetes Deployment">\n'
            '    <topicref href="k8s-prereqs-v2.dita"/>\n'
            "  </chapter>"
        ),
    )

    # developer-guide-v3.ditamap (ProductX, v3, developer) -> wrong audience, MUST NOT be proposed
    _write_topic(
        repo / "dev-k8s-sdk.dita",
        topic_id="dev_k8s_sdk",
        title="Developing Custom Kubernetes Controllers",
        product="ProductX",
        version="v3",
        audience="developer",
        body_xml=(
            '<p>Developers extending ProductX with <ph keyref="k8s-cli"/> and '
            "<codeph>kubectl apply -f crd.yaml</codeph>.</p>"
        ),
    )
    _write_map(
        repo / "developer-guide-v3.ditamap",
        map_id="developer_guide_v3",
        title="ProductX v3 Developer Guide",
        product="ProductX",
        version="v3",
        audience="developer",
        keydefs_xml=(
            '<keydef keys="k8s-cli">'
            "<topicmeta><keywords><keyword>kubectl</keyword></keywords></topicmeta>"
            "</keydef>"
        ),
        topic_hrefs=["dev-k8s-sdk.dita"],
    )

    # orphan-notes.dita (ProductX, v3, admin) -> NOT in any map!
    _write_topic(
        repo / "orphan-notes.dita",
        topic_id="orphan_notes",
        title="Unlinked Migration Notes",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml="<p>Standalone notes that were never added to any DITA map.</p>",
    )

    index_repo(repo)
    return repo


def _create_install_k8s_topic(repo: Path, filename: str = "install-k8s.dita") -> Path:
    """Create the new install-k8s topic sharing commands, keyrefs, and k8s keywords."""
    return _write_topic(
        repo / filename,
        root_tag="task",
        body_tag="taskbody",
        topic_id="install_k8s",
        title="Installing ProductX on Kubernetes",
        shortdesc="Deploy ProductX into a Kubernetes cluster using kubectl and the ProductX operator manifest.",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml=(
            "<context>"
            '<p>Use <ph keyref="k8s-cli"/> to install ProductX Kubernetes services '
            "and configure cluster ingress routing.</p>"
            "</context>"
            "<steps>"
            "<step><cmd>Apply the ProductX Kubernetes operator manifest with "
            "<codeph>kubectl apply -f productx-operator.yaml</codeph>.</cmd></step>"
            "<step><cmd>Apply the ProductX deployment custom resource with "
            "<codeph>kubectl apply -f productx-cluster.yaml</codeph>.</cmd></step>"
            "<step><cmd>Confirm all Kubernetes pods enter Running state via "
            "<codeph>kubectl get pods -n productx</codeph>.</cmd></step>"
            "</steps>"
        ),
    )


def _create_duplicate_k8s_topic(repo: Path, filename: str = "install-k8s-copy.dita") -> Path:
    """Create a near-duplicate topic (>85% similar to k8s-prereqs.dita)."""
    return _write_topic(
        repo / filename,
        root_tag="task",
        body_tag="taskbody",
        topic_id="install_k8s_copy",
        title="Kubernetes Deployment Prerequisites",
        shortdesc="Prepare your Kubernetes cluster, RBAC permissions, and storage classes before deploying ProductX.",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml=(
            '<section id="k8s-copy-checklist">'
            "<p>Verify your Kubernetes cluster meets CPU, memory, and ingress controller "
            'requirements using <ph keyref="k8s-cli"/> before running workloads.</p>'
            "</section>"
            "<steps>"
            "<step><cmd>Check cluster nodes with <codeph>kubectl get nodes</codeph>.</cmd></step>"
            "<step><cmd>Create the target Kubernetes namespace with "
            "<codeph>kubectl apply -f namespace.yaml</codeph>.</cmd></step>"
            "<step><cmd>Verify storage class availability and Helm v3 client access.</cmd></step>"
            "</steps>"
        ),
    )


def test_placement_module_exports() -> None:
    """docgraph.placement must export all Phase 7 public classes, exceptions, and functions."""
    import docgraph.placement as placement

    expected = [
        "ApprovalRequiredError",
        "DuplicateMatch",
        "MapSuggestion",
        "PlacementProposal",
        "OrphanTopic",
        "InsertResult",
        "suggest_placement",
        "insert_topicref",
        "find_orphans",
    ]
    for symbol in expected:
        assert hasattr(placement, symbol), f"docgraph.placement missing export {symbol!r}"


@pytest.mark.parametrize(
    ("missing_kwargs", "label"),
    [
        ({"product": None}, "product"),
        ({"version": None}, "version"),
        ({"audience": None}, "audience"),
        ({"product": None, "version": None, "audience": None}, "all"),
    ],
)
def test_metadata_validation_missing_fields_asks_human(
    tmp_path: Path,
    missing_kwargs: dict[str, str | None],
    label: str,
) -> None:
    """Missing product, version, or audience must return needs_clarification with questions."""
    from docgraph.graph import GraphStore
    from docgraph.placement import suggest_placement

    repo = _build_productx_repo(tmp_path / f"repo_{label}")
    new_topic = _write_topic(
        repo / "incomplete-topic.dita",
        topic_id="incomplete_topic",
        title="Incomplete Kubernetes Guide",
        body_xml="<p>Run <codeph>kubectl apply -f app.yaml</codeph>.</p>",
        **missing_kwargs,
    )

    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        proposal = suggest_placement(store, new_topic, repo_path=repo)

    assert proposal.status == "needs_clarification"
    assert len(proposal.questions) >= 1
    assert proposal.suggestions == []


def test_candidate_map_scoring_and_top2_proposal(tmp_path: Path) -> None:
    """install-k8s (ProductX, v3, admin) proposes user-guide-v3 Ch 4 after k8s-prereqs.dita."""
    from docgraph.graph import GraphStore
    from docgraph.placement import MapSuggestion, PlacementProposal, suggest_placement

    repo = _build_productx_repo(tmp_path / "repo")
    new_topic = _create_install_k8s_topic(repo)

    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        proposal = suggest_placement(store, new_topic, repo_path=repo)

    assert isinstance(proposal, PlacementProposal)
    assert proposal.status == "proposed"
    assert proposal.blocked is False
    assert 1 <= len(proposal.suggestions) <= 2
    assert all(isinstance(s, MapSuggestion) for s in proposal.suggestions)

    top = proposal.suggestions[0]
    assert top.map_file_path == "user-guide-v3.ditamap"
    assert "Ch 4" in top.chapter_title
    assert "Kubernetes Deployment" in top.chapter_title
    assert top.insert_after_file == "k8s-prereqs.dita"

    suggested_maps = [s.map_file_path for s in proposal.suggestions]
    assert "user-guide-v2.ditamap" not in suggested_maps
    assert "developer-guide-v3.ditamap" not in suggested_maps
    assert "reference-v3.ditamap" not in suggested_maps
    if len(proposal.suggestions) == 2:
        assert proposal.suggestions[1].map_file_path == "admin-guide-v3.ditamap"
        assert proposal.suggestions[0].score > proposal.suggestions[1].score


def test_duplicate_check_blocks_and_suggests_xref_and_conref(tmp_path: Path) -> None:
    """Near-duplicate topic (>0.85 similarity) must block and suggest xref + conref reuse."""
    from docgraph.graph import GraphStore
    from docgraph.placement import DuplicateMatch, suggest_placement

    repo = _build_productx_repo(tmp_path / "repo")
    dup_topic = _create_duplicate_k8s_topic(repo)

    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        proposal = suggest_placement(store, dup_topic, repo_path=repo)

    assert proposal.status == "blocked_duplicate"
    assert proposal.blocked is True
    assert len(proposal.duplicate_matches) >= 1

    match = proposal.duplicate_matches[0]
    assert isinstance(match, DuplicateMatch)
    assert match.similarity > 0.85
    assert match.suggested_xref.strip()
    assert match.suggested_conref.strip()
    assert "k8s-prereqs.dita" in match.suggested_xref
    assert "k8s-prereqs.dita" in match.suggested_conref


def test_insert_topicref_requires_human_approval_and_inserts_into_ch4(tmp_path: Path) -> None:
    """insert_topicref must raise ApprovalRequiredError unless approved=True, then insert cleanly."""
    from docgraph.parser import safe_parse_dita_file
    from docgraph.placement import ApprovalRequiredError, InsertResult, insert_topicref

    repo = _build_productx_repo(tmp_path / "repo")
    new_topic = _create_install_k8s_topic(repo)
    map_path = repo / "user-guide-v3.ditamap"
    before_bytes = map_path.read_bytes()
    before_sha = hashlib.sha256(before_bytes).hexdigest()

    with pytest.raises(ApprovalRequiredError):
        insert_topicref(
            repo_path=repo,
            new_topic_path=new_topic,
            map_path=map_path,
            insert_after="k8s-prereqs.dita",
            approved=False,
        )

    assert hashlib.sha256(map_path.read_bytes()).hexdigest() == before_sha

    result = insert_topicref(
        repo_path=repo,
        new_topic_path=new_topic,
        map_path=map_path,
        insert_after="k8s-prereqs.dita",
        approved=True,
    )
    assert isinstance(result, InsertResult)

    # Verify valid XML and exact placement inside Ch 4 immediately after k8s-prereqs.dita
    root = _parse_xml(map_path)
    ch4 = None
    for el in root.iter():
        if isinstance(el.tag, str) and _localname(el) in {"chapter", "topicref"}:
            if "Ch 4" in (el.attrib.get("navtitle") or ""):
                ch4 = el
                break
    assert ch4 is not None, "Expected Ch 4 element in user-guide-v3.ditamap"

    ch4_hrefs = [
        child.attrib.get("href", "")
        for child in ch4
        if isinstance(child.tag, str) and _localname(child) == "topicref"
    ]
    assert "k8s-prereqs.dita" in ch4_hrefs
    assert "install-k8s.dita" in ch4_hrefs
    assert ch4_hrefs.index("install-k8s.dita") == ch4_hrefs.index("k8s-prereqs.dita") + 1

    parsed_map, err = safe_parse_dita_file(map_path, root_dir=repo)
    assert err is None
    assert parsed_map is not None
    assert any(ref.href == "install-k8s.dita" for ref in parsed_map.topicrefs)


def test_orphan_detection_api_and_cli(tmp_path: Path) -> None:
    """find_orphans(store) and `docgraph orphans --repo` detect orphan-notes.dita only."""
    from docgraph.cli.main import app
    from docgraph.graph import GraphStore
    from docgraph.placement import OrphanTopic, find_orphans

    repo = _build_productx_repo(tmp_path / "repo")
    db_path = repo / ".docgraph" / "docgraph.db"

    with GraphStore(db_path) as store:
        orphans = find_orphans(store)

    assert all(isinstance(o, OrphanTopic) for o in orphans)
    orphan_paths = {o.file_path for o in orphans}
    assert "orphan-notes.dita" in orphan_paths

    # Topics referenced in user-guide-v3.ditamap (and other maps) must NOT be listed as orphans
    for mapped_topic in (
        "overview.dita",
        "configuration.dita",
        "security-rbac.dita",
        "k8s-prereqs.dita",
        "k8s-upgrade.dita",
        "admin-backup.dita",
        "cli-reference.dita",
        "k8s-prereqs-v2.dita",
        "dev-k8s-sdk.dita",
    ):
        assert mapped_topic not in orphan_paths

    runner = CliRunner()
    cli_res = runner.invoke(app, ["orphans", "--repo", str(repo)])
    assert cli_res.exit_code == 0, cli_res.stdout
    assert "orphan-notes.dita" in cli_res.stdout
    assert "k8s-prereqs.dita" not in cli_res.stdout


def test_cli_placement_suggest_and_approval_gated_insert(tmp_path: Path) -> None:
    """CLI `docgraph placement` suggests cleanly, blocks --insert without --approve, and inserts with --approve."""
    from docgraph.cli.main import app

    repo = _build_productx_repo(tmp_path / "repo")
    new_topic = _create_install_k8s_topic(repo)
    map_path = repo / "user-guide-v3.ditamap"
    before_sha = hashlib.sha256(map_path.read_bytes()).hexdigest()

    runner = CliRunner()

    # 1. Suggest placement cleanly
    suggest_res = runner.invoke(
        app,
        ["placement", "--new-topic", str(new_topic), "--repo", str(repo)],
    )
    assert suggest_res.exit_code == 0, suggest_res.stdout
    assert "user-guide-v3.ditamap" in suggest_res.stdout
    assert "k8s-prereqs.dita" in suggest_res.stdout

    # 2. Attempting --insert without --approve must exit non-zero and leave map untouched
    blocked_res = runner.invoke(
        app,
        ["placement", "--new-topic", str(new_topic), "--repo", str(repo), "--insert"],
    )
    assert blocked_res.exit_code != 0
    assert hashlib.sha256(map_path.read_bytes()).hexdigest() == before_sha

    # 3. With --insert --approve must exit 0 and insert <topicref> into Ch 4 after k8s-prereqs.dita
    approved_res = runner.invoke(
        app,
        [
            "placement",
            "--new-topic",
            str(new_topic),
            "--repo",
            str(repo),
            "--insert",
            "--approve",
        ],
    )
    assert approved_res.exit_code == 0, approved_res.stdout

    root = _parse_xml(map_path)
    ch4 = None
    for el in root.iter():
        if isinstance(el.tag, str) and _localname(el) in {"chapter", "topicref"}:
            if "Ch 4" in (el.attrib.get("navtitle") or ""):
                ch4 = el
                break
    assert ch4 is not None
    ch4_hrefs = [
        child.attrib.get("href", "")
        for child in ch4
        if isinstance(child.tag, str) and _localname(child) == "topicref"
    ]
    assert "install-k8s.dita" in ch4_hrefs
    assert ch4_hrefs.index("install-k8s.dita") == ch4_hrefs.index("k8s-prereqs.dita") + 1


def _write_raw_map(
    path: Path,
    *,
    map_id: str,
    title: str,
    topic_hrefs: list[str],
    doctype: str = "",
) -> Path:
    """Write a DITA map XML file without <topicmeta> and with optional DOCTYPE."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doctype_line = f"{doctype}\n" if doctype else ""
    refs_xml = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_hrefs)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
{doctype_line}<map id="{map_id}" title="{title}">
  <title>{title}</title>
  {refs_xml}
</map>
""",
        encoding="utf-8",
    )
    return path


def test_wrong_version_map_without_topicmeta_excluded(tmp_path: Path) -> None:
    """map_v2.ditamap without <topicmeta> containing a shared v3.0 topic must not be suggested for v3.0."""
    from docgraph.graph import GraphStore
    from docgraph.indexer import index_repo
    from docgraph.placement import suggest_placement

    repo = tmp_path / "repo"

    _write_topic(
        repo / "topic_install_v2.dita",
        topic_id="topic_install_v2",
        title="Installing NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        audience="administrator",
        body_xml="<p>Deploy NimbusX 2.0 with <codeph>nimbusctl init --v2</codeph>.</p>",
    )
    _write_topic(
        repo / "topic_shared.dita",
        topic_id="topic_shared",
        title="NimbusX Shared Architecture Overview",
        product="NimbusX",
        version="3.0",
        audience="all",
        body_xml="<p>Inspect NimbusX cluster status using <codeph>nimbusctl status</codeph>.</p>",
    )
    _write_topic(
        repo / "topic_install_v3.dita",
        topic_id="topic_install_v3",
        title="Installing NimbusX 3.0",
        product="NimbusX",
        version="3.0",
        audience="administrator",
        body_xml="<p>Deploy NimbusX 3.0 with <codeph>nimbusctl deploy --cluster</codeph>.</p>",
    )

    _write_raw_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0 Documentation",
        topic_hrefs=["topic_install_v2.dita", "topic_shared.dita"],
    )
    _write_raw_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Documentation",
        topic_hrefs=["topic_install_v3.dita", "topic_shared.dita"],
    )

    index_repo(repo)

    new_topic = _write_topic(
        repo / "new_admin_alerts.dita",
        topic_id="new_admin_alerts",
        title="Configuring NimbusX 3.0 Cluster Alerts",
        product="NimbusX",
        version="3.0",
        audience="administrator",
        body_xml=(
            "<p>Administrators configure alert webhooks with "
            "<codeph>nimbusctl deploy --cluster</codeph> and "
            "<codeph>nimbusctl alerts enable</codeph>.</p>"
        ),
    )

    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        proposal = suggest_placement(store, new_topic, repo_path=repo)

    assert proposal.status == "proposed"
    suggested_maps = [s.map_file_path for s in proposal.suggestions]
    assert "map_v2.ditamap" not in suggested_maps
    assert "map_v3.ditamap" in suggested_maps


def test_developer_only_map_with_shared_all_topic_excluded_for_administrator(
    tmp_path: Path,
) -> None:
    """A developer-only map containing an audience='all' shared topic must not match administrator."""
    from docgraph.graph import GraphStore
    from docgraph.indexer import index_repo
    from docgraph.placement import suggest_placement

    repo = tmp_path / "repo"

    _write_topic(
        repo / "topic_shared.dita",
        topic_id="topic_shared",
        title="NimbusX Shared Architecture Overview",
        product="NimbusX",
        version="3.0",
        audience="all",
        body_xml="<p>Inspect NimbusX cluster status using <codeph>nimbusctl status</codeph>.</p>",
    )
    _write_topic(
        repo / "topic_dev_sdk.dita",
        topic_id="topic_dev_sdk",
        title="NimbusX Go SDK Extensions",
        product="NimbusX",
        version="3.0",
        audience="developer",
        body_xml="<p>Developers scaffold plugins with <codeph>nimbusctl sdk init</codeph>.</p>",
    )
    _write_topic(
        repo / "topic_admin_ops.dita",
        topic_id="topic_admin_ops",
        title="NimbusX Cluster Operations",
        product="NimbusX",
        version="3.0",
        audience="administrator",
        body_xml="<p>Administrators verify node health with <codeph>nimbusctl cluster health</codeph>.</p>",
    )

    _write_raw_map(
        repo / "map_dev_only.ditamap",
        map_id="map_dev_only",
        title="NimbusX 3.0 Developer Guide",
        topic_hrefs=["topic_dev_sdk.dita", "topic_shared.dita"],
    )
    _write_raw_map(
        repo / "map_admin.ditamap",
        map_id="map_admin",
        title="NimbusX 3.0 Administrator Guide",
        topic_hrefs=["topic_admin_ops.dita", "topic_shared.dita"],
    )

    index_repo(repo)

    new_topic = _write_topic(
        repo / "new_admin_rbac.dita",
        topic_id="new_admin_rbac",
        title="Configuring NimbusX RBAC Audit Policies",
        product="NimbusX",
        version="3.0",
        audience="administrator",
        body_xml=(
            "<p>Administrators enforce RBAC audit policies using "
            "<codeph>nimbusctl cluster health</codeph> and "
            "<codeph>nimbusctl status</codeph>.</p>"
        ),
    )

    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        proposal = suggest_placement(store, new_topic, repo_path=repo)

    assert proposal.status == "proposed"
    suggested_maps = [s.map_file_path for s in proposal.suggestions]
    assert "map_dev_only.ditamap" not in suggested_maps
    assert "map_admin.ditamap" in suggested_maps


def test_insert_topicref_rejects_outside_repo_path(tmp_path: Path) -> None:
    """insert_topicref must reject new_topic_path outside repo_path with ValueError even when approved=True."""
    from docgraph.placement import insert_topicref

    repo = _build_productx_repo(tmp_path / "repo")
    outside_topic = _write_topic(
        tmp_path / "outside.dita",
        topic_id="outside_topic",
        title="Outside Repository Topic",
        body_xml="<p>This file lives outside the repository root.</p>",
    )
    map_path = repo / "user-guide-v3.ditamap"
    before_sha = hashlib.sha256(map_path.read_bytes()).hexdigest()

    with pytest.raises(ValueError):
        insert_topicref(
            repo_path=repo,
            new_topic_path=outside_topic,
            map_path=map_path,
            approved=True,
        )

    with pytest.raises(ValueError):
        insert_topicref(
            repo_path=repo,
            new_topic_path=Path("../outside.dita"),
            map_path=map_path,
            approved=True,
        )

    assert hashlib.sha256(map_path.read_bytes()).hexdigest() == before_sha


def test_insert_topicref_subdirectory_posix_href_and_doctype_preserved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inserting subdirectory topics via API and CWD-relative CLI writes POSIX href and preserves DOCTYPE."""
    from docgraph.cli.main import app
    from docgraph.indexer import index_repo
    from docgraph.placement import insert_topicref

    repo = tmp_path / "repo"
    doctype = '<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">'

    _write_topic(
        repo / "sub" / "topics" / "existing.dita",
        topic_id="sub_existing",
        title="Subdirectory Existing Topic",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml="<p>Configure subdirectory services with <codeph>productx-ctl init</codeph>.</p>",
    )
    map_path = repo / "sub" / "guides" / "sub-guide.ditamap"
    map_path.parent.mkdir(parents=True, exist_ok=True)
    map_path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
{doctype}
<map id="sub_guide" title="ProductX v3 Subdirectory Guide">
  <title>ProductX v3 Subdirectory Guide</title>
  <topicmeta>
    <prodinfo>
      <prodname>ProductX</prodname>
      <vrmlist><vrm version="v3"/></vrmlist>
    </prodinfo>
    <audience type="admin"/>
  </topicmeta>
  <topicref href="../topics/existing.dita"/>
</map>
""",
        encoding="utf-8",
    )

    index_repo(repo)

    sub_topic = _write_topic(
        repo / "sub" / "topics" / "new-sub-topic.dita",
        topic_id="new_sub_topic",
        title="Subdirectory Networking Setup",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml="<p>Apply ingress rules with <codeph>productx-ctl net apply</codeph>.</p>",
    )

    res = insert_topicref(
        repo_path=repo,
        new_topic_path=sub_topic,
        map_path=map_path,
        insert_after="../topics/existing.dita",
        approved=True,
    )
    assert res.inserted is True

    raw_after_api = map_path.read_text(encoding="utf-8")
    assert doctype in raw_after_api
    hrefs_after_api = [
        el.attrib.get("href", "")
        for el in _parse_xml(map_path).iter()
        if isinstance(el.tag, str) and _localname(el) == "topicref"
    ]
    assert "../topics/new-sub-topic.dita" in hrefs_after_api
    assert all("\\" not in h for h in hrefs_after_api)
    assert hrefs_after_api.index("../topics/new-sub-topic.dita") == (
        hrefs_after_api.index("../topics/existing.dita") + 1
    )

    cli_topic = _write_topic(
        repo / "sub" / "topics" / "cli-sub-topic.dita",
        topic_id="cli_sub_topic",
        title="Subdirectory Storage Backup",
        product="ProductX",
        version="v3",
        audience="admin",
        body_xml="<p>Snapshot persistent volumes using <codeph>productx-ctl backup run</codeph>.</p>",
    )
    assert cli_topic.exists()

    monkeypatch.chdir(repo)
    runner = CliRunner()
    cli_res = runner.invoke(
        app,
        [
            "placement",
            "--new-topic",
            "./sub/topics/cli-sub-topic.dita",
            "--map",
            "./sub/guides/sub-guide.ditamap",
            "--repo",
            ".",
            "--insert",
            "--approve",
        ],
    )
    assert cli_res.exit_code == 0, cli_res.stdout

    raw_after_cli = map_path.read_text(encoding="utf-8")
    assert doctype in raw_after_cli
    hrefs_after_cli = [
        el.attrib.get("href", "")
        for el in _parse_xml(map_path).iter()
        if isinstance(el.tag, str) and _localname(el) == "topicref"
    ]
    assert "../topics/cli-sub-topic.dita" in hrefs_after_cli
    assert all("\\" not in h for h in hrefs_after_cli)


def test_insert_topicref_prevents_duplicate_topicref(tmp_path: Path) -> None:
    """Calling insert_topicref a second time for the same topic must return inserted=False without duplicating."""
    from docgraph.placement import insert_topicref

    repo = _build_productx_repo(tmp_path / "repo")
    new_topic = _create_install_k8s_topic(repo)
    map_path = repo / "user-guide-v3.ditamap"

    first = insert_topicref(
        repo_path=repo,
        new_topic_path=new_topic,
        map_path=map_path,
        insert_after="k8s-prereqs.dita",
        approved=True,
    )
    assert first.approved is True
    assert first.inserted is True
    after_first_sha = hashlib.sha256(map_path.read_bytes()).hexdigest()

    second = insert_topicref(
        repo_path=repo,
        new_topic_path=new_topic,
        map_path=map_path,
        insert_after="k8s-prereqs.dita",
        approved=True,
    )
    assert second.approved is True
    assert second.inserted is False
    assert hashlib.sha256(map_path.read_bytes()).hexdigest() == after_first_sha

    hrefs = [
        el.attrib.get("href", "")
        for el in _parse_xml(map_path).iter()
        if isinstance(el.tag, str) and _localname(el) == "topicref"
    ]
    assert hrefs.count("install-k8s.dita") == 1
