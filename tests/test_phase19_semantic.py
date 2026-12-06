"""Phase 19 tests: V2.2 Semantic Embedding & Vector Similarity."""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
import shutil
import socket
import sqlite3

from fastapi.testclient import TestClient
import pytest
from typer.testing import CliRunner

from docgraph.api import create_app
from docgraph.cli.main import app as cli_app
from docgraph.graph import GraphStore
from docgraph.indexer import index_repo
from docgraph.semantic import (
    DuplicatesResult,
    EmbeddingsConfig,
    ReindexResult,
    cosine_similarity,
    embed_topic,
    find_semantic_duplicates,
    load_embeddings_config,
    reindex_embeddings,
    suggest_placement_semantic,
)
from tests.fixtures.phase19.mock_embedding_server import MockEmbeddingServer

FIXTURES_PHASE19 = Path(__file__).resolve().parent / "fixtures" / "phase19"
FIXTURE_REPO_DIR = FIXTURES_PHASE19 / "repo"
NEW_K8S_TOPIC_FIXTURE = FIXTURES_PHASE19 / "new-k8s-topic.dita"


def _copy_phase19_repo(dest: Path) -> Path:
    """Copy the Phase 19 DITA fixture repo to dest and index it."""
    shutil.copytree(FIXTURE_REPO_DIR, dest)
    index_repo(dest)
    return dest


def _get_unused_local_port() -> int:
    """Bind and close an ephemeral localhost TCP port to simulate an unreachable server."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _write_synthetic_topic(path: Path, idx: int) -> None:
    """Write a minimal valid DITA topic XML file for bulk re-indexing tests."""
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<topic id="synthetic-{idx}" product="NimbusX" status="published">
  <title>Synthetic Telemetry Module {idx}</title>
  <shortdesc>Automated verification document number {idx} for pipeline indexing.</shortdesc>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>NimbusX</prodname>
        <vrmlist><vrm version="3.0"/></vrmlist>
      </prodinfo>
      <audience type="admin"/>
    </metadata>
  </prolog>
  <body>
    <p>Operational details and configuration parameters for synthetic unit {idx}.</p>
  </body>
</topic>
""",
        encoding="utf-8",
    )


def test_cosine_similarity_exact_and_edge_cases() -> None:
    """Verify exact cosine similarity for identical, similar, orthogonal, opposite, and invalid vectors."""
    assert cosine_similarity([1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.2, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]) == pytest.approx(0.0)
    assert cosine_similarity([1.0, 0.0, 0.0, 0.0], [-1.0, 0.0, 0.0, 0.0]) == pytest.approx(-1.0)

    v_a = [1.0, 0.2, 0.0, 0.0]
    v_b = [0.95, 0.25, 0.0, 0.0]
    expected = (1.0 * 0.95 + 0.2 * 0.25) / (math.sqrt(1.04) * math.sqrt(0.965))
    sim = cosine_similarity(v_a, v_b)
    assert sim == pytest.approx(expected, rel=1e-6)
    assert sim >= 0.90

    # Edge cases: empty, zero-norm, mismatched dimensions
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([0.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]) == 0.0
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.0]) == 0.0


def test_config_loads_defaults_and_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """load_embeddings_config loads config/embeddings.yaml and honors DOCGRAPH_EMBEDDINGS_* overrides."""
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_URL", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_MODEL", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_PROVIDER", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_THRESHOLD", raising=False)

    cfg = load_embeddings_config()
    assert cfg.provider == "ollama"
    assert cfg.model == "nomic-embed-text"
    assert cfg.max_chunk_tokens == 2000
    assert cfg.threshold == pytest.approx(0.85)

    monkeypatch.setenv("DOCGRAPH_EMBEDDINGS_URL", "http://127.0.0.1:45678")
    monkeypatch.setenv("DOCGRAPH_EMBEDDINGS_THRESHOLD", "0.91")
    overridden = load_embeddings_config()
    assert overridden.base_url == "http://127.0.0.1:45678"
    assert overridden.threshold == pytest.approx(0.91)


def test_find_semantic_duplicates_detects_low_lexical_pair_and_rejects_orthogonal(
    tmp_path: Path,
) -> None:
    """Semantic duplicate detection catches K8s/Kubernetes synonym pair while rejecting billing/telemetry."""
    repo = _copy_phase19_repo(tmp_path / "repo")
    db_path = repo / ".docgraph" / "docgraph.db"

    with MockEmbeddingServer() as server:
        # Lexical mode misses the low-overlap semantic duplicate pair
        lexical_res = find_semantic_duplicates(
            db_path,
            threshold=0.85,
            repo_path=repo,
            mode="lexical",
        )
        assert lexical_res.mode == "lexical"
        assert lexical_res.count == 0
        assert lexical_res.duplicates == []

        # Semantic mode finds the pair with >= 0.90 similarity and rejects orthogonal topics
        sem_res = find_semantic_duplicates(
            db_path,
            threshold=0.85,
            repo_path=repo,
            base_url=server.base_url,
            mode="semantic",
        )

    assert isinstance(sem_res, DuplicatesResult)
    assert sem_res.mode == "semantic"
    assert sem_res.fallback_used is False
    assert sem_res.count == 1
    assert len(sem_res.duplicates) == 1

    pair = sem_res.duplicates[0]
    pair_files = {pair.file_path_a, pair.file_path_b}
    assert pair_files == {"install-k8s.dita", "deploy-kubernetes.dita"}
    assert "billing-invoices.dita" not in pair_files
    assert "large-reference.dita" not in pair_files

    assert pair.semantic_score is not None
    assert pair.semantic_score >= 0.90
    assert pair.lexical_score < 0.50
    assert pair.similarity == pytest.approx(pair.semantic_score)


def test_chunking_large_topic_over_2000_tokens_sends_multiple_requests_and_averages(
    tmp_path: Path,
) -> None:
    """Topics exceeding 2000 tokens split by <section> elements and average chunk vectors."""
    large_path = FIXTURE_REPO_DIR / "large-reference.dita"
    raw_word_count = len(large_path.read_text(encoding="utf-8").split())
    assert raw_word_count > 2200

    with MockEmbeddingServer() as server:
        vec = embed_topic(large_path, base_url=server.base_url)
        first_call_count = server.call_count
        prompts = [c["prompt"] for c in server.calls]

        assert vec is not None
        assert len(vec) == 4
        assert first_call_count >= 2
        assert all(len(p.split()) <= 2000 for p in prompts)
        # All telemetry sections map to [0, 0, 0, 1], so averaged vector equals [0, 0, 0, 1]
        assert vec == pytest.approx([0.0, 0.0, 0.0, 1.0], abs=1e-6)

        # Verify true element-wise averaging across distinct chunk vectors
        server.reset()
        sec_k8s = " ".join(["kubernetes"] * 1200)
        sec_bill = " ".join(["billing"] * 1200)
        mixed_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<topic id="mixed-large">\n'
            "  <title>Mixed Architecture</title>\n"
            "  <body>\n"
            f'    <section id="s1"><title>K8s</title><p>{sec_k8s}</p></section>\n'
            f'    <section id="s2"><title>Billing</title><p>{sec_bill}</p></section>\n'
            "  </body>\n"
            "</topic>\n"
        )
        mixed_path = tmp_path / "mixed-large.dita"
        mixed_path.write_text(mixed_xml, encoding="utf-8")

        mixed_vec = embed_topic(mixed_path, base_url=server.base_url)
        assert server.call_count >= 2
        assert mixed_vec is not None
        # Average of [0.95, 0.25, 0.0, 0.0] and [0.0, 0.0, 1.0, 0.0]
        assert mixed_vec == pytest.approx([0.475, 0.125, 0.5, 0.0], abs=1e-6)


def test_ollama_down_graceful_lexical_fallback_logs_warning_and_no_crash(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When Ollama is unreachable, fallback logs warning, avoids crashing, and returns lexical results."""
    repo = _copy_phase19_repo(tmp_path / "repo")
    # Add an explicit lexical duplicate pair so fallback produces a verifiable lexical match
    lex_dup = repo / "install-k8s-copy.dita"
    shutil.copyfile(repo / "install-k8s.dita", lex_dup)
    index_repo(repo)
    db_path = repo / ".docgraph" / "docgraph.db"

    closed_port = _get_unused_local_port()
    dead_cfg = EmbeddingsConfig(
        provider="ollama",
        model="nomic-embed-text",
        base_url=f"http://127.0.0.1:{closed_port}",
        timeout=1.0,
        threshold=0.85,
    )

    with caplog.at_level(logging.WARNING, logger="docgraph.semantic.embeddings"):
        dup_res = find_semantic_duplicates(
            db_path,
            threshold=0.85,
            repo_path=repo,
            config=dead_cfg,
            mode="semantic",
        )
        reindex_res = reindex_embeddings(db_path, repo_path=repo, config=dead_cfg)

        new_topic = repo / "new-k8s-topic.dita"
        shutil.copyfile(NEW_K8S_TOPIC_FIXTURE, new_topic)
        placement_res = suggest_placement_semantic(
            db_path,
            new_topic,
            repo_path=repo,
            config=dead_cfg,
        )

    assert "Embeddings unavailable, falling back to lexical" in caplog.text

    assert dup_res.fallback_used is True
    assert dup_res.mode == "lexical"
    assert dup_res.count >= 1
    assert any(
        {p.file_path_a, p.file_path_b} == {"install-k8s.dita", "install-k8s-copy.dita"}
        for p in dup_res.duplicates
    )

    assert reindex_res.fallback_used is True
    assert reindex_res.indexed == 0
    assert reindex_res.skipped == reindex_res.total

    assert placement_res["fallback_used"] is True
    assert placement_res["mode"] == "lexical"
    assert placement_res["status"] == "proposed"
    assert len(placement_res["suggestions"]) >= 1


def test_reindex_500_topics_populates_topic_embeddings_table(tmp_path: Path) -> None:
    """Re-indexing 500 synthetic topics completes cleanly and stores all 500 rows in SQLite."""
    repo = tmp_path / "bulk-repo"
    topics_dir = repo / "topics"
    topics_dir.mkdir(parents=True)

    for idx in range(500):
        _write_synthetic_topic(topics_dir / f"topic-{idx:03d}.dita", idx)

    index_repo(repo)
    db_path = repo / ".docgraph" / "docgraph.db"

    with MockEmbeddingServer() as server:
        res = reindex_embeddings(db_path, repo_path=repo, base_url=server.base_url)

    assert isinstance(res, ReindexResult)
    assert res.total == 500
    assert res.indexed == 500
    assert res.skipped == 0
    assert res.fallback_used is False
    assert server.call_count == 500

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("SELECT COUNT(*) FROM topic_embeddings").fetchone()
        assert row is not None
        assert int(row[0]) == 500
    finally:
        conn.close()


def test_semantic_placement_ranks_install_k8s_map_with_blended_scores(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """suggest_placement_semantic & GET /api/placement?mode=semantic rank install-k8s.ditamap top."""
    repo = _copy_phase19_repo(tmp_path / "repo")
    db_path = repo / ".docgraph" / "docgraph.db"
    new_topic = repo / "new-k8s-topic.dita"
    shutil.copyfile(NEW_K8S_TOPIC_FIXTURE, new_topic)

    with MockEmbeddingServer() as server:
        reindex_embeddings(db_path, repo_path=repo, base_url=server.base_url)

        proposal = suggest_placement_semantic(
            db_path,
            new_topic,
            repo_path=repo,
            base_url=server.base_url,
        )

        assert proposal["status"] == "proposed"
        assert proposal["blocked"] is False
        assert proposal["mode"] == "semantic"
        assert proposal["fallback_used"] is False
        assert len(proposal["suggestions"]) >= 1

        top = proposal["suggestions"][0]
        assert top["map_file_path"] == "install-k8s.ditamap"
        assert "lexical_score" in top
        assert "semantic_score" in top
        assert "combined_score" in top
        assert top["semantic_score"] >= 0.70
        assert top["lexical_score"] < 0.50
        assert top["combined_score"] == pytest.approx(
            round(0.5 * top["lexical_score"] + 0.5 * top["semantic_score"], 4),
            abs=1e-4,
        )

        # Verify operations.ditamap (billing) has ~0.0 semantic score if returned
        for sugg in proposal["suggestions"]:
            if sugg["map_file_path"] == "operations.ditamap":
                assert sugg["semantic_score"] == pytest.approx(0.0, abs=1e-4)

        # Verify FastAPI GET /api/placement?new_topic=...&mode=semantic
        monkeypatch.setenv("DOCGRAPH_EMBEDDINGS_URL", server.base_url)
        client = TestClient(create_app(repo, db_path))
        resp = client.get(
            "/api/placement",
            params={"new_topic": "new-k8s-topic.dita", "mode": "semantic"},
        )
        assert resp.status_code == 200
        api_data = resp.json()
        assert api_data["mode"] == "semantic"
        assert api_data["fallback_used"] is False
        assert api_data["suggestions"][0]["map_file_path"] == "install-k8s.ditamap"
        assert api_data["suggestions"][0]["semantic_score"] >= 0.70
        assert "lexical_score" in api_data["suggestions"][0]


def test_api_duplicates_semantic_and_lexical_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/duplicates?mode=semantic returns semantic_score and lexical_score pairs."""
    repo = _copy_phase19_repo(tmp_path / "repo")
    db_path = repo / ".docgraph" / "docgraph.db"

    with MockEmbeddingServer() as server:
        monkeypatch.setenv("DOCGRAPH_EMBEDDINGS_URL", server.base_url)
        client = TestClient(create_app(repo, db_path))

        reindex_resp = client.post("/api/embed/reindex")
        assert reindex_resp.status_code == 200
        assert reindex_resp.json()["indexed"] == 4

        sem_resp = client.get("/api/duplicates", params={"mode": "semantic", "threshold": 0.85})
        assert sem_resp.status_code == 200
        sem_data = sem_resp.json()
        assert sem_data["mode"] == "semantic"
        assert sem_data["fallback_used"] is False
        assert sem_data["count"] == 1
        pair = sem_data["duplicates"][0]
        assert {pair["file_path_a"], pair["file_path_b"]} == {
            "install-k8s.dita",
            "deploy-kubernetes.dita",
        }
        assert pair["semantic_score"] >= 0.90
        assert pair["lexical_score"] < 0.50

        lex_resp = client.get("/api/duplicates", params={"mode": "lexical", "threshold": 0.85})
        assert lex_resp.status_code == 200
        lex_data = lex_resp.json()
        assert lex_data["mode"] == "lexical"
        assert lex_data["count"] == 0


def test_cli_embed_reindex_and_duplicates_semantic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI commands 'docgraph embed --reindex' and 'docgraph duplicates --semantic' exit 0 cleanly."""
    repo = _copy_phase19_repo(tmp_path / "repo")
    db_path = repo / ".docgraph" / "docgraph.db"
    runner = CliRunner()

    with MockEmbeddingServer() as server:
        monkeypatch.setenv("DOCGRAPH_EMBEDDINGS_URL", server.base_url)

        res_embed = runner.invoke(
            cli_app,
            ["embed", "--reindex", "--repo", str(repo), "--db", str(db_path), "--json"],
        )
        assert res_embed.exit_code == 0, res_embed.output
        embed_payload = json.loads(res_embed.stdout)
        assert embed_payload["indexed"] == 4
        assert embed_payload["total"] == 4
        assert embed_payload["fallback_used"] is False

        res_status = runner.invoke(
            cli_app,
            ["embed", "--repo", str(repo), "--db", str(db_path), "--json"],
        )
        assert res_status.exit_code == 0, res_status.output
        status_payload = json.loads(res_status.stdout)
        assert status_payload["indexed"] == 4

        res_dups = runner.invoke(
            cli_app,
            ["duplicates", "--semantic", "--repo", str(repo), "--db", str(db_path), "--json"],
        )
        assert res_dups.exit_code == 0, res_dups.output
        dups_payload = json.loads(res_dups.stdout)
        assert dups_payload["mode"] == "semantic"
        assert dups_payload["count"] == 1
        assert dups_payload["duplicates"][0]["semantic_score"] >= 0.90
        assert dups_payload["duplicates"][0]["lexical_score"] < 0.50

        # Non-JSON human-readable output also exits 0 cleanly
        res_dups_text = runner.invoke(
            cli_app,
            ["duplicates", "--semantic", "--repo", str(repo), "--db", str(db_path)],
        )
        assert res_dups_text.exit_code == 0, res_dups_text.output
        assert "Installing NimbusX on K8s" in res_dups_text.output
