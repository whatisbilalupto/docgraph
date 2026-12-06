"""Tests for DocGraph Auto-Fix (`docgraph/autofix/`)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from docgraph.api.main import create_app
from docgraph.autofix import (
    fix_broken_link,
    fix_empty_topics,
    fix_heading_hierarchy,
    list_autofix_history,
    normalize_whitespace,
)
from docgraph.indexer.indexer import index_repo


def _write_topic(path: Path, topic_id: str, title: str, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<topic id="{topic_id}"><title>{title}</title><body>{body}</body></topic>\n',
        encoding="utf-8",
    )
    return path


def test_fix_broken_link_high_confidence_preview_and_apply(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "install-kubernetes.dita", "k8s", "Install K8s", "<p>Guide</p>")
    _write_topic(
        repo / "overview.dita",
        "ov",
        "Overview",
        '<p>See <xref href="install-kubernets.dita">K8s</xref>.</p>',
    )
    index_repo(repo, db_path=db)

    prev = fix_broken_link(repo, "overview.dita", "install-kubernets.dita", apply=False)
    assert prev["confidence"] >= 0.85
    assert prev["eligible"] is True
    assert prev["applied"] is False
    assert prev["suggested_href"] == "install-kubernetes.dita"

    applied = fix_broken_link(repo, "overview.dita", "install-kubernets.dita", db_path=db, apply=True)
    assert applied["applied"] is True
    assert 'href="install-kubernetes.dita"' in (repo / "overview.dita").read_text(encoding="utf-8")
    assert len(list_autofix_history(db)) == 1


def test_fix_broken_link_low_confidence_suggests_only(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "billing-invoices.dita", "bill", "Billing", "<p>Invoices</p>")
    _write_topic(
        repo / "overview.dita",
        "ov",
        "Overview",
        '<p>See <xref href="completely-unrelated-xyz.dita">X</xref>.</p>',
    )

    res = fix_broken_link(repo, "overview.dita", "completely-unrelated-xyz.dita", db_path=db, apply=True)
    assert res["confidence"] < 0.85
    assert res["eligible"] is False
    assert res["applied"] is False
    assert res["action"] == "suggestion_only"
    assert list_autofix_history(db) == []


def test_fix_broken_link_preserves_fragment_and_conref(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "shared-warnings.dita", "sw", "Warnings", '<p id="w1">Careful.</p>')
    _write_topic(
        repo / "task.dita",
        "tk",
        "Task",
        '<p conref="shared-warnigs.dita#sw/w1"/>',
    )

    res = fix_broken_link(repo, "task.dita", "shared-warnigs.dita#sw/w1", db_path=db, apply=True)
    assert res["applied"] is True
    assert res["suggested_href"] == "shared-warnings.dita#sw/w1"
    assert 'conref="shared-warnings.dita#sw/w1"' in (repo / "task.dita").read_text(encoding="utf-8")


def test_normalize_whitespace_preserves_codeblock() -> None:
    xml = (
        '<topic id="t1"><title>  My   Title  </title>'
        '<body><p>Hello     world\n  text.</p>'
        '<codeblock>  indented   code  \n    line2</codeblock></body></topic>'
    )
    res = normalize_whitespace(xml)
    assert res["modified"] is True
    assert "<title>My Title</title>" in res["xml"]
    assert "<p>Hello world text.</p>" in res["xml"]
    assert "  indented   code  \n    line2" in res["xml"]


def test_fix_heading_hierarchy_repairs_gaps_and_bold_title() -> None:
    xml = (
        '<topic id="t2"><title>Top</title><body>'
        '<section outputclass="h4"><p><b>Section Name</b></p><p>Body</p></section>'
        '<section outputclass="h5"><title>Next</title></section>'
        '</body></topic>'
    )
    res = fix_heading_hierarchy(xml)
    assert res["fixes"] >= 2
    assert 'outputclass="h2"' in res["xml"]
    assert "<title>Section Name</title>" in res["xml"]


def test_fix_empty_topics_removes_empty_nodes_and_adds_title() -> None:
    xml = '<topic id="orphan-topic"><body><p/><note>   </note><p>Real text</p></body></topic>'
    res = fix_empty_topics(xml)
    assert res["modified"] is True
    assert "<title>Orphan Topic</title>" in res["xml"]
    assert "<note" not in res["xml"]
    assert "Real text" in res["xml"]


def test_autofix_path_security_and_missing_file(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(PermissionError):
        fix_broken_link(repo, "../escape.dita", "a.dita")
    with pytest.raises(FileNotFoundError):
        fix_broken_link(repo, "missing.dita", "a.dita")


def test_api_autofix_preview_does_not_modify_db_or_file(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "install-kubernetes.dita", "k8s", "Install K8s", "<p>Guide</p>")
    src = _write_topic(
        repo / "overview.dita",
        "ov",
        "Overview",
        '<p>Broken   link <xref href="install-kubernets.dita">K8s</xref>.</p>',
    )
    before = src.read_text(encoding="utf-8")
    index_repo(repo, db_path=db)

    client = TestClient(create_app(repo_path=repo, db_path=db))
    resp = client.post(
        "/api/autofix/preview",
        json={"file_path": "overview.dita", "broken_href": "install-kubernets.dita", "normalize": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["broken_link_fix"]["eligible"] is True
    assert data["normalization"]["whitespace_changes"] >= 1
    assert src.read_text(encoding="utf-8") == before
    assert client.get("/api/autofix/history").json()["history"] == []


def test_api_autofix_apply_confidence_gate_and_history(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "install-kubernetes.dita", "k8s", "Install K8s", "<p>Guide</p>")
    _write_topic(
        repo / "overview.dita",
        "ov",
        "Overview",
        '<p><xref href="install-kubernets.dita">K8s</xref> <xref href="zzz.dita">Z</xref></p>',
    )
    index_repo(repo, db_path=db)

    client = TestClient(create_app(repo_path=repo, db_path=db))
    # Low confidence blocked
    low_resp = client.post(
        "/api/autofix/apply",
        json={"file_path": "overview.dita", "broken_href": "zzz.dita", "actor": "bob"},
    )
    assert low_resp.status_code == 200
    assert low_resp.json()["applied"] is False

    # High confidence applied and logged
    hi_resp = client.post(
        "/api/autofix/apply",
        json={"file_path": "overview.dita", "broken_href": "install-kubernets.dita", "actor": "alice"},
    )
    assert hi_resp.status_code == 200
    assert hi_resp.json()["applied"] is True

    hist = client.get("/api/autofix/history").json()["history"]
    assert len(hist) == 1
    assert hist[0]["actor"] == "alice"
    assert hist[0]["fixed_value"] == "install-kubernetes.dita"


def test_api_autofix_error_codes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))
    assert client.post("/api/autofix/preview", json={"file_path": "../bad.dita"}).status_code == 403
    assert client.post("/api/autofix/apply", json={"file_path": "missing.dita"}).status_code == 404
