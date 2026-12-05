"""Phase 13 tests: Local Hosted LLM Agent, Config, Guardrails, and Rule-Based Fallback."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import threading
from typing import Any

import pytest
import yaml

from docgraph.agent import (
    DocGraphAgent,
    LLMConfig,
    load_llm_config,
)
from docgraph.indexer import index_repo
from docgraph.intent import parse_change_dict


def _snapshot_tree_hashes(repo_path: Path) -> dict[str, str]:
    """Capture SHA-256 hex digests for all non-git/non-db files in repo_path."""
    snapshot: dict[str, str] = {}
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path).as_posix()
        if rel.startswith(".git/") or rel.startswith(".docgraph/"):
            continue
        snapshot[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def _get_closed_localhost_port() -> int:
    """Bind an ephemeral port on 127.0.0.1 and close it immediately."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class MockOpenAIServer:
    """Deterministic offline HTTP server implementing OpenAI /v1/chat/completions."""

    def __init__(self, responder: Callable[[dict[str, Any]], str | dict[str, Any]]) -> None:
        self._responder = responder
        self.requests: list[dict[str, Any]] = []
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
                    self.send_response(404)
                    self.end_headers()
                    return

                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length).decode("utf-8")
                payload = json.loads(raw_body) if raw_body else {}
                parent.requests.append(payload)

                reply = parent._responder(payload)
                content = reply if isinstance(reply, str) else json.dumps(reply)
                body = json.dumps(
                    {
                        "id": "chatcmpl-mock-001",
                        "object": "chat.completion",
                        "created": 1700000000,
                        "model": payload.get("model", "mock-model"),
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": content},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                ).encode("utf-8")

                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> MockOpenAIServer:
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


def _write_topic(
    path: Path,
    *,
    topic_id: str,
    title: str,
    body_xml: str,
    product: str = "NimbusX",
    version: str = "2.0",
    topic_type: str = "concept",
) -> None:
    """Write a valid DITA topic file with prolog metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<!DOCTYPE {topic_type} PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">\n'
        f'<{topic_type} id="{topic_id}">\n'
        f"  <title>{title}</title>\n"
        "  <prolog>\n"
        "    <metadata>\n"
        f'      <prodinfo><prodname>{product}</prodname><vrmlist><vrm version="{version}"/></vrmlist></prodinfo>\n'
        "    </metadata>\n"
        "  </prolog>\n"
        f"  <body>{body_xml}</body>\n"
        f"</{topic_type}>\n"
    )
    path.write_text(xml, encoding="utf-8")


def _build_sample_repo(tmp_path: Path, *, extra_v2_topics: int = 0) -> Path:
    """Create and index a deterministic DITA repository for agent tests."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)

    _write_topic(
        repo / "topics" / "install_v2.dita",
        topic_id="install_v2",
        title="Install NimbusX 2.0",
        body_xml="<p>Install NimbusX 2.0 using nimbusxctl init.</p>",
        version="2.0",
    )
    _write_topic(
        repo / "topics" / "install_v3.dita",
        topic_id="install_v3",
        title="Install NimbusX 3.0",
        body_xml="<p>Install NimbusX 3.0 using nimbusx init.</p>",
        version="3.0",
    )
    _write_topic(
        repo / "topics" / "guide_v2.dita",
        topic_id="guide_v2",
        title="NimbusX 2.0 Guide",
        body_xml='<p>See <xref href="install_v2.dita">Install v2</xref> for NimbusX 2.0 setup.</p>',
        version="2.0",
    )
    _write_topic(
        repo / "topics" / "shared.dita",
        topic_id="shared",
        title="Shared Fragments",
        body_xml='<p><ph id="prod_name">NimbusX</ph></p>',
        version="3.0",
    )
    _write_topic(
        repo / "topics" / "conref_consumer.dita",
        topic_id="conref_consumer",
        title="Conref Consumer",
        body_xml='<p>Using <ph conref="shared.dita#shared/prod_name"/> in NimbusX 2.0.</p>',
        version="2.0",
    )

    for idx in range(extra_v2_topics):
        _write_topic(
            repo / "topics" / f"extra_v2_{idx:03d}.dita",
            topic_id=f"extra_v2_{idx:03d}",
            title=f"NimbusX 2.0 Topic {idx}",
            body_xml=f'<p>NimbusX 2.0 reference {idx} <xref href="install_v2.dita"/>.</p>',
            version="2.0",
        )

    ditamap = repo / "nimbusx.ditamap"
    topicrefs = "\n".join(
        f'  <topicref href="topics/{p.name}"/>'
        for p in sorted((repo / "topics").glob("*.dita"))
    )
    ditamap.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">\n'
        "<map>\n"
        "  <title>NimbusX Docs</title>\n"
        f"{topicrefs}\n"
        "</map>\n",
        encoding="utf-8",
    )

    index_repo(repo)
    return repo


# ---------------------------------------------------------------------------
# 1. LLM Config parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "base_url", "model", "api_key_env"),
    [
        ("ollama", "http://localhost:11434/v1", "llama3.1", None),
        ("lm-studio", "http://localhost:1234/v1", "qwen2.5-7b-instruct", None),
        ("vllm", "http://localhost:8000/v1", "meta-llama/Llama-3.1-8B-Instruct", None),
        ("openai", "https://api.openai.com/v1", "gpt-4o-mini", "OPENAI_API_KEY"),
        ("anthropic", "https://api.anthropic.com/v1", "claude-3-5-sonnet-latest", "ANTHROPIC_API_KEY"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.0-flash", "GEMINI_API_KEY"),
        ("rule-based", "", "rule-based", None),
    ],
)
def test_llm_config_parsing_all_providers(
    provider: str,
    base_url: str,
    model: str,
    api_key_env: str | None,
) -> None:
    """All 7 supported provider configs parse cleanly with no hardcoded API keys."""
    raw: dict[str, Any] = {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "temperature": 0.1,
    }
    if api_key_env:
        raw["api_key"] = f"${{{api_key_env}}}"

    cfg = LLMConfig.from_dict(raw)
    assert cfg.provider == provider
    assert cfg.model == model
    assert cfg.temperature == pytest.approx(0.1)
    assert not (cfg.api_key or "").startswith(("sk-", "AIza", "sk-ant-"))


def test_llm_yaml_example_parses_without_hardcoded_keys() -> None:
    """config/llm.yaml.example exists, parses cleanly, and contains no hardcoded secrets."""
    example_path = Path(__file__).resolve().parents[1] / "config" / "llm.yaml.example"
    assert example_path.exists(), f"Missing {example_path}"

    raw_text = example_path.read_text(encoding="utf-8")
    for secret_prefix in ("sk-proj-", "sk-ant-", "AIzaSy"):
        assert secret_prefix not in raw_text

    parsed_yaml = yaml.safe_load(raw_text)
    assert isinstance(parsed_yaml, dict)

    cfg = load_llm_config(example_path)
    assert isinstance(cfg, LLMConfig)
    assert cfg.provider in {
        "ollama",
        "lm-studio",
        "vllm",
        "openai",
        "anthropic",
        "gemini",
        "rule-based",
    }
    assert cfg.model


# ---------------------------------------------------------------------------
# 2. Vague prompt -> asks clarifying questions, does NOT edit
# ---------------------------------------------------------------------------


def test_vague_prompt_asks_clarifying_questions_without_edits(tmp_path: Path) -> None:
    """Vague prompt returns needs_clarification with questions and leaves repo untouched."""
    repo = _build_sample_repo(tmp_path)
    before = _snapshot_tree_hashes(repo)

    def _responder(_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "needs_clarification",
            "questions": [
                "Which product and version are affected?",
                "What change type should be applied (deprecate, command_change, terminology_change)?",
            ],
            "confidence": 0.25,
        }

    with MockOpenAIServer(_responder) as server:
        cfg = LLMConfig(provider="ollama", base_url=server.base_url, model="llama3.1")
        agent = DocGraphAgent(repo_path=repo, config=cfg)
        result = agent.propose_change("update docs")

    assert result.status == "needs_clarification"
    assert len(result.questions) >= 1
    assert _snapshot_tree_hashes(repo) == before


# ---------------------------------------------------------------------------
# 3. Valid prompt -> creates change.yaml draft + MCP impact preview, zero edits
# ---------------------------------------------------------------------------


def test_valid_prompt_creates_draft_and_impact_preview_without_edits(tmp_path: Path) -> None:
    """Valid prompt creates change.yaml draft and impact preview with zero disk edits."""
    repo = _build_sample_repo(tmp_path)
    before = _snapshot_tree_hashes(repo)

    def _responder(_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "proposed",
            "confidence": 0.94,
            "change": {
                "change_id": "CHG-2026-001",
                "type": "deprecate",
                "product": "NimbusX",
                "version": "2.0",
                "replacement_version": "3.0",
                "replacement_topic": "topics/install_v3.dita",
                "eol_date": "2026-12-31",
                "action_mode": "mode_b",
                "description": "Deprecate NimbusX v2, move to v3, EOL 2026-12-31",
            },
        }

    with MockOpenAIServer(_responder) as server:
        cfg = LLMConfig(provider="ollama", base_url=server.base_url, model="llama3.1")
        agent = DocGraphAgent(repo_path=repo, config=cfg)
        result = agent.propose_change("Deprecate NimbusX v2, move to v3, EOL 2026-12-31")

    assert result.status == "proposed"
    assert result.blocked is False
    assert result.change_yaml_draft is not None
    draft_dict = (
        yaml.safe_load(result.change_yaml_draft)
        if isinstance(result.change_yaml_draft, str)
        else result.change_yaml_draft
    )
    intent = parse_change_dict(draft_dict)
    assert intent.product == "NimbusX"
    assert intent.version == "2.0"
    assert intent.replacement_version == "3.0"
    assert intent.eol_date == "2026-12-31"

    assert result.impact_preview is not None
    assert "impacted" in result.impact_preview or "summary" in result.impact_preview
    assert _snapshot_tree_hashes(repo) == before


# ---------------------------------------------------------------------------
# 4. Hallucinated replacement topic -> BLOCKED
# ---------------------------------------------------------------------------


def test_hallucinated_replacement_topic_is_blocked(tmp_path: Path) -> None:
    """Proposing a replacement_topic missing from GraphStore is blocked."""
    repo = _build_sample_repo(tmp_path)
    before = _snapshot_tree_hashes(repo)

    def _responder(_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "proposed",
            "confidence": 0.91,
            "change": {
                "change_id": "CHG-2026-002",
                "type": "deprecate",
                "product": "NimbusX",
                "version": "2.0",
                "replacement_version": "99.0",
                "replacement_topic": "nonexistent/hallucinated-v99.dita",
                "eol_date": "2026-12-31",
                "action_mode": "mode_b",
            },
        }

    with MockOpenAIServer(_responder) as server:
        cfg = LLMConfig(provider="ollama", base_url=server.base_url, model="llama3.1")
        agent = DocGraphAgent(repo_path=repo, config=cfg)
        result = agent.propose_change("Deprecate NimbusX v2, move to v99")

    assert result.status == "blocked_hallucination"
    assert result.blocked is True
    assert result.error
    assert "nonexistent/hallucinated-v99.dita" in result.error
    assert _snapshot_tree_hashes(repo) == before


# ---------------------------------------------------------------------------
# 5. Guardrails: confidence < 0.7 -> needs-review; > 50 files -> requires_pr_split
# ---------------------------------------------------------------------------


def test_low_confidence_marks_needs_review_and_large_blast_requires_pr_split(tmp_path: Path) -> None:
    """Confidence < 0.7 marks needs-review and > 50 impacted files sets requires_pr_split=True."""
    repo = _build_sample_repo(tmp_path, extra_v2_topics=55)
    before = _snapshot_tree_hashes(repo)

    def _responder(_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "proposed",
            "confidence": 0.55,
            "change": {
                "change_id": "CHG-2026-003",
                "type": "deprecate",
                "product": "NimbusX",
                "version": "2.0",
                "replacement_version": "3.0",
                "replacement_topic": "topics/install_v3.dita",
                "eol_date": "2026-12-31",
                "action_mode": "mode_b",
            },
        }

    with MockOpenAIServer(_responder) as server:
        cfg = LLMConfig(provider="ollama", base_url=server.base_url, model="llama3.1")
        agent = DocGraphAgent(repo_path=repo, config=cfg)
        result = agent.propose_change("Deprecate NimbusX v2, move to v3, EOL 2026-12-31")

    assert result.status == "proposed"
    assert result.needs_review is True
    assert "needs-review" in result.labels
    assert result.requires_pr_split is True
    assert _snapshot_tree_hashes(repo) == before


# ---------------------------------------------------------------------------
# 6. Fallback when local LLM is unreachable
# ---------------------------------------------------------------------------


def test_unreachable_local_llm_falls_back_to_rule_based(tmp_path: Path) -> None:
    """Unreachable ollama endpoint falls back to rule-based mode without crashing."""
    repo = _build_sample_repo(tmp_path)
    before = _snapshot_tree_hashes(repo)
    closed_port = _get_closed_localhost_port()

    cfg = LLMConfig(
        provider="ollama",
        base_url=f"http://127.0.0.1:{closed_port}/v1",
        model="llama3.1",
        timeout_seconds=1.0,
    )
    agent = DocGraphAgent(repo_path=repo, config=cfg)

    propose_res = agent.propose_change("Deprecate NimbusX 2.0, move to 3.0, EOL 2026-12-31")
    assert propose_res.mode == "rule-based"
    assert propose_res.fallback_used is True
    assert any("Local LLM not reachable" in w for w in propose_res.warnings)
    assert propose_res.status == "proposed"
    assert propose_res.change_yaml_draft is not None

    edge_res = agent.classify_edge_case(
        topic_path="topics/conref_consumer.dita",
        context_text='<p>Using <ph conref="shared.dita#shared/prod_name"/> in NimbusX 2.0.</p>',
    )
    assert edge_res.mode == "rule-based"
    assert edge_res.fallback_used is True
    assert any("Local LLM not reachable" in w for w in edge_res.warnings)
    assert _snapshot_tree_hashes(repo) == before


# ---------------------------------------------------------------------------
# 7. Edge case classification (Mock LLM + rule-based fallback, no conref auto-fix)
# ---------------------------------------------------------------------------


def test_classify_edge_case_mock_llm_and_rule_based_preserve_conrefs(tmp_path: Path) -> None:
    """Both Mock LLM and rule-based fallback classify edge cases without auto-fixing conrefs."""
    repo = _build_sample_repo(tmp_path)
    before = _snapshot_tree_hashes(repo)

    def _responder(_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "classification": "needs-review",
            "category": "conref_context",
            "auto_fix_allowed": False,
            "reason": "Topic contains conref; manual review required to avoid breaking shared content.",
            "confidence": 0.85,
        }

    with MockOpenAIServer(_responder) as server:
        llm_cfg = LLMConfig(provider="ollama", base_url=server.base_url, model="llama3.1")
        llm_agent = DocGraphAgent(repo_path=repo, config=llm_cfg)
        llm_res = llm_agent.classify_edge_case(
            topic_path="topics/conref_consumer.dita",
            context_text='<p>Using <ph conref="shared.dita#shared/prod_name"/> in NimbusX 2.0.</p>',
        )

    assert llm_res.classification == "needs-review"
    assert llm_res.auto_fix_allowed is False
    assert llm_res.mode == "llm"

    rb_cfg = LLMConfig(provider="rule-based", base_url="", model="rule-based")
    rb_agent = DocGraphAgent(repo_path=repo, config=rb_cfg)

    conref_res = rb_agent.classify_edge_case(
        topic_path="topics/conref_consumer.dita",
        context_text='<p>Using <ph conref="shared.dita#shared/prod_name"/> in NimbusX 2.0.</p>',
    )
    assert conref_res.mode == "rule-based"
    assert conref_res.classification == "needs-review"
    assert conref_res.auto_fix_allowed is False

    troubleshoot_res = rb_agent.classify_edge_case(
        topic_path="topics/troubleshoot_err.dita",
        context_text="Error NX-404: nimbusxctl init failed during NimbusX 2.0 upgrade.",
    )
    assert troubleshoot_res.mode == "rule-based"
    assert troubleshoot_res.category in {"troubleshooting_error", "troubleshooting"}
    assert _snapshot_tree_hashes(repo) == before
