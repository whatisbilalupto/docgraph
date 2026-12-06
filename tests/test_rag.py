"""Tests for DocGraph GraphRAG (`docgraph/rag/`)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from docgraph.api.main import create_app
from docgraph.indexer.indexer import index_repo
from docgraph.rag import answer, build_index, retrieve


def _write_topic(
    path: Path,
    topic_id: str,
    title: str,
    body: str,
    *,
    product: str = "nimbusx",
    version: str = "2.0",
    status: str = "active",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<topic id="{topic_id}" status="{status}">\n'
        f"  <title>{title}</title>\n"
        f"  <prolog><metadata><prodinfo><prodname>{product}</prodname>"
        f'<vrmlist><vrm version="{version}"/></vrmlist></prodinfo></metadata></prolog>\n'
        f"  <body>{body}</body>\n"
        "</topic>\n",
        encoding="utf-8",
    )
    return path


def _setup_rag_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(
        repo / "k8s-deploy.dita",
        "k8s-deploy",
        "Deploy NimbusX on Kubernetes",
        '<p>Use Helm charts to deploy NimbusX clusters cleanly. '
        'See <xref href="prereqs.dita">Prerequisites</xref> first.</p>',
        version="3.0",
    )
    _write_topic(
        repo / "prereqs.dita",
        "prereqs",
        "Kubernetes Prerequisites",
        "<p>Requires Kubernetes 1.29 and Helm 3.14 installed.</p>",
        version="3.0",
    )
    _write_topic(
        repo / "legacy-install.dita",
        "legacy-install",
        "Deprecated Kubernetes v1 Guide",
        "<p>Old Kubernetes 1.18 cluster bootstrap instructions.</p>",
        version="1.0",
        status="deprecated",
    )
    (repo / "guide.ditamap").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<map id="g"><title>G</title>'
        '<topicref href="k8s-deploy.dita"/><topicref href="prereqs.dita"/>'
        "</map>\n",
        encoding="utf-8",
    )
    index_repo(repo, db_path=db)
    return repo, db


def test_rag_build_index_uses_fts5(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    res = build_index(repo, db)
    assert res["indexed_topics"] == 3
    assert res["backend"] == "fts5"
    assert res["fts5_enabled"] is True


def test_rag_build_index_and_retrieve_like_fallback(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    res = build_index(repo, db, force_like=True)
    assert res["backend"] == "like"
    assert res["fts5_enabled"] is False

    hits = retrieve("Helm charts", db, force_like=True)
    assert len(hits) >= 1
    assert hits[0]["topic_id"] == "k8s-deploy"
    assert hits[0]["backend"] == "like"


def test_rag_retrieve_includes_one_hop_neighbors(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    build_index(repo, db)

    hits = retrieve("Helm charts", db, top_k=5)
    assert len(hits) >= 1
    k8s = hits[0]
    assert k8s["topic_id"] == "k8s-deploy"
    neighbor_keys = {n["node_key"] for n in k8s["neighbors"]}
    assert any("prereqs.dita" in nk or "guide.ditamap" in nk for nk in neighbor_keys)


def test_rag_retrieve_excludes_deprecated_and_filters_version(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    build_index(repo, db)

    hits = retrieve("Kubernetes cluster", db, top_k=10)
    ids = {h["topic_id"] for h in hits}
    assert "legacy-install" not in ids

    v2_hits = retrieve("Kubernetes", db, product="nimbusx", version="2.0")
    assert v2_hits == []


def test_rag_retrieve_sanitizes_punctuation(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    build_index(repo, db)

    hits = retrieve("Helm? charts: (cluster)!", db)
    assert len(hits) >= 1


def test_rag_answer_extractive_grounded(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    build_index(repo, db)

    res = answer("How do I deploy NimbusX with Helm charts?", db)
    assert res["confidence"] > 0
    assert "Helm charts" in res["answer"]
    assert len(res["sources"]) >= 1
    assert {s["topic_id"] for s in res["sources"]} <= {"k8s-deploy", "prereqs"}


def test_rag_answer_no_match_zero_hallucination(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    build_index(repo, db)

    res = answer("quantumblockchainfoobar nonexistent", db)
    assert res == {"answer": "No relevant topics found", "sources": [], "confidence": 0}


def test_rag_answer_empty_query(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    build_index(repo, db)

    res = answer("   ", db)
    assert res["answer"] == "No relevant topics found"
    assert res["sources"] == []
    assert res["confidence"] == 0


def test_api_rag_index_search_ask(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    client = TestClient(create_app(repo_path=repo, db_path=db))

    idx_r = client.post("/api/rag/index", json={})
    assert idx_r.status_code == 200
    assert idx_r.json()["indexed_topics"] == 3

    srch_r = client.get("/api/rag/search?q=Helm&version=3.0")
    assert srch_r.status_code == 200
    assert srch_r.json()["count"] >= 1

    ask_r = client.post("/api/rag/ask", json={"query": "Helm 3.14", "version": "3.0"})
    assert ask_r.status_code == 200
    assert ask_r.json()["confidence"] > 0
    assert len(ask_r.json()["sources"]) >= 1


def test_api_rag_ask_no_match(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    client = TestClient(create_app(repo_path=repo, db_path=db))
    client.post("/api/rag/index", json={})

    ask_r = client.post("/api/rag/ask", json={"query": "unmatchedxyztoken"})
    assert ask_r.status_code == 200
    assert ask_r.json() == {"answer": "No relevant topics found", "sources": [], "confidence": 0}


def test_api_rag_empty_query_400(tmp_path: Path) -> None:
    repo, db = _setup_rag_repo(tmp_path)
    client = TestClient(create_app(repo_path=repo, db_path=db))
    assert client.post("/api/rag/ask", json={"query": ""}).status_code == 400
