"""Phase 2 incremental DITA indexer and CLI tests."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import sqlite3
import subprocess
from typing import Any

import pytest
from typer.testing import CliRunner

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _run_git(repo_path: Path, *args: str) -> str:
    """Run a git command inside repo_path and return stdout."""
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_path,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file's raw bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_topic(
    path: Path,
    *,
    topic_id: str,
    title: str,
    body_xml: str,
    product: str = "NimbusX",
    version: str = "3.0",
) -> None:
    """Write a minimal valid DITA topic XML file."""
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
      <othermeta name="status" content="published"/>
    </metadata>
  </prolog>
  <body>
    {body_xml}
  </body>
</topic>
""",
        encoding="utf-8",
    )


def _write_map(
    path: Path,
    *,
    map_id: str,
    title: str,
    topic_hrefs: list[str],
    product: str = "NimbusX",
    version: str = "3.0",
) -> None:
    """Write a minimal valid DITA map XML file."""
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


def _init_sample_git_repo(repo_path: Path) -> None:
    """Create a temp git repo with 5 topics (1-hop, 2-hop, disconnected) + 1 map.

    Graph topology around b.dita:
    - a.dita --(XREFS)--> b.dita      (1-hop neighbor of b.dita)
    - c.dita --(CONREFS)--> b.dita    (1-hop neighbor of b.dita)
    - guide.ditamap --(INCLUDES)--> b.dita (1-hop neighbor of b.dita)
    - d.dita --(XREFS)--> a.dita      (2-hop from b.dita)
    - e.dita                          (disconnected)
    """
    repo_path.mkdir(parents=True, exist_ok=True)
    _run_git(repo_path, "init")
    _run_git(repo_path, "config", "user.email", "docgraph-test@example.com")
    _run_git(repo_path, "config", "user.name", "DocGraph Test")

    _write_topic(
        repo_path / "a.dita",
        topic_id="topic_a",
        title="Topic A",
        body_xml='<p>See <xref href="b.dita">Topic B</xref> for details.</p>',
    )
    _write_topic(
        repo_path / "b.dita",
        topic_id="topic_b",
        title="Topic B",
        body_xml='<p id="shared_note">Shared baseline note in Topic B.</p>',
    )
    _write_topic(
        repo_path / "c.dita",
        topic_id="topic_c",
        title="Topic C",
        body_xml='<p conref="b.dita#topic_b/shared_note"/>',
    )
    _write_topic(
        repo_path / "d.dita",
        topic_id="topic_d",
        title="Topic D",
        body_xml='<p>Two hops away via <xref href="a.dita">Topic A</xref>.</p>',
    )
    _write_topic(
        repo_path / "e.dita",
        topic_id="topic_e",
        title="Topic E",
        body_xml="<p>Standalone disconnected topic.</p>",
    )
    _write_map(
        repo_path / "guide.ditamap",
        map_id="guide_map",
        title="Sample Guide",
        topic_hrefs=["b.dita"],
    )

    _run_git(repo_path, "add", ".")
    _run_git(repo_path, "commit", "-m", "Initial DITA corpus")


def _extract_error_or_skipped_paths(result: Any) -> list[str]:
    """Collect stringified file paths from IndexResult errors and skipped_files."""
    items: list[str] = []
    for attr in ("errors", "skipped_files"):
        val = getattr(result, attr, None)
        if not val:
            continue
        for entry in val:
            if isinstance(entry, str):
                items.append(entry)
            elif isinstance(entry, dict) and "file_path" in entry:
                items.append(str(entry["file_path"]))
            elif hasattr(entry, "file_path"):
                items.append(str(getattr(entry, "file_path")))
            else:
                items.append(str(entry))
    return items


# ---------------------------------------------------------------------------
# Phase 2 Indexer Tests
# ---------------------------------------------------------------------------


def test_first_run_performs_full_index_and_stores_hashes(tmp_path: Path) -> None:
    """First run on a new DB performs a full index and persists file hashes in SQLite."""
    from docgraph.indexer import IndexResult, RepoIndexer, index_repo

    repo_path = tmp_path / "repo"
    db_path = tmp_path / "docgraph.db"
    _init_sample_git_repo(repo_path)

    result = index_repo(repo_path, db_path)
    assert isinstance(result, IndexResult)
    assert result.mode == "full"

    expected_files = {"a.dita", "b.dita", "c.dita", "d.dita", "e.dita", "guide.ditamap"}
    assert set(result.files_parsed) == expected_files
    assert _extract_error_or_skipped_paths(result) == []
    assert isinstance(RepoIndexer(repo_path, db_path), RepoIndexer)

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {"topics", "maps", "indexed_files"}.issubset(tables)

        topic_hashes = dict(
            conn.execute("SELECT file_path, file_hash FROM topics").fetchall()
        )
        map_hashes = dict(
            conn.execute("SELECT file_path, file_hash FROM maps").fetchall()
        )
        indexed_hashes = dict(
            conn.execute("SELECT file_path, file_hash FROM indexed_files").fetchall()
        )

    for rel in ("a.dita", "b.dita", "c.dita", "d.dita", "e.dita"):
        expected_hash = _sha256_file(repo_path / rel)
        assert topic_hashes[rel] == expected_hash
        assert indexed_hashes[rel] == expected_hash

    map_hash = _sha256_file(repo_path / "guide.ditamap")
    assert map_hashes["guide.ditamap"] == map_hash
    assert indexed_hashes["guide.ditamap"] == map_hash


def test_incremental_index_unstaged_modification_reparses_changed_and_one_hop_only(
    tmp_path: Path,
) -> None:
    """Modifying b.dita in the working tree re-parses only b.dita and its 1-hop neighbors."""
    from docgraph.indexer import index_repo

    repo_path = tmp_path / "repo"
    db_path = tmp_path / "docgraph.db"
    _init_sample_git_repo(repo_path)

    first = index_repo(repo_path, db_path)
    assert first.mode == "full"

    old_hash = _sha256_file(repo_path / "b.dita")

    # Modify b.dita in the working tree without staging/committing
    _write_topic(
        repo_path / "b.dita",
        topic_id="topic_b",
        title="Topic B (Updated Unstaged)",
        body_xml='<p id="shared_note">Updated shared baseline note in Topic B.</p>',
    )
    new_hash = _sha256_file(repo_path / "b.dita")
    assert new_hash != old_hash

    second = index_repo(repo_path, db_path)
    assert second.mode == "incremental"

    parsed_set = set(second.files_parsed)
    assert {"b.dita", "a.dita", "c.dita", "guide.ditamap"}.issubset(parsed_set)
    assert "d.dita" not in parsed_set
    assert "e.dita" not in parsed_set

    with sqlite3.connect(db_path) as conn:
        topic_row = conn.execute(
            "SELECT file_hash FROM topics WHERE file_path = ?", ("b.dita",)
        ).fetchone()
        indexed_row = conn.execute(
            "SELECT file_hash FROM indexed_files WHERE file_path = ?", ("b.dita",)
        ).fetchone()

    assert topic_row is not None and topic_row[0] == new_hash
    assert indexed_row is not None and indexed_row[0] == new_hash


def test_incremental_index_committed_modification_reparses_changed_and_one_hop_only(
    tmp_path: Path,
) -> None:
    """Committing a change to b.dita re-parses only b.dita and its 1-hop neighbors."""
    from docgraph.indexer import index_repo

    repo_path = tmp_path / "repo"
    db_path = tmp_path / "docgraph.db"
    _init_sample_git_repo(repo_path)

    first = index_repo(repo_path, db_path)
    assert first.mode == "full"

    # Modify and commit b.dita
    _write_topic(
        repo_path / "b.dita",
        topic_id="topic_b",
        title="Topic B (Updated Committed)",
        body_xml='<p id="shared_note">Committed update in Topic B.</p>',
    )
    _run_git(repo_path, "add", "b.dita")
    _run_git(repo_path, "commit", "-m", "Update Topic B")
    new_hash = _sha256_file(repo_path / "b.dita")

    second = index_repo(repo_path, db_path)
    assert second.mode == "incremental"

    parsed_set = set(second.files_parsed)
    assert {"b.dita", "a.dita", "c.dita", "guide.ditamap"}.issubset(parsed_set)
    assert "d.dita" not in parsed_set
    assert "e.dita" not in parsed_set

    with sqlite3.connect(db_path) as conn:
        topic_row = conn.execute(
            "SELECT file_hash FROM topics WHERE file_path = ?", ("b.dita",)
        ).fetchone()
        indexed_row = conn.execute(
            "SELECT file_hash FROM indexed_files WHERE file_path = ?", ("b.dita",)
        ).fetchone()

    assert topic_row is not None and topic_row[0] == new_hash
    assert indexed_row is not None and indexed_row[0] == new_hash


def test_noop_incremental_run_reparses_zero_files(tmp_path: Path) -> None:
    """Re-running index_repo with no git changes parses 0 files."""
    from docgraph.indexer import index_repo

    repo_path = tmp_path / "repo"
    db_path = tmp_path / "docgraph.db"
    _init_sample_git_repo(repo_path)

    first = index_repo(repo_path, db_path)
    assert first.mode == "full"
    assert len(first.files_parsed) == 6

    second = index_repo(repo_path, db_path)
    assert second.mode == "incremental"
    assert second.files_parsed == []


def test_invalid_xml_is_skipped_and_valid_fixtures_are_indexed(tmp_path: Path) -> None:
    """Indexing tests/fixtures skips invalid_xml.dita without crashing and indexes valid files."""
    from docgraph.graph import GraphStore
    from docgraph.indexer import index_repo

    fixtures_copy = tmp_path / "fixtures_repo"
    shutil.copytree(FIXTURES_DIR, fixtures_copy)
    _run_git(fixtures_copy, "init")
    _run_git(fixtures_copy, "config", "user.email", "docgraph-test@example.com")
    _run_git(fixtures_copy, "config", "user.name", "DocGraph Test")
    _run_git(fixtures_copy, "add", ".")
    _run_git(fixtures_copy, "commit", "-m", "Add Phase 0 fixtures")

    db_path = tmp_path / "fixtures.db"
    result = index_repo(fixtures_copy, db_path)

    assert result.mode == "full"
    error_or_skipped = _extract_error_or_skipped_paths(result)
    assert any("invalid_xml.dita" in item for item in error_or_skipped)

    with GraphStore(db_path) as store:
        topics = store.get_topics()
        maps = store.get_maps()

    topic_paths = {t["file_path"] for t in topics}
    map_paths = {m["file_path"] for m in maps}

    expected_valid_topics = {
        "topic_install_v2.dita",
        "topic_install_v3.dita",
        "topic_quickstart.dita",
        "topic_troubleshoot.dita",
        "topic_shared.dita",
        "topic_duplicate.dita",
        "circular/circular_a.dita",
        "circular/circular_b.dita",
    }
    assert expected_valid_topics.issubset(topic_paths)
    assert "invalid_xml.dita" not in topic_paths
    assert {"map_v2.ditamap", "map_v3.ditamap"}.issubset(map_paths)


def test_cli_index_command_and_full_flag(tmp_path: Path) -> None:
    """CLI `docgraph index --repo ... --db ...` creates DB, prints summary, and supports --full."""
    from docgraph.cli.main import app

    repo_path = tmp_path / "repo"
    db_path = tmp_path / "cli_docgraph.db"
    _init_sample_git_repo(repo_path)

    runner = CliRunner()
    res_full = runner.invoke(
        app,
        ["index", "--repo", str(repo_path), "--db", str(db_path)],
    )
    assert res_full.exit_code == 0, res_full.output
    assert res_full.output.strip() != ""
    assert db_path.is_file()

    with sqlite3.connect(db_path) as conn:
        topic_count = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
        map_count = conn.execute("SELECT COUNT(*) FROM maps").fetchone()[0]
    assert topic_count == 5
    assert map_count == 1

    # Running with --full forces a full re-index even when nothing changed
    res_forced = runner.invoke(
        app,
        ["index", "--repo", str(repo_path), "--db", str(db_path), "--full"],
    )
    assert res_forced.exit_code == 0, res_forced.output
    assert "full" in res_forced.output.lower()
