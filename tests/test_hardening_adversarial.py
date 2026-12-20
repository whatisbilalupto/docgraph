"""Hardened positive, negative, and adversarial backend tests for DocGraph."""

from __future__ import annotations

import concurrent.futures
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest
from typer.testing import CliRunner

from docgraph.api.main import app
from docgraph.cli.main import app as cli_app
from docgraph.graph import GraphStore
from docgraph.indexer import index_repo
from docgraph.parser import ParsedMap, ParsedTopic, safe_parse_dita_file
from docgraph.rag.index import build_index
from docgraph.rag.retriever import retrieve
from docgraph.review.duplicates import find_review_duplicates

runner = CliRunner()


def _write_topic(
    path: Path,
    root_tag: str = "topic",
    topic_id: str = "t1",
    title: str = "Sample Topic",
    body: str = "Hello NimbusX documentation.",
    extra_xml: str = "",
) -> Path:
    body_tag = {
        "topic": "body",
        "concept": "conbody",
        "task": "taskbody",
        "reference": "refbody",
    }.get(root_tag, "body")
    id_attr = f' id="{topic_id}"' if topic_id is not None else ""
    if root_tag == "task":
        content = f"<context><p>{body}</p></context>{extra_xml}"
    else:
        content = f"<p>{body}</p>{extra_xml}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<{root_tag}{id_attr}><title>{title}</title><{body_tag}>{content}</{body_tag}></{root_tag}>\n",
        encoding="utf-8",
    )
    return path


def _write_map(path: Path, map_tag: str = "map", map_id: str = "m1", hrefs: list[str] | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    refs = "".join(f'<topicref href="{h}"/>' for h in (hrefs or []))
    path.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<{map_tag} id="{map_id}"><title>Guide Map</title>{refs}</{map_tag}>\n',
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("root_tag", ["topic", "concept", "task", "reference"])
def test_parse_valid_dita_topic_types(tmp_path: Path, root_tag: str) -> None:
    dita_file = _write_topic(tmp_path / f"{root_tag}.dita", root_tag=root_tag, topic_id=f"id_{root_tag}", title=f"Title {root_tag}")
    parsed, err = safe_parse_dita_file(dita_file, root_dir=tmp_path)
    assert err is None
    assert isinstance(parsed, ParsedTopic)
    assert parsed.topic_type == root_tag
    assert parsed.id == f"id_{root_tag}"


@pytest.mark.parametrize("map_tag", ["map", "bookmap"])
def test_parse_valid_dita_map_types(tmp_path: Path, map_tag: str) -> None:
    _write_topic(tmp_path / "intro.dita", topic_id="intro")
    map_file = _write_map(tmp_path / f"guide.{'ditamap' if map_tag == 'map' else 'ditamap'}", map_tag=map_tag, hrefs=["intro.dita"])
    parsed, err = safe_parse_dita_file(map_file, root_dir=tmp_path)
    assert err is None
    assert isinstance(parsed, ParsedMap)
    assert parsed.map_type == map_tag
    assert len(parsed.topicrefs) == 1


def test_xml_security_xxe_blocked(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET_VALUE", encoding="utf-8")
    xxe_file = tmp_path / "xxe.dita"
    xxe_file.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<!DOCTYPE topic [<!ENTITY xxe SYSTEM "{secret.as_uri()}">]>\n'
        f'<topic id="xxe"><title>&xxe;</title><body><p>&xxe;</p></body></topic>\n',
        encoding="utf-8",
    )
    parsed, err = safe_parse_dita_file(xxe_file, root_dir=tmp_path)
    if err is None and isinstance(parsed, ParsedTopic):
        assert "TOP_SECRET_VALUE" not in parsed.title


def test_xml_security_billion_laughs_blocked(tmp_path: Path) -> None:
    bomb_file = tmp_path / "bomb.dita"
    bomb_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<!DOCTYPE lolz [\n"
        '  <!ENTITY lol "lol">\n'
        '  <!ENTITY lol1 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">\n'
        '  <!ENTITY lol2 "&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;">\n'
        '  <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">\n'
        "]>\n"
        '<topic id="bomb"><title>&lol3;</title><body><p>&lol3;</p></body></topic>\n',
        encoding="utf-8",
    )
    parsed, err = safe_parse_dita_file(bomb_file, root_dir=tmp_path)
    if err is None and isinstance(parsed, ParsedTopic):
        assert len(parsed.title) < 1000


@pytest.mark.parametrize(
    "name,raw_bytes",
    [
        ("malformed.dita", b'<topic id="m"><title>Unclosed<body></topic>'),
        ("non_utf8.dita", b"\xff\xfe\x00\x00invalid-bytes"),
        ("null_bytes.dita", b'<topic id="n">\x00<title>Null</title></topic>'),
        ("empty.dita", b"   \n\t  "),
    ],
)
def test_adversarial_xml_inputs_never_crash(tmp_path: Path, name: str, raw_bytes: bytes) -> None:
    bad_file = tmp_path / name
    bad_file.write_bytes(raw_bytes)
    parsed, err = safe_parse_dita_file(bad_file, root_dir=tmp_path)
    assert err is not None or parsed is None


def test_missing_id_and_broken_conref_parsed_safely(tmp_path: Path) -> None:
    t = _write_topic(
        tmp_path / "broken_refs.dita",
        topic_id=None,
        extra_xml='<p conref="does_not_exist.dita#missing/el"/><xref href="missing.dita"/>',
    )
    parsed, err = safe_parse_dita_file(t, root_dir=tmp_path)
    assert err is None
    assert isinstance(parsed, ParsedTopic)
    assert not parsed.id
    assert len(parsed.conrefs) == 1
    assert len(parsed.xrefs) == 1


def test_sqlite_wal_concurrent_writes_succeed(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent.db"
    # Pre-initialize schema once.
    with GraphStore(db_path) as init_store:
        assert init_store.db_path == str(db_path)

    def write_worker(idx: int) -> int:
        with GraphStore(db_path) as store:
            store.upsert_topic(
                id=f"worker_{idx}",
                title=f"Worker Topic {idx}",
                file_path=f"topics/worker_{idx}.dita",
                product="NimbusX",
                version="v3.0",
                topic_type="concept",
            )
            return idx

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(write_worker, range(18)))

    assert sorted(results) == list(range(18))
    with GraphStore(db_path) as check_store:
        assert len(check_store.get_topics()) == 18


@pytest.mark.parametrize(
    "weird_query",
    [
        '"unterminated quote',
        "NEAR/AND/*",
        "install OR (cluster AND",
        "*** ??? !!!",
        "NimbusX",
    ],
)
def test_fts5_search_and_like_fallback_resilience(tmp_path: Path, weird_query: str) -> None:
    repo = tmp_path / "repo"
    db = tmp_path / "graph.db"
    _write_topic(repo / "install.dita", topic_id="install", title="Install NimbusX", body="Cluster bootstrap steps for NimbusX.")
    _write_map(repo / "guide.ditamap", hrefs=["install.dita"])
    index_repo(repo, db_path=db)
    build_index(repo, db)

    # Normal FTS5 query must never raise OperationalError even with malformed FTS syntax.
    hits = retrieve(weird_query, db, top_k=5)
    assert isinstance(hits, list)

    # Explicit LIKE fallback must also succeed cleanly.
    like_hits = retrieve(weird_query, db, top_k=5, force_like=True)
    assert isinstance(like_hits, list)
    if weird_query == "NimbusX":
        assert len(hits) >= 1
        assert len(like_hits) >= 1


def test_duplicate_detection_threshold(tmp_path: Path) -> None:
    repo = tmp_path / "dup_repo"
    db = tmp_path / "dup.db"
    shared_body = "Configure TLS certificates for the NimbusX API gateway before enabling production traffic."
    _write_topic(repo / "a.dita", topic_id="a", title="TLS Setup A", body=shared_body)
    _write_topic(repo / "b.dita", topic_id="b", title="TLS Setup B", body=shared_body)
    _write_topic(repo / "c.dita", topic_id="c", title="Unrelated Topic", body="How to archive old audit logs weekly.")
    _write_map(repo / "m.ditamap", hrefs=["a.dita", "b.dita", "c.dita"])
    index_repo(repo, db_path=db)

    dups = find_review_duplicates(repo, threshold=0.80)
    assert isinstance(dups, list)
    assert len(dups) >= 1


def test_cli_version_parse_and_index(tmp_path: Path) -> None:
    v_res = runner.invoke(cli_app, ["version"])
    assert v_res.exit_code == 0
    assert "docgraph" in v_res.output.lower()

    repo = tmp_path / "cli_repo"
    db = tmp_path / "cli.db"
    t = _write_topic(repo / "sample.dita", topic_id="cli_t", title="CLI Topic")
    _write_map(repo / "cli.ditamap", hrefs=["sample.dita"])

    p_res = runner.invoke(cli_app, ["parse", str(t), "--summary"])
    assert p_res.exit_code == 0
    assert "cli_t" in p_res.output

    i_res = runner.invoke(cli_app, ["index", "--repo", str(repo), "--db", str(db), "--json"])
    assert i_res.exit_code == 0
    payload = json.loads(i_res.output)
    assert payload["topics_count"] == 1


def test_api_multipart_upload_and_mock_dita_ot_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "api_repo"
    db = tmp_path / "api.db"
    _write_topic(repo / "intro.dita", topic_id="intro", title="Intro")
    _write_map(repo / "main.ditamap", hrefs=["intro.dita"])
    index_repo(repo, db_path=db)

    monkeypatch.setenv("DOCGRAPH_REPO", str(repo))
    monkeypatch.setenv("DOCGRAPH_DB", str(db))
    monkeypatch.setenv("DITA_OT_MOCK", "true")

    client = TestClient(app)

    # Multipart upload via stdlib email.parser.BytesParser (no python-multipart)
    xml_bytes = b'<?xml version="1.0"?><concept id="up1"><title>Uploaded Topic</title><conbody><p>Uploaded body</p></conbody></concept>'
    up_resp = client.post(
        "/api/placement/upload",
        files={"file": ("uploaded.dita", xml_bytes, "application/xml")},
    )
    assert up_resp.status_code in (200, 201)

    # Mock DITA-OT build
    build_resp = client.post("/api/build", json={"rebuild_impacted": True, "format": "html5"})
    assert build_resp.status_code == 200
    assert build_resp.json().get("status") in {"ok", "success", "completed", "passed", "mocked"}


@pytest.mark.parametrize(
    "side_effect",
    [
        httpx.ConnectError("Connection refused"),
        httpx.HTTPStatusError("500 error", request=httpx.Request("GET", "http://127.0.0.1:1/v1/models"), response=httpx.Response(500)),
        httpx.HTTPStatusError("429 rate limit", request=httpx.Request("GET", "http://127.0.0.1:1/v1/models"), response=httpx.Response(429)),
        ValueError("Malformed JSON"),
    ],
)
def test_llm_provider_test_handles_failures_gracefully(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, side_effect: Exception) -> None:
    monkeypatch.setenv("DOCGRAPH_REPO", str(tmp_path))
    monkeypatch.setenv("DOCGRAPH_DB", str(tmp_path / "llm.db"))
    client = TestClient(app)

    mock_client = MagicMock()
    mock_client.__enter__.return_value.get.side_effect = side_effect
    mock_client.__enter__.return_value.post.side_effect = side_effect
    with patch("httpx.Client", return_value=mock_client):
        resp = client.post(
            "/api/settings/llm/test",
            json={
                "provider": "ollama",
                "base_url": "http://127.0.0.1:1/v1",
                "model": "llama3.1:8b",
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is False
    assert data.get("message")
