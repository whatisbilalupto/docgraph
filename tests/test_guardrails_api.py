"""Backend tests for Guardrails ruleset persistence, styleguide extraction, and re-audit."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from docgraph.api import main as api_main
from docgraph.indexer import index_repo


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "docs_repo"
    repo.mkdir(parents=True)
    (repo / "install.dita").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">\n'
        '<topic id="install_cmd"><title>Install</title><body><p>Run --legacy-init now.</p></body></topic>\n',
        encoding="utf-8",
    )
    (repo / "guide.dita").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">\n'
        '<topic id="guide"><title>Guide</title><body><p>Clean topic.</p></body></topic>\n',
        encoding="utf-8",
    )
    index_repo(repo)
    return repo


def test_guardrails_save_audit_updates_pr_gate_and_activity_log(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    client = TestClient(api_main.create_app(repo_path=repo))

    initial = client.get("/api/guardrails")
    assert initial.status_code == 200
    assert len(initial.json()["rules"]) >= 1

    bad = client.post(
        "/api/guardrails/save-audit",
        json={"rules": [{"id": "r1", "category": "style", "pattern": "x", "replacement": "y", "severity": "invalid"}]},
    )
    assert bad.status_code == 400

    res = client.post(
        "/api/guardrails/save-audit",
        json={
            "actor": "alice",
            "rules": [
                {
                    "id": "block-legacy-init",
                    "category": "terminology",
                    "pattern": "--legacy-init",
                    "replacement": "--bootstrap",
                    "severity": "block",
                }
            ],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["saved"] is True
    assert body["pr_gate_status"] == "blocked"
    assert body["audit"]["topics_scanned"] == 2
    assert body["audit"]["block_count"] == 1

    act = client.get("/api/activity", params={"limit": 20}).json()
    items = act.get("activities") or act.get("items") or act.get("activity") or []
    assert any(it.get("action") == "Policy Updated" for it in items)


def test_guardrails_extract_respects_offline_provider_and_parses_md(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    client = TestClient(api_main.create_app(repo_path=repo))

    # Enable rule_based (rule-based-offline) -> extract must be blocked with 400
    orig = client.get("/api/settings/llm").json()
    try:
        r_off = client.post(
            "/api/settings/llm",
            json={"provider": "rule_based", "base_url": "", "model": "none"},
        )
        assert r_off.status_code == 200
        blocked = client.post(
            "/api/guardrails/extract",
            files={"file": ("style.md", b"Use `bootstrap` instead of `legacy-init`.", "text/markdown")},
        )
        assert blocked.status_code == 400

        # Switch to connected LLM provider -> extract returns candidate rules
        r_on = client.post(
            "/api/settings/llm",
            json={"provider": "ollama", "base_url": "http://localhost:11434/v1", "model": "llama3.1:8b"},
        )
        assert r_on.status_code == 200
        ok = client.post(
            "/api/guardrails/extract",
            files={"file": ("style.md", b"You must not use `legacy-init`. Use `bootstrap` instead of `old-cli`.", "text/markdown")},
        )
        assert ok.status_code == 200
        rules = ok.json()["rules"]
        assert len(rules) >= 1
        assert all(r["severity"] in {"block", "warn", "off"} for r in rules)
    finally:
        client.post(
            "/api/settings/llm",
            json={
                "provider": orig.get("provider", "ollama"),
                "base_url": orig.get("base_url", "http://localhost:11434/v1"),
                "model": orig.get("model", "llama3.1:8b"),
            },
        )
