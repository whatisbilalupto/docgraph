"""Phase 15 tests: verify DEMO.md steps, deliverables, and clean-machine simulation."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

from typer.testing import CliRunner

from docgraph.cli.main import app as cli_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def _init_git(repo: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "demo@docgraph.local"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "DocGraph Demo"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)


def test_final_deliverable_files_exist() -> None:
    """README.md, DEMO.md, docs-site, config/llm.yaml.example, and docker-compose.yml exist."""
    for rel in [
        "README.md",
        "DEMO.md",
        "docs-site/mkdocs.yml",
        "config/llm.yaml.example",
        "docker-compose.yml",
    ]:
        assert (REPO_ROOT / rel).is_file(), f"Missing deliverable: {rel}"


def test_demo_md_contains_all_required_sections() -> None:
    """DEMO.md contains all 8 required sections and key commands."""
    content = (REPO_ROOT / "DEMO.md").read_text(encoding="utf-8")
    for marker in [
        "Prerequisites",
        "Quick Start",
        "Full Demo — CLI",
        "Full Demo — Dashboard",
        "Local LLM (Ollama)",
        "LM Studio / vLLM",
        "Troubleshooting",
        "Demo Video",
        "docgraph index",
        "docgraph impact",
        "docgraph apply",
        "docgraph placement",
        "docgraph orphans",
        "docgraph validate",
        "uvicorn docgraph.api.main:app",
    ]:
        assert marker in content, f"DEMO.md missing '{marker}'"


def test_demo_md_cli_commands_work_on_clean_simulated_repo(tmp_path: Path) -> None:
    """Simulate clean machine by copying nimbusx-demo and running DEMO.md CLI steps."""
    demo_repo = tmp_path / "nimbusx-demo"
    shutil.copytree(
        REPO_ROOT / "examples" / "nimbusx-demo",
        demo_repo,
        ignore=shutil.ignore_patterns(".docgraph", ".git"),
    )
    _init_git(demo_repo)

    runner = CliRunner()

    # 1. docgraph index --repo <demo_repo>
    res_index = runner.invoke(cli_app, ["index", "--repo", str(demo_repo)])
    assert res_index.exit_code == 0, res_index.output
    assert "Indexed (full)" in res_index.output

    # 2. docgraph impact --change change-deprecate-v2.yaml --repo <demo_repo>
    res_impact = runner.invoke(
        cli_app,
        [
            "impact",
            "--change",
            str(demo_repo / "change-deprecate-v2.yaml"),
            "--repo",
            str(demo_repo),
        ],
    )
    assert res_impact.exit_code == 0, res_impact.output

    # 3. docgraph apply --change change-deprecate-v2.yaml --repo <demo_repo> --dry-run
    res_dry = runner.invoke(
        cli_app,
        [
            "apply",
            "--change",
            str(demo_repo / "change-deprecate-v2.yaml"),
            "--repo",
            str(demo_repo),
            "--dry-run",
        ],
    )
    assert res_dry.exit_code == 0, res_dry.output
    assert "DRY-RUN" in res_dry.output

    # 4. docgraph impact --change examples/command-change.yaml --repo <demo_repo>
    res_cmd = runner.invoke(
        cli_app,
        [
            "impact",
            "--change",
            str(REPO_ROOT / "examples" / "command-change.yaml"),
            "--repo",
            str(demo_repo),
        ],
    )
    assert res_cmd.exit_code == 0, res_cmd.output

    # 5. docgraph placement --new-topic examples/new-topic-install-k8s.dita --repo <demo_repo>
    res_place = runner.invoke(
        cli_app,
        [
            "placement",
            "--new-topic",
            str(REPO_ROOT / "examples" / "new-topic-install-k8s.dita"),
            "--repo",
            str(demo_repo),
        ],
    )
    assert res_place.exit_code == 0, res_place.output

    # 6. docgraph orphans --repo <demo_repo>
    res_orphans = runner.invoke(cli_app, ["orphans", "--repo", str(demo_repo)])
    assert res_orphans.exit_code == 0, res_orphans.output
    assert "Orphan topics: 20" in res_orphans.output

    # 7. docgraph validate --repo <demo_repo> (finds 5 intentional broken xrefs -> exit 1)
    res_val = runner.invoke(cli_app, ["validate", "--repo", str(demo_repo)])
    assert res_val.exit_code == 1, res_val.output
    assert "broken_xref" in res_val.output
