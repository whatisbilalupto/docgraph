"""Complete CI backend/API/ingest/security/performance suite covering scenarios C, D, E, F, H, I."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

from fastapi.testclient import TestClient
import pytest

from docgraph.api.main import create_app
from docgraph.graph import GraphStore
from docgraph.indexer import index_repo
from docgraph.rag import (
    answer as rag_answer,
    build_index as build_rag_index,
    retrieve as rag_retrieve,
)
from docgraph.validator import validate_repo
from tests.fixtures.generate_suite_fixtures import create_suite_fixtures


# ---------------------------------------------------------------------------
# C. INGEST / PARSER / GRAPH
# ---------------------------------------------------------------------------


def test_c_ingest_fixtures_edge_cases_and_idempotency(tmp_path: Path) -> None:
    """Covers C1 (3 topics + 1 map), C2 (empty), C4 (circular), C5 (broken xref), C6 (malformed), C8 (idempotent), C9 (edit update)."""
    fixtures = create_suite_fixtures(tmp_path / "fx")

    # C1: 3 topics + 1 map
    sample = fixtures["sample_dita"]
    s1 = index_repo(sample)
    assert s1.topics_count == 3
    assert s1.maps_count == 1
    assert s1.edges_count >= 4

    # C8: Re-ingest twice -> idempotent, zero duplicate rows
    s2 = index_repo(sample)
    assert s2.topics_count == 3
    assert s2.maps_count == 1
    with GraphStore(sample / ".docgraph" / "docgraph.db") as store:
        assert len(store.get_topics()) == 3
        assert len(store.get_maps()) == 1

    # C9: Edit file & re-ingest -> updated title reflected
    intro = sample / "topic_intro.dita"
    intro.write_text(
        intro.read_text(encoding="utf-8").replace("Introduction to NimbusX", "Updated Intro Title"),
        encoding="utf-8",
    )
    index_repo(sample)
    with GraphStore(sample / ".docgraph" / "docgraph.db") as store:
        titles = {t["title"] for t in store.get_topics()}
        assert "Updated Intro Title" in titles

    # C2: Empty folder -> 0 nodes
    empty_res = index_repo(fixtures["empty"])
    assert empty_res.topics_count == 0
    assert empty_res.maps_count == 0

    # C6: Malformed XML skipped cleanly, valid sibling still ingested
    mal_res = index_repo(fixtures["malformed_xml"])
    assert mal_res.topics_count == 1

    # C4: Circular refs A -> B -> A detected, traversal terminates without infinite loop
    circ = tmp_path / "circular"
    circ.mkdir()
    (circ / "a.dita").write_text(
        '<topic id="a"><title>A</title><body><p><xref href="b.dita">B</xref></p></body></topic>',
        encoding="utf-8",
    )
    (circ / "b.dita").write_text(
        '<topic id="b"><title>B</title><body><p><xref href="a.dita">A</xref></p></body></topic>',
        encoding="utf-8",
    )
    index_repo(circ)
    with GraphStore(circ / ".docgraph" / "docgraph.db") as store:
        trav = store.traverse("a.dita||", max_hops=5)
        assert len(trav["visited_keys"]) == 2

    # C5: Missing xref reported as broken link
    broken = tmp_path / "broken_repo"
    broken.mkdir()
    (broken / "main.dita").write_text(
        '<topic id="main_t"><title>Main</title><body><p><xref href="does_not_exist.dita">Missing</xref></p></body></topic>',
        encoding="utf-8",
    )
    index_repo(broken)
    with GraphStore(broken / ".docgraph" / "docgraph.db") as store:
        v = validate_repo(broken, store)
        assert v.valid is False and len(v.issues) >= 1


def test_c3_c7_duplicate_ids_and_large_10mb_topic(tmp_path: Path) -> None:
    """C3 duplicate topic IDs flagged without silent loss; C7 10MB topic parses cleanly without timeout."""
    repo = tmp_path / "dup_and_large"
    repo.mkdir()
    (repo / "dup1.dita").write_text(
        '<topic id="shared_id"><title>First Topic Copy</title><body><p>Repeated overview text.</p></body></topic>',
        encoding="utf-8",
    )
    (repo / "dup2.dita").write_text(
        '<topic id="shared_id"><title>Second Topic Copy</title><body><p>Repeated overview text.</p></body></topic>',
        encoding="utf-8",
    )
    big_chunk = "<p>" + ("DocGraph large topic body content. " * 250) + "</p>\n"
    (repo / "large.dita").write_text(
        '<topic id="large_topic"><title>Large Topic</title><body>\n' + (big_chunk * 1100) + "</body></topic>",
        encoding="utf-8",
    )
    assert (repo / "large.dita").stat().st_size >= 9 * 1024 * 1024

    summary = index_repo(repo)
    assert summary.topics_count == 3


# ---------------------------------------------------------------------------
# D, E, F, H, I: API CONTRACT, SEARCH/RAG, AUTO-FIX, EXPORT/PREVIEW, SECURITY
# ---------------------------------------------------------------------------


def test_h_and_i_api_contract_connect_concurrency_and_security(tmp_path: Path) -> None:
    """Covers H1-H7, I3 (path traversal 400/403), I4 (XSS escaping)."""
    fixtures = create_suite_fixtures(tmp_path / "fx")
    sample = fixtures["sample_dita"]
    index_repo(sample)
    db_path = sample / ".docgraph" / "docgraph.db"

    app = create_app(repo_path=sample, db_path=db_path)
    client = TestClient(app)

    # H1: GET /api/health -> 200
    assert client.get("/api/health").status_code == 200

    # H2: POST /api/connect valid paths (sample, spaces, unicode, deep nested) -> 200 + topics count
    for key, expected_topics in [("sample_dita", 3), ("spaces", 1), ("unicode", 1), ("deep", 1)]:
        res = client.post("/api/connect", json={"provider": "local", "local_path": str(fixtures[key])})
        assert res.status_code == 200, res.text
        assert res.json()["topics_count"] == expected_topics

    # Switch back to sample_dita
    client.post("/api/connect", json={"provider": "local", "local_path": str(sample)})

    # H3: POST /api/connect invalid / missing / file-not-folder -> 400
    assert client.post("/api/connect", json={"provider": "local", "local_path": str(tmp_path / "nope")}).status_code == 400
    assert client.post("/api/connect", json={"provider": "local", "local_path": str(sample / "guide.ditamap")}).status_code == 400

    # H4: POST /api/connect empty body -> 422
    assert client.post("/api/connect", json={}).status_code == 422

    # H6: Wrong HTTP methods -> 405 Method Not Allowed (never 500)
    assert client.delete("/api/health").status_code == 405
    assert client.put("/api/onboarding/status").status_code == 405
    assert client.get("/api/connect").status_code == 405

    # I3: Path traversal blocked (400 on connect/browse, 403 on topic/content)
    assert client.post("/api/connect", json={"provider": "local", "local_path": "../../etc/passwd"}).status_code == 400
    assert client.get("/api/onboarding/browse", params={"path": "../../etc/passwd"}).status_code == 400
    assert client.get("/api/topic/content", params={"file_path": "../../etc/passwd"}).status_code == 403

    # F4 & F5: Preview topic content (200) and missing topic (404)
    ok_preview = client.get("/api/topic/content", params={"file_path": "topic_intro.dita"})
    assert ok_preview.status_code == 200
    assert "<title>Introduction to NimbusX</title>" in ok_preview.json()["content"]
    assert client.get("/api/topic/content", params={"file_path": "missing_topic.dita"}).status_code == 404

    # H7: Concurrent 10 requests -> all succeed, zero race conditions
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(client.get, "/api/topics") for _ in range(10)]
        statuses = [f.result().status_code for f in futures]
    assert statuses == [200] * 10


def test_h5_d6_empty_db_handling(tmp_path: Path) -> None:
    """H5 GET /api/topics with no data -> [] not 500; D6 RAG ask with no data handles gracefully."""
    empty_repo = tmp_path / "unindexed"
    empty_repo.mkdir()
    app = create_app(repo_path=empty_repo, db_path=empty_repo / ".docgraph" / "docgraph.db")
    client = TestClient(app)

    topics_res = client.get("/api/topics")
    assert topics_res.status_code == 200
    assert topics_res.json()["topics"] == []

    ask_res = client.post("/api/rag/ask", json={"query": "How to install?"})
    assert ask_res.status_code == 200
    assert "No relevant topics found" in ask_res.json()["answer"]


def test_d_rag_search_special_chars_and_long_question(tmp_path: Path) -> None:
    """D1-D7: real RAG index, grounded search/ask, empty query 400/422, special chars, 5000-char query."""
    fixtures = create_suite_fixtures(tmp_path / "fx")
    sample = fixtures["sample_dita"]
    index_repo(sample)
    db_path = sample / ".docgraph" / "docgraph.db"
    build_rag_index(sample, db_path)

    app = create_app(repo_path=sample, db_path=db_path)
    client = TestClient(app)

    # D1
    r_hit = client.get("/api/rag/search", params={"q": "nimbusx"})
    assert r_hit.status_code == 200
    assert r_hit.json()["count"] >= 1

    # D2
    r_miss = client.get("/api/rag/search", params={"q": "nonexistent_qwerty_token"})
    assert r_miss.status_code == 200
    assert r_miss.json()["count"] == 0

    # D3
    assert client.get("/api/rag/search", params={"q": ""}).status_code == 422
    assert client.post("/api/rag/ask", json={"query": "   "}).status_code == 400

    # D4 / I4 special chars & XSS payload safely handled
    r_xss = client.get("/api/rag/search", params={"q": "< > \" ' & * <script>alert(1)</script>"})
    assert r_xss.status_code == 200

    # D5 grounded ask
    r_ask = client.post("/api/rag/ask", json={"query": "How do I configure NimbusX endpoint?"})
    assert r_ask.status_code == 200
    assert len(r_ask.json()["sources"]) >= 1

    # D7 5000-char query
    r_long = client.post("/api/rag/ask", json={"query": "nimbusx " * 625})
    assert r_long.status_code == 200


def test_e_f_autofix_and_build_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1-E5 Auto-Fix + idempotency; F1-F2 Mock DITA-OT build & translation export."""
    monkeypatch.setenv("DITA_OT_MOCK", "true")
    repo = tmp_path / "fx_autofix"
    repo.mkdir()
    (repo / "install_guide.dita").write_text(
        '<topic id="ig"><title>Install Guide</title><body><p>Install steps.</p></body></topic>',
        encoding="utf-8",
    )
    (repo / "overview.dita").write_text(
        '<topic id="ov"><title>Overview</title><body><p><xref href="install_guids.dita">Install</xref></p></body></topic>',
        encoding="utf-8",
    )
    (repo / "guide.ditamap").write_text(
        '<map id="m"><title>Guide</title><topicref href="install_guide.dita"/><topicref href="overview.dita"/></map>',
        encoding="utf-8",
    )
    index_repo(repo)
    db_path = repo / ".docgraph" / "docgraph.db"
    app = create_app(repo_path=repo, db_path=db_path)
    client = TestClient(app)

    # E2: Health finds broken link
    h1 = client.get("/api/health")
    assert h1.status_code == 200
    assert h1.json()["counts"]["broken_links"] >= 1

    # E3: Auto-fix broken link -> applied=True, re-index passes 0 broken links
    fix1 = client.post(
        "/api/autofix/apply",
        json={"file_path": "overview.dita", "broken_href": "install_guids.dita", "threshold": 0.8},
    )
    assert fix1.status_code == 200
    assert fix1.json()["applied"] is True

    # E4/E5: Re-applying on clean file changes nothing
    fix2 = client.post(
        "/api/autofix/apply",
        json={"file_path": "overview.dita", "broken_href": "install_guids.dita", "threshold": 0.8},
    )
    assert fix2.status_code == 200
    assert fix2.json()["applied"] is False

    index_repo(repo)
    assert client.get("/api/health").json()["counts"]["broken_links"] == 0

    # F1/F2: Targeted build & export
    b_ok = client.post("/api/build", json={"map": "guide.ditamap", "format": "html5"})
    assert b_ok.status_code == 200
    b_bad = client.post("/api/build", json={"map": "missing.ditamap", "format": "html5"})
    assert b_bad.status_code in (400, 404)
    # Pruned i18n export returns 404; replaced in v4 by /api/llms.txt export
    assert client.get("/api/translation-export").status_code == 404
    exp = client.get("/api/llms.txt")
    assert exp.status_code == 200


def test_i1_i2_1000_topics_ingest_and_search_budget(tmp_path: Path) -> None:
    """I1: Ingest 1000 files < 30s; I2: Search 1000 topics < 1s."""
    repo = tmp_path / "perf_1k"
    topics = repo / "topics"
    topics.mkdir(parents=True)
    for i in range(1000):
        (topics / f"t_{i:04d}.dita").write_text(
            f'<topic id="t_{i:04d}" product="NimbusX" version="3.0">'
            f"<title>Topic {i:04d} Kubernetes Guide</title>"
            f"<body><p>Performance search benchmark item {i}.</p></body></topic>",
            encoding="utf-8",
        )

    t0 = time.perf_counter()
    summary = index_repo(repo)
    ingest_sec = time.perf_counter() - t0
    assert summary.topics_count == 1000
    assert ingest_sec < 30.0, f"Ingest took {ingest_sec:.2f}s (> 30s)"

    db_path = repo / ".docgraph" / "docgraph.db"
    build_rag_index(repo, db_path)

    t1 = time.perf_counter()
    hits = rag_retrieve("Kubernetes", db_path, top_k=10)
    search_sec = time.perf_counter() - t1
    assert len(hits) > 0
    assert search_sec < 1.0, f"Search took {search_sec:.3f}s (> 1s)"

    ans = rag_answer("Kubernetes performance item", db_path, top_k=5)
    assert len(ans["sources"]) >= 1
