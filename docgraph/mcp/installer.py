"""Zero-friction MCP agent wiring for Antigravity, Claude Code, Cursor, and Codex CLI."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

SUPPORTED_TARGETS: tuple[str, ...] = ("antigravity", "claude", "cursor", "codex")


def _build_server_entry(
    *,
    mode: str,
    repo_path: Path,
    backend: str = "sqlite",
    remote_url: str | None = None,
) -> dict[str, Any]:
    args = ["mcp", "--mode", mode]
    env: dict[str, str] = {"DOCGRAPH_REPO": str(repo_path)}
    if backend == "remote":
        env["DOCGRAPH_BACKEND"] = "remote"
        if remote_url:
            env["DOCGRAPH_REMOTE_URL"] = remote_url
    return {
        "command": "docgraph",
        "args": args,
        "env": env,
    }


def _target_config_path(target: str, repo_path: Path, home_dir: Path) -> Path:
    if target == "antigravity":
        return home_dir / ".gemini" / "antigravity" / "mcp_config.json"
    if target == "claude":
        return repo_path / ".mcp.json"
    if target == "cursor":
        return repo_path / ".cursor" / "mcp.json"
    if target == "codex":
        return home_dir / ".codex" / "config.toml"
    raise ValueError(f"Unsupported MCP target '{target}'. Choose from: {', '.join(SUPPORTED_TARGETS)}")


def _merge_json_mcp_config(config_path: Path, servers: dict[str, dict[str, Any]], dry_run: bool) -> dict[str, Any]:
    existing: dict[str, Any] = {}
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, json.JSONDecodeError):
            existing = {}

    mcp_servers = existing.get("mcpServers")
    if not isinstance(mcp_servers, dict):
        mcp_servers = {}
    for name, entry in servers.items():
        mcp_servers[name] = entry
    existing["mcpServers"] = mcp_servers

    rendered = json.dumps(existing, indent=2) + "\n"
    if not dry_run:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(rendered, encoding="utf-8")

    return {"path": str(config_path), "format": "json", "written": not dry_run, "preview": rendered}


def _format_toml_server_block(name: str, entry: dict[str, Any]) -> str:
    args_toml = ", ".join(json.dumps(a) for a in entry["args"])
    lines = [
        f"[mcp_servers.{name}]",
        f'command = {json.dumps(entry["command"])}',
        f"args = [{args_toml}]",
        f"[mcp_servers.{name}.env]",
    ]
    for k, v in entry.get("env", {}).items():
        lines.append(f"{k} = {json.dumps(v)}")
    return "\n".join(lines) + "\n"


def _merge_codex_toml(config_path: Path, servers: dict[str, dict[str, Any]], dry_run: bool) -> dict[str, Any]:
    content = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    for name, entry in servers.items():
        # Strip any prior [mcp_servers.<name>] and [mcp_servers.<name>.env] sections cleanly.
        pattern = re.compile(
            rf"(?ms)^\[mcp_servers\.{re.escape(name)}(?:\.env)?\][^\n]*\n(?:(?!\[).*\n?)*"
        )
        content = pattern.sub("", content).rstrip()
        if content:
            content += "\n\n"
        content += _format_toml_server_block(name, entry)

    if not dry_run:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(content, encoding="utf-8")

    return {"path": str(config_path), "format": "toml", "written": not dry_run, "preview": content}


def configure_mcp_clients(
    repo_path: Path | str = ".",
    *,
    targets: list[str] | str = "all",
    mode: str = "both",
    backend: str = "sqlite",
    remote_url: str | None = None,
    dry_run: bool = False,
    home_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Auto-configure DocGraph Reader & Authoring MCP servers across supported AI clients."""
    repo = Path(repo_path).resolve()
    home = Path(home_dir).resolve() if home_dir is not None else Path.home()

    norm_mode = str(mode or "both").strip().lower()
    if norm_mode not in {"reader", "authoring", "both"}:
        raise ValueError(f"Invalid mode '{mode}'. Expected 'reader', 'authoring', or 'both'.")

    if isinstance(targets, str):
        raw_targets = [t.strip().lower() for t in targets.split(",") if t.strip()]
    else:
        raw_targets = [str(t).strip().lower() for t in targets if str(t).strip()]
    if not raw_targets or "all" in raw_targets:
        selected = list(SUPPORTED_TARGETS)
    else:
        selected = raw_targets
        for t in selected:
            if t not in SUPPORTED_TARGETS:
                raise ValueError(f"Unsupported target '{t}'. Choose from: all, {', '.join(SUPPORTED_TARGETS)}")

    modes = ["reader", "authoring"] if norm_mode == "both" else [norm_mode]
    servers = {
        f"docgraph-{m}": _build_server_entry(
            mode=m,
            repo_path=repo,
            backend=backend,
            remote_url=remote_url,
        )
        for m in modes
    }

    results: dict[str, dict[str, Any]] = {}
    for target in selected:
        cfg_path = _target_config_path(target, repo, home)
        if target == "codex":
            results[target] = _merge_codex_toml(cfg_path, servers, dry_run=dry_run)
        else:
            results[target] = _merge_json_mcp_config(cfg_path, servers, dry_run=dry_run)

    return {
        "repo": str(repo),
        "mode": norm_mode,
        "backend": backend,
        "dry_run": dry_run,
        "servers": list(servers.keys()),
        "targets": results,
    }
