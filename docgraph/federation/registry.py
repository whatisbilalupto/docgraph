"""Multi-repository federation registry, cross-repo graph builder, and coordinated PR planner."""

from __future__ import annotations

from collections import deque
import inspect
import math
import os
from pathlib import Path
import posixpath
from typing import Any, Callable
import uuid

import yaml

from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.federation.models import (
    ATOMIC_UNSUPPORTED_WARNING,
    ApprovalRequiredError,
    FederatedEdge,
    FederatedNode,
    MAX_FILES_PER_PR,
    MultiRepoPRPlan,
    MultiRepoStepResult,
    PRStepPlan,
    RepoConfig,
    format_federated_ref,
    node_key_metadata,
)
from docgraph.graph.models import EdgeType, make_federated_node_key, make_node_key, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.indexer.git_diff import get_head_commit, is_git_repo
from docgraph.indexer.indexer import DITA_EXTENSIONS, IGNORED_DIRS, index_repo
from docgraph.parser.dita_parser import safe_parse_dita_file
from docgraph.parser.models import ParsedMap, ParsedTopic


def load_repos_config(
    config_path: Path | str | None = None,
    repo_root: Path | str | None = None,
) -> list[RepoConfig]:
    """Load configured repositories from repos.yaml, resolving relative paths cleanly."""
    root = Path(repo_root).resolve() if repo_root is not None else None
    cfg_file: Path | None = None

    if config_path is not None:
        candidate = Path(config_path)
        if not candidate.is_absolute() and not candidate.exists() and root is not None:
            alt = root / candidate
            if alt.exists():
                candidate = alt
        if not candidate.exists():
            raise FileNotFoundError(f"Federation repos config not found: '{config_path}'")
        cfg_file = candidate.resolve()
    else:
        env_cfg = os.environ.get("DOCGRAPH_REPOS_CONFIG", "").strip()
        if env_cfg:
            candidate = Path(env_cfg)
            if not candidate.is_absolute() and not candidate.exists() and root is not None:
                alt = root / candidate
                if alt.exists():
                    candidate = alt
            if not candidate.exists():
                raise FileNotFoundError(
                    f"Federation repos config from DOCGRAPH_REPOS_CONFIG not found: '{env_cfg}'"
                )
            cfg_file = candidate.resolve()
        else:
            candidates: list[Path] = []
            if root is not None:
                candidates.extend([root / "config" / "repos.yaml", root / "repos.yaml"])
            candidates.append(Path("config") / "repos.yaml")
            for cand in candidates:
                if cand.exists() and cand.is_file():
                    cfg_file = cand.resolve()
                    break

    if cfg_file is None:
        return []

    raw_data = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}
    if isinstance(raw_data, list):
        entries = raw_data
    elif isinstance(raw_data, dict):
        entries = raw_data.get("repos") or []
    else:
        raise ValueError(f"Invalid repos.yaml structure in '{cfg_file}'")

    base_dir = cfg_file.parent
    repos: list[RepoConfig] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        raw_path = str(item.get("path") or "").strip()
        if raw_path:
            p = Path(raw_path)
            resolved_p = p.resolve() if p.is_absolute() else (base_dir / p).resolve()
        else:
            resolved_p = (root or base_dir).resolve()

        raw_db = item.get("db_path")
        resolved_db: str | None = None
        if raw_db:
            db_p = Path(str(raw_db))
            resolved_db = str(db_p.resolve() if db_p.is_absolute() else (base_dir / db_p).resolve())

        repos.append(
            RepoConfig(
                name=name,
                path=str(resolved_p),
                url=str(item.get("url") or "").strip(),
                dashboard_url=str(item.get("dashboard_url") or "").strip(),
                db_path=resolved_db,
            )
        )
    return repos


def _discover_dita_files(repo_dir: Path) -> list[str]:
    """Walk repo_dir and return sorted normalized relative DITA file paths."""
    discovered: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        for fname in sorted(filenames):
            if Path(fname).suffix.lower() not in DITA_EXTENSIONS:
                continue
            full_path = Path(dirpath) / fname
            rel = normalize_path(full_path.relative_to(repo_dir).as_posix())
            discovered.append(rel)
    return sorted(set(discovered))


class FederationRegistry:
    """Multi-repository index registry and cross-repo DITA knowledge graph."""

    def __init__(
        self,
        repos: list[RepoConfig] | list[dict[str, Any]] | Path | str | None = None,
        *,
        config_path: Path | str | None = None,
        repo_root: Path | str | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve() if repo_root is not None else None
        self.config_path = Path(config_path) if config_path is not None else None
        self.repos: list[RepoConfig] = []
        self._cross_edges: list[FederatedEdge] = []
        self._cross_edges_built: bool = False
        self._index_results: dict[str, dict[str, Any]] = {}

        if repos is not None:
            self.repos = self._coerce_repos(repos, repo_root=self.repo_root)
        elif config_path is not None:
            self.repos = load_repos_config(config_path=config_path, repo_root=self.repo_root)

    def _coerce_repos(
        self,
        config_or_repos: list[RepoConfig] | list[dict[str, Any]] | dict[str, Any] | Path | str | None,
        *,
        repo_root: Path | str | None = None,
    ) -> list[RepoConfig]:
        """Normalize repos configuration from RepoConfig list, dicts, or YAML path."""
        eff_root = Path(repo_root).resolve() if repo_root is not None else self.repo_root
        if config_or_repos is None:
            if self.repos:
                return list(self.repos)
            return load_repos_config(config_path=self.config_path, repo_root=eff_root)
        if isinstance(config_or_repos, (str, Path)):
            self.config_path = Path(config_or_repos)
            return load_repos_config(config_path=config_or_repos, repo_root=eff_root)
        if isinstance(config_or_repos, dict):
            entries = config_or_repos.get("repos") or []
            return self._coerce_repos(list(entries), repo_root=eff_root)

        result: list[RepoConfig] = []
        base = eff_root or Path.cwd()
        for item in config_or_repos:
            if isinstance(item, RepoConfig):
                p = Path(item.path)
                norm_p = p.resolve() if p.is_absolute() else (base / p).resolve()
                result.append(
                    RepoConfig(
                        name=item.name,
                        path=str(norm_p),
                        url=item.url,
                        dashboard_url=item.dashboard_url,
                        db_path=item.db_path,
                    )
                )
            elif isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                raw_path = str(item.get("path") or "").strip()
                p = Path(raw_path) if raw_path else base
                norm_p = p.resolve() if p.is_absolute() else (base / p).resolve()
                result.append(
                    RepoConfig(
                        name=name,
                        path=str(norm_p),
                        url=str(item.get("url") or "").strip(),
                        dashboard_url=str(item.get("dashboard_url") or "").strip(),
                        db_path=str(item["db_path"]) if item.get("db_path") else None,
                    )
                )
        return result

    def get_repo(self, name: str) -> RepoConfig | None:
        """Return RepoConfig by repository name."""
        target = (name or "").strip()
        for r in self.repos:
            if r.name == target:
                return r
        return None

    @staticmethod
    def format_node_ref(node: dict[str, Any] | FederatedNode, repo: str = "default") -> str:
        """Return concise ``repo:topic_id`` (or ``repo:file_path``) reference."""
        data = node.model_dump(mode="json") if hasattr(node, "model_dump") else dict(node)
        eff_repo = str(data.get("repo") or repo or "default")
        return format_federated_ref(
            eff_repo,
            topic_id=str(data.get("id") or ""),
            file_path=str(data.get("file_path") or ""),
        )

    @staticmethod
    def get_node_metadata(
        node: dict[str, Any] | FederatedNode | str,
        repo: str = "default",
    ) -> dict[str, str]:
        """Return full key metadata containing repo, file_path, product, version, and keys."""
        return node_key_metadata(node, repo=repo)

    def index_federation(
        self,
        config_or_repos: list[RepoConfig] | list[dict[str, Any]] | dict[str, Any] | Path | str | None = None,
        *,
        full: bool = False,
        strict: bool = False,
    ) -> dict[str, Any]:
        """Index each repository independently with V1 index_repo, then build cross-repo edges."""
        self.repos = self._coerce_repos(config_or_repos)
        repo_results: dict[str, dict[str, Any]] = {}

        for repo_cfg in self.repos:
            repo_dir = repo_cfg.resolved_path()
            if not repo_dir.exists() or not repo_dir.is_dir():
                if strict:
                    raise FileNotFoundError(
                        f"Configured repository '{repo_cfg.name}' path does not exist: '{repo_dir}'"
                    )
                repo_results[repo_cfg.name] = {
                    "status": "skipped",
                    "reason": f"Path does not exist: {repo_dir}",
                }
                continue

            res = index_repo(repo_dir, db_path=repo_cfg.resolved_db_path(), full=full)
            repo_results[repo_cfg.name] = {
                "status": "indexed",
                "mode": res.mode,
                "db_path": res.db_path,
                "topics_count": res.topics_count,
                "maps_count": res.maps_count,
                "edges_count": res.edges_count,
                "skipped_files": res.skipped_files,
            }

        self._index_results = repo_results
        self._cross_edges = self._build_cross_repo_edges()
        self._cross_edges_built = True

        return {
            "repos": [r.to_dict() for r in self.repos],
            "repo_results": repo_results,
            "cross_repo_edges": [e.to_dict() for e in self._cross_edges],
            "cross_repo_count": len(self._cross_edges),
        }

    def _ensure_loaded(self) -> None:
        """Ensure configured repos have databases and cross-repo edges are built."""
        if not self.repos:
            self.repos = load_repos_config(config_path=self.config_path, repo_root=self.repo_root)
        if self._cross_edges_built:
            return

        need_index = False
        for repo_cfg in self.repos:
            repo_dir = repo_cfg.resolved_path()
            db_path = repo_cfg.resolved_db_path()
            if repo_dir.exists() and repo_dir.is_dir() and not db_path.exists():
                need_index = True
                break

        if need_index:
            self.index_federation(self.repos, full=False, strict=False)
        else:
            self._cross_edges = self._build_cross_repo_edges()
            self._cross_edges_built = True

    def _load_repo_indices(self) -> dict[str, dict[str, Any]]:
        """Load V1 GraphStore nodes and keys per configured repository."""
        indices: dict[str, dict[str, Any]] = {}
        for repo_cfg in self.repos:
            db_path = repo_cfg.resolved_db_path()
            by_v1_key: dict[str, dict[str, Any]] = {}
            by_rel_path: dict[str, list[dict[str, Any]]] = {}
            by_basename: dict[str, list[dict[str, Any]]] = {}
            by_stem: dict[str, list[dict[str, Any]]] = {}
            by_topic_id: dict[str, list[dict[str, Any]]] = {}
            keys_by_name: dict[str, list[dict[str, Any]]] = {}

            if db_path.exists():
                store = GraphStore(db_path)
                try:
                    raw_nodes: list[dict[str, Any]] = []
                    for t in store.get_topics():
                        raw_nodes.append({**t, "node_type": "topic"})
                    for m in store.get_maps():
                        raw_nodes.append({**m, "node_type": "map"})

                    for node in raw_nodes:
                        nk = str(node.get("node_key") or "")
                        fp = normalize_path(str(node.get("file_path") or ""))
                        tid = str(node.get("id") or "").strip()
                        prod = str(node.get("product") or "").strip()
                        ver = str(node.get("version") or "").strip()
                        fed_key = make_federated_node_key(repo_cfg.name, fp, prod, ver)
                        enriched = {
                            **node,
                            "repo": repo_cfg.name,
                            "file_path": fp,
                            "product": prod,
                            "version": ver,
                            "node_key": nk,
                            "federated_key": fed_key,
                            "key": fed_key,
                            "short_ref": format_federated_ref(repo_cfg.name, tid, fp),
                            "repo_url": repo_cfg.url,
                            "repo_dashboard_url": repo_cfg.dashboard_url,
                        }
                        by_v1_key[nk] = enriched
                        by_rel_path.setdefault(fp, []).append(enriched)
                        bname = posixpath.basename(fp)
                        if bname:
                            by_basename.setdefault(bname, []).append(enriched)
                        stem = Path(bname).stem if bname else ""
                        if stem:
                            by_stem.setdefault(stem, []).append(enriched)
                        if tid:
                            by_topic_id.setdefault(tid, []).append(enriched)

                    for kd in store.get_keys():
                        kn = str(kd.get("key_name") or "").strip()
                        if kn:
                            keys_by_name.setdefault(kn, []).append(kd)
                finally:
                    store.close()

            indices[repo_cfg.name] = {
                "config": repo_cfg,
                "dir": repo_cfg.resolved_path(),
                "by_v1_key": by_v1_key,
                "by_rel_path": by_rel_path,
                "by_basename": by_basename,
                "by_stem": by_stem,
                "by_topic_id": by_topic_id,
                "keys_by_name": keys_by_name,
            }
        return indices

    @staticmethod
    def _pick_target_nodes(
        candidates: list[dict[str, Any]],
        src_node: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Prefer target nodes matching source product/version when multiple variants exist."""
        if len(candidates) <= 1:
            return candidates
        src_prod = str(src_node.get("product") or "").strip()
        src_ver = str(src_node.get("version") or "").strip()
        if src_prod or src_ver:
            exact = [
                c
                for c in candidates
                if str(c.get("product") or "").strip() == src_prod
                and str(c.get("version") or "").strip() == src_ver
            ]
            if exact:
                return exact
        return [candidates[0]]

    @staticmethod
    def _lookup_in_repo(
        repo_idx: dict[str, Any],
        target_str: str,
        *,
        topic_id_hint: str | None = None,
    ) -> list[dict[str, Any]]:
        """Resolve a target file path, stem, or topic ID inside a single repo's index."""
        raw = (target_str or "").strip().replace("\\", "/")
        if "#" in raw:
            raw = raw.split("#", 1)[0]
        norm = normalize_path(raw) if raw else ""
        if norm and norm != ".":
            if norm in repo_idx["by_rel_path"]:
                return repo_idx["by_rel_path"][norm]
            bname = posixpath.basename(norm)
            if bname in repo_idx["by_basename"]:
                return repo_idx["by_basename"][bname]
            stem = Path(bname).stem if "." in bname else bname
            if stem in repo_idx["by_stem"]:
                return repo_idx["by_stem"][stem]
            if stem in repo_idx["by_topic_id"]:
                return repo_idx["by_topic_id"][stem]
        if topic_id_hint and topic_id_hint in repo_idx["by_topic_id"]:
            return repo_idx["by_topic_id"][topic_id_hint]
        return []

    def _resolve_cross_repo_file_ref(
        self,
        *,
        source_repo: str,
        source_file: str,
        target_file: str,
        target_topic_id: str | None,
        indices: dict[str, dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]], str] | None:
        """Resolve a file/conref/xref/topicref reference across configured repos.

        Returns ``(target_repo, candidate_nodes, rule_name)`` or ``None`` if local or unresolved.
        """
        raw_target = (target_file or "").strip().replace("\\", "/")
        if not raw_target or "://" in raw_target:
            return None

        src_idx = indices[source_repo]
        src_dir: Path = src_idx["dir"]
        other_repos = [r for r in indices if r != source_repo]
        if not other_repos:
            return None

        # 1. Repo-prefixed syntax: "repo:path" or "repo/path"
        for other in other_repos:
            colon_prefix = f"{other}:"
            slash_prefix = f"{other}/"
            if raw_target.startswith(colon_prefix):
                rel_part = raw_target[len(colon_prefix) :].lstrip("/")
                matches = self._lookup_in_repo(
                    indices[other], rel_part, topic_id_hint=target_topic_id
                )
                if matches:
                    return (other, matches, "repo_prefix")
                return None
            if raw_target.startswith(slash_prefix):
                local_check = _resolve_target_path(source_file, raw_target)
                if local_check not in src_idx["by_rel_path"] and not (src_dir / local_check).is_file():
                    rel_part = raw_target[len(slash_prefix) :].lstrip("/")
                    matches = self._lookup_in_repo(
                        indices[other], rel_part, topic_id_hint=target_topic_id
                    )
                    if matches:
                        return (other, matches, "repo_prefix")

        # 2. Relative path escaping outside source repo root into another configured repo
        is_relative_escape = raw_target.startswith("..")
        if src_dir.exists():
            try:
                abs_target = ((src_dir / source_file).parent / raw_target).resolve()
                try:
                    abs_target.relative_to(src_dir.resolve())
                    inside_src = True
                except ValueError:
                    inside_src = False

                if not inside_src:
                    for other in other_repos:
                        other_dir = indices[other]["dir"].resolve()
                        try:
                            rel_in_other = normalize_path(
                                abs_target.relative_to(other_dir).as_posix()
                            )
                        except ValueError:
                            continue
                        matches = self._lookup_in_repo(
                            indices[other], rel_in_other, topic_id_hint=target_topic_id
                        )
                        if matches:
                            return (other, matches, "relative_escape")
            except OSError:
                pass

        if is_relative_escape:
            joined = posixpath.normpath(
                posixpath.join(posixpath.dirname(normalize_path(source_file)), raw_target)
            )
            if joined.startswith("../"):
                trimmed = joined
                while trimmed.startswith("../"):
                    trimmed = trimmed[3:]
                if "/" in trimmed:
                    seg, rest = trimmed.split("/", 1)
                    for other in other_repos:
                        other_dir_name = indices[other]["dir"].name
                        if seg in (other, other_dir_name):
                            matches = self._lookup_in_repo(
                                indices[other], rest, topic_id_hint=target_topic_id
                            )
                            if matches:
                                return (other, matches, "relative_escape")

        # Check if locally resolved before falling back to Rule 3
        local_rel = _resolve_target_path(source_file, raw_target)
        if local_rel in src_idx["by_rel_path"] or (src_dir.exists() and (src_dir / local_rel).is_file()):
            return None
        if raw_target in src_idx["by_topic_id"]:
            return None

        # 3. Unresolved local ref whose filename or <topic id> uniquely matches another repo
        repo_matches: dict[str, list[dict[str, Any]]] = {}
        for other in other_repos:
            cands = self._lookup_in_repo(
                indices[other], raw_target, topic_id_hint=target_topic_id
            )
            if cands:
                repo_matches[other] = cands

        if len(repo_matches) == 1:
            only_repo, cands = next(iter(repo_matches.items()))
            distinct_files = {c["file_path"] for c in cands}
            if len(distinct_files) == 1:
                return (only_repo, cands, "unique_fallback")

        return None

    def _resolve_cross_repo_keyref(
        self,
        *,
        source_repo: str,
        keyref_name: str,
        indices: dict[str, dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]], str] | None:
        """Resolve a <keyref> across configured repos."""
        raw_key = (keyref_name or "").strip()
        if not raw_key:
            return None

        src_idx = indices[source_repo]
        other_repos = [r for r in indices if r != source_repo]
        if not other_repos:
            return None

        # Rule 1: repo-prefixed keyref (e.g. docs-components:security-key)
        for other in other_repos:
            prefix = f"{other}:"
            if raw_key.startswith(prefix):
                clean_key = raw_key[len(prefix) :].strip()
                kd_list = indices[other]["keys_by_name"].get(clean_key, [])
                nodes = self._nodes_for_keydefs(indices[other], kd_list)
                if nodes:
                    return (other, nodes, "repo_prefix")
                # Also allow matching topic_id directly if keyref used repo:topic_id
                matches = self._lookup_in_repo(indices[other], clean_key, topic_id_hint=clean_key)
                if matches:
                    return (other, matches, "repo_prefix")
                return None

        # Local keydef exists -> not cross-repo
        if raw_key in src_idx["keys_by_name"]:
            return None

        # Rule 3: Unresolved local keyref uniquely matching a keydef in another repo
        repo_matches: dict[str, list[dict[str, Any]]] = {}
        for other in other_repos:
            kd_list = indices[other]["keys_by_name"].get(raw_key, [])
            if kd_list:
                nodes = self._nodes_for_keydefs(indices[other], kd_list)
                if nodes:
                    repo_matches[other] = nodes

        if len(repo_matches) == 1:
            only_repo, nodes = next(iter(repo_matches.items()))
            return (only_repo, nodes, "unique_fallback")
        return None

    def _nodes_for_keydefs(
        self,
        repo_idx: dict[str, Any],
        keydefs: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Resolve keydef entries to their target topic/map nodes (falling back to defining map)."""
        resolved: list[dict[str, Any]] = []
        seen: set[str] = set()
        for kd in keydefs:
            href = str(kd.get("href") or "").strip()
            map_key = str(kd.get("map_node_key") or "").strip()
            candidates: list[dict[str, Any]] = []
            if href:
                map_node = repo_idx["by_v1_key"].get(map_key)
                map_file = map_node["file_path"] if map_node else ""
                rel_target = _resolve_target_path(map_file, href.split("#", 1)[0])
                candidates = self._lookup_in_repo(repo_idx, rel_target)
            if not candidates and map_key in repo_idx["by_v1_key"]:
                candidates = [repo_idx["by_v1_key"][map_key]]
            for c in candidates:
                fk = c["federated_key"]
                if fk not in seen:
                    seen.add(fk)
                    resolved.append(c)
        return resolved

    def _build_cross_repo_edges(self) -> list[FederatedEdge]:
        """Scan DITA references across all repos and emit cross-repo FederatedEdge records."""
        indices = self._load_repo_indices()
        if len(indices) < 2:
            return []

        emitted: list[FederatedEdge] = []
        seen_edge_sigs: set[tuple[str, str, str, str, int]] = set()

        def _emit(
            src_node: dict[str, Any],
            tgt_node: dict[str, Any],
            edge_type: str,
            target_el_id: str,
            line: int,
            rule: str,
            metadata: dict[str, Any] | None = None,
        ) -> None:
            sig = (
                src_node["federated_key"],
                tgt_node["federated_key"],
                edge_type,
                target_el_id,
                line,
            )
            if sig in seen_edge_sigs:
                return
            seen_edge_sigs.add(sig)
            emitted.append(
                FederatedEdge(
                    source=src_node["federated_key"],
                    target=tgt_node["federated_key"],
                    source_repo=src_node["repo"],
                    target_repo=tgt_node["repo"],
                    edge_type=edge_type,
                    cross_repo=True,
                    source_file=src_node["file_path"],
                    target_file=tgt_node["file_path"],
                    target_element_id=target_el_id,
                    line=line,
                    resolution_rule=rule,
                    metadata=metadata or {},
                )
            )

        for source_repo, src_idx in indices.items():
            repo_dir: Path = src_idx["dir"]
            if not repo_dir.exists() or not repo_dir.is_dir():
                continue

            for rel_path in _discover_dita_files(repo_dir):
                parsed, err = safe_parse_dita_file(repo_dir / rel_path, root_dir=repo_dir)
                if err is not None or parsed is None:
                    continue

                src_nodes = src_idx["by_rel_path"].get(parsed.file_path, [])
                if not src_nodes:
                    continue

                if isinstance(parsed, ParsedTopic):
                    for src_node in src_nodes:
                        for conref in parsed.conrefs:
                            res = self._resolve_cross_repo_file_ref(
                                source_repo=source_repo,
                                source_file=parsed.file_path,
                                target_file=conref.target_file,
                                target_topic_id=conref.target_topic_id,
                                indices=indices,
                            )
                            if res is None:
                                continue
                            _, cands, rule = res
                            for tgt_node in self._pick_target_nodes(cands, src_node):
                                _emit(
                                    src_node,
                                    tgt_node,
                                    EdgeType.CONREFS.value,
                                    conref.conref_target_id or "",
                                    conref.line,
                                    rule,
                                    {
                                        "conref": conref.conref,
                                        "element_tag": conref.element_tag,
                                        "target_topic_id": conref.target_topic_id,
                                    },
                                )

                        for xref in parsed.xrefs:
                            if not xref.href:
                                continue
                            if xref.scope == "external" or "://" in xref.target_file:
                                continue
                            res = self._resolve_cross_repo_file_ref(
                                source_repo=source_repo,
                                source_file=parsed.file_path,
                                target_file=xref.target_file,
                                target_topic_id=xref.target_id,
                                indices=indices,
                            )
                            if res is None:
                                continue
                            _, cands, rule = res
                            for tgt_node in self._pick_target_nodes(cands, src_node):
                                _emit(
                                    src_node,
                                    tgt_node,
                                    EdgeType.XREFS.value,
                                    xref.target_id or "",
                                    xref.line,
                                    rule,
                                    {"href": xref.href, "text": xref.text},
                                )

                        for keyref in parsed.keyrefs:
                            res = self._resolve_cross_repo_keyref(
                                source_repo=source_repo,
                                keyref_name=keyref.keyref,
                                indices=indices,
                            )
                            if res is None:
                                continue
                            _, cands, rule = res
                            for tgt_node in self._pick_target_nodes(cands, src_node):
                                _emit(
                                    src_node,
                                    tgt_node,
                                    EdgeType.KEYREFS.value,
                                    "",
                                    keyref.line,
                                    rule,
                                    {"keyref": keyref.keyref, "element_tag": keyref.element_tag},
                                )

                elif isinstance(parsed, ParsedMap):
                    for src_node in src_nodes:
                        for topicref in parsed.topicrefs:
                            if topicref.href:
                                if topicref.scope == "external" or "://" in topicref.href:
                                    continue
                                href_parts = topicref.href.split("#", 1)
                                href_file = href_parts[0]
                                target_el = href_parts[1] if len(href_parts) > 1 else ""
                                res = self._resolve_cross_repo_file_ref(
                                    source_repo=source_repo,
                                    source_file=parsed.file_path,
                                    target_file=href_file,
                                    target_topic_id=target_el or None,
                                    indices=indices,
                                )
                                if res is None:
                                    continue
                                _, cands, rule = res
                                for tgt_node in self._pick_target_nodes(cands, src_node):
                                    _emit(
                                        src_node,
                                        tgt_node,
                                        EdgeType.INCLUDES.value,
                                        target_el,
                                        topicref.line,
                                        rule,
                                        {"href": topicref.href, "navtitle": topicref.navtitle},
                                    )
                            elif topicref.keyref:
                                res = self._resolve_cross_repo_keyref(
                                    source_repo=source_repo,
                                    keyref_name=topicref.keyref,
                                    indices=indices,
                                )
                                if res is None:
                                    continue
                                _, cands, rule = res
                                for tgt_node in self._pick_target_nodes(cands, src_node):
                                    _emit(
                                        src_node,
                                        tgt_node,
                                        EdgeType.KEYREFS.value,
                                        "",
                                        topicref.line,
                                        rule,
                                        {"keyref": topicref.keyref},
                                    )

        return emitted

    def get_graph(
        self,
        topic_id: str | None = None,
        repo: str | None = None,
        depth: int = 2,
    ) -> dict[str, Any]:
        """Return federated nodes and edges (intra-repo + cross-repo), optionally filtered."""
        self._ensure_loaded()
        indices = self._load_repo_indices()

        all_nodes_by_fk: dict[str, dict[str, Any]] = {}
        for repo_name, r_idx in indices.items():
            for node in r_idx["by_v1_key"].values():
                all_nodes_by_fk[node["federated_key"]] = node

        all_edges: list[dict[str, Any]] = []
        seen_edge_sigs: set[tuple[str, str, str, str, int]] = set()

        # Collect intra-repo edges from each repo's V1 GraphStore
        for repo_name, r_idx in indices.items():
            db_path = r_idx["config"].resolved_db_path()
            if not db_path.exists():
                continue
            store = GraphStore(db_path)
            try:
                for edge in store.get_edges():
                    src_v1 = str(edge.get("source") or "")
                    tgt_v1 = str(edge.get("target") or "")
                    src_node = r_idx["by_v1_key"].get(src_v1)
                    if src_node is None:
                        continue
                    tgt_node = r_idx["by_v1_key"].get(tgt_v1)
                    if tgt_node is None and edge.get("edge_type") == EdgeType.KEYREFS.value:
                        # Resolve local keyref to defining target node if present in same repo
                        kd_list = r_idx["keys_by_name"].get(tgt_v1, [])
                        resolved_kd_nodes = self._nodes_for_keydefs(r_idx, kd_list)
                        if resolved_kd_nodes:
                            tgt_node = resolved_kd_nodes[0]
                    if tgt_node is None:
                        # Unresolved or cross-repo dangling V1 edge (handled by self._cross_edges)
                        continue
                    sig = (
                        src_node["federated_key"],
                        tgt_node["federated_key"],
                        str(edge.get("edge_type") or ""),
                        str(edge.get("target_element_id") or ""),
                        int(edge.get("line") or 0),
                    )
                    if sig in seen_edge_sigs:
                        continue
                    seen_edge_sigs.add(sig)
                    all_edges.append(
                        {
                            "id": f"intra-{repo_name}-{edge.get('id', len(all_edges))}",
                            "source": src_node["federated_key"],
                            "target": tgt_node["federated_key"],
                            "source_repo": repo_name,
                            "target_repo": repo_name,
                            "edge_type": edge.get("edge_type"),
                            "cross_repo": False,
                            "source_file": src_node["file_path"],
                            "target_file": tgt_node["file_path"],
                            "target_element_id": edge.get("target_element_id") or "",
                            "line": int(edge.get("line") or 0),
                            "metadata": edge.get("metadata") or {},
                        }
                    )
            finally:
                store.close()

        # Add cross-repo edges
        for ce in self._cross_edges:
            if ce.source not in all_nodes_by_fk or ce.target not in all_nodes_by_fk:
                continue
            sig = (ce.source, ce.target, ce.edge_type, ce.target_element_id, ce.line)
            if sig in seen_edge_sigs:
                continue
            seen_edge_sigs.add(sig)
            d = ce.to_dict()
            d["id"] = f"cross-{len(all_edges)}"
            all_edges.append(d)

        clean_topic = (topic_id or "").strip()
        clean_repo = (repo or "").strip()

        if clean_topic:
            seed_keys = self._match_seed_keys(
                clean_topic,
                all_nodes_by_fk,
                repo_filter=clean_repo or None,
            )
            visited: set[str] = set(seed_keys)
            queue: deque[tuple[str, int]] = deque((k, 0) for k in seed_keys)
            max_depth = max(0, int(depth))

            adj_out: dict[str, list[dict[str, Any]]] = {}
            adj_in: dict[str, list[dict[str, Any]]] = {}
            for edge in all_edges:
                adj_out.setdefault(edge["source"], []).append(edge)
                adj_in.setdefault(edge["target"], []).append(edge)

            while queue:
                curr, hop = queue.popleft()
                if hop >= max_depth:
                    continue
                for edge in adj_out.get(curr, []):
                    nxt = edge["target"]
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append((nxt, hop + 1))
                for edge in adj_in.get(curr, []):
                    nxt = edge["source"]
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append((nxt, hop + 1))

            selected_nodes = [
                all_nodes_by_fk[k]
                for k in sorted(visited)
                if k in all_nodes_by_fk
            ]
            selected_edges = [
                e for e in all_edges if e["source"] in visited and e["target"] in visited
            ]
        elif clean_repo:
            selected_nodes = [
                n for n in all_nodes_by_fk.values() if n["repo"] == clean_repo
            ]
            selected_nodes.sort(key=lambda n: n["federated_key"])
            selected_keys = {n["federated_key"] for n in selected_nodes}
            selected_edges = [
                e
                for e in all_edges
                if e["source"] in selected_keys and e["target"] in selected_keys
            ]
            seed_keys = []
        else:
            selected_nodes = sorted(all_nodes_by_fk.values(), key=lambda n: n["federated_key"])
            selected_edges = all_edges
            seed_keys = []

        return {
            "nodes": selected_nodes,
            "edges": selected_edges,
            "repos": [r.to_dict() for r in self.repos],
            "cross_repo_count": sum(1 for e in selected_edges if e.get("cross_repo")),
            "total_nodes": len(selected_nodes),
            "start_keys": seed_keys,
        }

    @staticmethod
    def _match_seed_keys(
        query: str,
        nodes_by_fk: dict[str, dict[str, Any]],
        *,
        repo_filter: str | None = None,
    ) -> list[str]:
        """Find all federated node keys matching a topic_id, file_path, or repo:topic_id query."""
        q = query.strip()
        q_repo: str | None = None
        q_inner = q
        if ":" in q and not q.endswith(":"):
            cand_repo, cand_rest = q.split(":", 1)
            if cand_repo and "/" not in cand_repo and "\\" not in cand_repo:
                q_repo = cand_repo.strip()
                q_inner = cand_rest.strip()

        norm_q = normalize_path(q)
        norm_inner = normalize_path(q_inner) if q_inner else ""
        matched: list[str] = []

        for fk, node in sorted(nodes_by_fk.items()):
            if repo_filter and node["repo"] != repo_filter:
                continue
            if fk == q or node["node_key"] == q or node.get("short_ref") == q:
                matched.append(fk)
                continue
            if q_repo and node["repo"] != q_repo:
                continue

            fp = normalize_path(node.get("file_path") or "")
            bname = posixpath.basename(fp)
            stem = Path(bname).stem if bname else ""
            tid = str(node.get("id") or "").strip()

            target_check = q_inner if q_repo else q
            norm_check = norm_inner if q_repo else norm_q
            if (
                (tid and tid == target_check)
                or fp == norm_check
                or bname == target_check
                or (stem and stem == target_check)
                or node["node_key"] == target_check
            ):
                matched.append(fk)
        return matched


def _load_change_spec(change_spec: dict[str, Any] | Path | str) -> dict[str, Any]:
    """Load a multi-repo change specification from a dict, YAML path, or YAML text."""
    if isinstance(change_spec, dict):
        return dict(change_spec)
    if isinstance(change_spec, Path):
        data = yaml.safe_load(change_spec.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError(f"Change spec YAML must be a mapping: '{change_spec}'")
        return data
    if isinstance(change_spec, str):
        raw = change_spec.strip()
        if "\n" not in raw and "\r" not in raw:
            p = Path(raw)
            if p.exists() and p.is_file():
                data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                if not isinstance(data, dict):
                    raise ValueError(f"Change spec YAML must be a mapping: '{p}'")
                return data
        data = yaml.safe_load(raw) or {}
        if not isinstance(data, dict):
            raise ValueError("Change spec YAML must be a mapping.")
        return data
    raise TypeError(f"Unsupported change_spec type: {type(change_spec).__name__}")


def _topological_repo_order(
    impacted_repos: list[str],
    edges: list[dict[str, Any]],
    *,
    preferred_first: list[str] | None = None,
) -> list[str]:
    """Order impacted repositories with shared/dependency repos FIRST and consumers SECOND."""
    repo_set = set(impacted_repos)
    if len(repo_set) <= 1:
        return list(impacted_repos)

    # Edge (source_repo -> target_repo) means source_repo depends on target_repo.
    # Therefore target_repo must be merged BEFORE source_repo: merge_graph edge target_repo -> source_repo.
    merge_next: dict[str, set[str]] = {r: set() for r in repo_set}
    in_degree: dict[str, int] = {r: 0 for r in repo_set}

    for edge in edges:
        if not edge.get("cross_repo"):
            continue
        src_r = str(edge.get("source_repo") or "")
        tgt_r = str(edge.get("target_repo") or "")
        if src_r in repo_set and tgt_r in repo_set and src_r != tgt_r:
            if src_r not in merge_next[tgt_r]:
                merge_next[tgt_r].add(src_r)
                in_degree[src_r] += 1

    pref_rank = {r: idx for idx, r in enumerate(preferred_first or [])}
    config_rank = {r: idx for idx, r in enumerate(impacted_repos)}

    def _sort_key(r: str) -> tuple[int, int, int, str]:
        return (
            0 if r in pref_rank else 1,
            pref_rank.get(r, 9999),
            config_rank.get(r, 9999),
            r,
        )

    ready = sorted([r for r, deg in in_degree.items() if deg == 0], key=_sort_key)
    ordered: list[str] = []

    while ready:
        curr = ready.pop(0)
        ordered.append(curr)
        for nxt in sorted(merge_next[curr], key=_sort_key):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                ready.append(nxt)
                ready.sort(key=_sort_key)

    if len(ordered) < len(repo_set):
        remaining = sorted(repo_set - set(ordered), key=_sort_key)
        ordered.extend(remaining)

    return ordered


def plan_multi_repo_pr(
    change_spec: dict[str, Any] | Path | str,
    registry: FederationRegistry | None = None,
    repos_config: list[RepoConfig] | list[dict[str, Any]] | Path | str | None = None,
    *,
    config_path: Path | str | None = None,
    repo_root: Path | str | None = None,
) -> MultiRepoPRPlan:
    """Compute cross-repo impact and build an ordered, non-atomic multi-repo PR plan."""
    spec = _load_change_spec(change_spec)

    if registry is None:
        eff_cfg = repos_config if repos_config is not None else config_path
        registry = FederationRegistry(eff_cfg, repo_root=repo_root)
    elif repos_config is not None and not registry.repos:
        registry.repos = registry._coerce_repos(repos_config, repo_root=repo_root)

    graph = registry.get_graph(depth=10)
    nodes_by_fk = {n["federated_key"]: n for n in graph.get("nodes", [])}
    all_edges = graph.get("edges", [])

    change_id = str(spec.get("change_id") or f"fed-{uuid.uuid4().hex[:8]}").strip()
    change_type = str(spec.get("type") or spec.get("change_type") or "content_update").strip()
    target_repo_hint = str(spec.get("repo") or spec.get("target_repo") or "").strip()

    raw_targets: list[str] = []
    for key in ("target_topic", "file_path", "target"):
        val = spec.get(key)
        if isinstance(val, str) and val.strip():
            raw_targets.append(val.strip())
    if isinstance(spec.get("target_topics"), list):
        for t in spec["target_topics"]:
            if str(t).strip():
                raw_targets.append(str(t).strip())

    repo_files_set: dict[str, set[str]] = {}

    def _add_repo_file(r_name: str, f_path: str) -> None:
        norm_f = normalize_path(f_path)
        if not r_name or not norm_f or norm_f == ".":
            return
        repo_files_set.setdefault(r_name, set()).add(norm_f)

    # Parse explicit changed_files if supplied
    seed_keys: list[str] = []
    explicit_changed = spec.get("changed_files")
    if isinstance(explicit_changed, dict):
        for r_name, files in explicit_changed.items():
            if isinstance(files, list):
                for f in files:
                    _add_repo_file(str(r_name).strip(), str(f))
                    seed_keys.extend(
                        FederationRegistry._match_seed_keys(
                            str(f), nodes_by_fk, repo_filter=str(r_name).strip()
                        )
                    )
    elif isinstance(explicit_changed, list):
        for item in explicit_changed:
            s = str(item).strip()
            if not s:
                continue
            if ":" in s and not s.endswith(":"):
                r_part, f_part = s.split(":", 1)
                if registry.get_repo(r_part.strip()) is not None:
                    _add_repo_file(r_part.strip(), f_part.strip())
                    seed_keys.extend(
                        FederationRegistry._match_seed_keys(
                            f_part.strip(), nodes_by_fk, repo_filter=r_part.strip()
                        )
                    )
                    continue
            matched = FederationRegistry._match_seed_keys(
                s, nodes_by_fk, repo_filter=target_repo_hint or None
            )
            if matched:
                for mk in matched:
                    n = nodes_by_fk[mk]
                    _add_repo_file(n["repo"], n["file_path"])
                seed_keys.extend(matched)
            elif target_repo_hint:
                _add_repo_file(target_repo_hint, s)

    for target in raw_targets:
        matched = FederationRegistry._match_seed_keys(
            target, nodes_by_fk, repo_filter=target_repo_hint or None
        )
        if not matched and target_repo_hint:
            # Fallback across all repos if repo hint didn't match
            matched = FederationRegistry._match_seed_keys(target, nodes_by_fk)
        seed_keys.extend(matched)

    # Deduplicate seed_keys while preserving order
    unique_seeds = list(dict.fromkeys(seed_keys))
    seed_repos: list[str] = []
    for sk in unique_seeds:
        node = nodes_by_fk.get(sk)
        if node:
            _add_repo_file(node["repo"], node["file_path"])
            if node["repo"] not in seed_repos:
                seed_repos.append(node["repo"])

    # Walk incoming edges from seed nodes to discover cross-repo and intra-repo dependents
    adj_in: dict[str, list[dict[str, Any]]] = {}
    for edge in all_edges:
        adj_in.setdefault(edge["target"], []).append(edge)

    include_local_maps = change_type.lower() in {"deprecation", "delete", "split", "merge"}
    visited: set[str] = set(unique_seeds)
    queue: deque[str] = deque(unique_seeds)
    while queue:
        curr = queue.popleft()
        for edge in adj_in.get(curr, []):
            src_fk = edge["source"]
            src_node = nodes_by_fk.get(src_fk)
            if src_node is None:
                continue
            et = str(edge.get("edge_type") or "")
            is_cross = bool(edge.get("cross_repo"))
            if et == EdgeType.INCLUDES.value and not is_cross and not include_local_maps:
                continue
            _add_repo_file(src_node["repo"], src_node["file_path"])
            if src_fk not in visited:
                visited.add(src_fk)
                queue.append(src_fk)

    # Determine topological dependency order (dependency repos FIRST, consumers SECOND)
    config_order = [r.name for r in registry.repos if r.name in repo_files_set]
    extra_repos = sorted(r for r in repo_files_set if r not in config_order)
    impacted_repos = config_order + extra_repos
    order = _topological_repo_order(
        impacted_repos,
        all_edges,
        preferred_first=seed_repos,
    )

    repo_files = {r: sorted(repo_files_set[r]) for r in order}
    repo_counts = {r: len(repo_files[r]) for r in order}

    # Build dependency map for PRStepPlan metadata
    deps_by_repo: dict[str, set[str]] = {r: set() for r in order}
    for edge in all_edges:
        if edge.get("cross_repo"):
            sr = str(edge.get("source_repo") or "")
            tr = str(edge.get("target_repo") or "")
            if sr in deps_by_repo and tr in deps_by_repo and sr != tr:
                deps_by_repo[sr].add(tr)

    pr_title_base = str(spec.get("title") or f"DocGraph federated change ({change_id})").strip()
    pr_steps: list[PRStepPlan] = []
    step_statuses: dict[str, str] = {}
    total_prs = 0

    for idx, repo_name in enumerate(order, start=1):
        files = repo_files[repo_name]
        repo_cfg = registry.get_repo(repo_name)
        repo_path_arg = repo_cfg.resolved_path() if repo_cfg else Path(".")
        batches = plan_pr_batches(
            repo_path=repo_path_arg,
            changed_files=files,
            change_id=change_id,
            title=f"[{repo_name}] {pr_title_base}",
            body=f"Coordinated multi-repo PR step {idx}/{len(order)} for {change_id}.",
            max_files=MAX_FILES_PER_PR,
        )
        batch_dicts = [b.model_dump(mode="json") for b in batches]
        total_prs += max(1, len(batch_dicts)) if files else 0
        pr_steps.append(
            PRStepPlan(
                step_number=idx,
                repo=repo_name,
                files=files,
                file_count=len(files),
                batches=batch_dicts,
                status="pending",
                branch_name=batch_dicts[0]["branch_name"] if batch_dicts else f"docgraph/{change_id}",
                depends_on=sorted(deps_by_repo.get(repo_name, set())),
            )
        )
        step_statuses[repo_name] = "pending"

    primary_target = raw_targets[0] if raw_targets else ""
    primary_repo = target_repo_hint or (seed_repos[0] if seed_repos else (order[0] if order else ""))

    return MultiRepoPRPlan(
        plan_id=f"plan-{uuid.uuid4().hex[:10]}",
        change_id=change_id,
        target_topic=primary_target,
        target_repo=primary_repo,
        change_type=change_type,
        repo_files=repo_files,
        repo_counts=repo_counts,
        order=order,
        pr_steps=pr_steps,
        step_statuses=step_statuses,
        total_prs=total_prs,
        atomic=False,
        warning=ATOMIC_UNSUPPORTED_WARNING,
    )


def _invoke_step_executor(
    executor: Callable[..., Any],
    plan: MultiRepoPRPlan,
    step: PRStepPlan,
    repo_name: str,
    files: list[str],
    dry_run: bool,
) -> Any:
    """Invoke a user/test PR executor callable flexibly based on its signature."""
    sig = inspect.signature(executor)
    params = list(sig.parameters.values())
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
    if has_varargs:
        return executor(plan, repo_name, files)

    named_params = {
        p.name: p
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    if any(k in named_params for k in ("plan", "step", "repo_name", "repo", "files", "dry_run")):
        kwargs: dict[str, Any] = {}
        if "plan" in named_params:
            kwargs["plan"] = plan
        if "step" in named_params:
            kwargs["step"] = step
        if "repo_name" in named_params:
            kwargs["repo_name"] = repo_name
        if "repo" in named_params:
            kwargs["repo"] = repo_name
        if "files" in named_params:
            kwargs["files"] = files
        if "dry_run" in named_params:
            kwargs["dry_run"] = dry_run
        return executor(**kwargs)

    positional = [
        p
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) == 0:
        return executor()
    if len(positional) == 1:
        return executor(step)
    if len(positional) == 2:
        return executor(repo_name, files)
    if len(positional) == 3:
        return executor(plan, repo_name, files)
    return executor(plan, step, repo_name, files)


def execute_multi_repo_pr_step(
    plan: MultiRepoPRPlan,
    repo_name: str,
    approval: bool = True,
    executor: Callable[..., Any] | None = None,
    dry_run: bool = False,
    *,
    registry: FederationRegistry | None = None,
    repos_config: list[RepoConfig] | list[dict[str, Any]] | Path | str | None = None,
    mark_merged: bool = False,
) -> MultiRepoStepResult:
    """Execute PR creation for ONLY a single repo in a MultiRepoPRPlan.

    Never performs atomic multi-repo commits/rollbacks. If an earlier repo PR already
    succeeded/merged and this step fails, earlier PRs remain untouched and manual
    rollback instructions are returned.
    """
    if approval is not True:
        raise ApprovalRequiredError("Human approval required (approval=True) to execute multi-repo PR step.")

    target_repo = (repo_name or "").strip()
    step = next((s for s in plan.pr_steps if s.repo == target_repo), None)
    if step is None:
        if target_repo in plan.repo_files:
            files = list(plan.repo_files[target_repo])
            step = PRStepPlan(
                step_number=len(plan.pr_steps) + 1,
                repo=target_repo,
                files=files,
                file_count=len(files),
                status="pending",
            )
            plan.pr_steps.append(step)
        else:
            raise ValueError(f"Repository '{repo_name}' not found in plan '{plan.plan_id}'.")

    files = list(step.files)
    if registry is None and repos_config is not None:
        registry = FederationRegistry(repos_config)
    repo_cfg = registry.get_repo(target_repo) if registry is not None else None
    repo_dir = repo_cfg.resolved_path() if repo_cfg else Path(".")

    planned_batches = plan_pr_batches(
        repo_path=repo_dir,
        changed_files=files,
        change_id=plan.change_id or plan.plan_id,
        title=f"[{target_repo}] DocGraph change {plan.change_id or plan.plan_id}",
        body=f"Step {step.step_number}/{max(1, len(plan.pr_steps))} (non-atomic federation PR).",
        max_files=MAX_FILES_PER_PR,
    )
    batch_dicts = [b.model_dump(mode="json") for b in planned_batches]
    # Defensive invariant check: every PR batch strictly <= 50 files
    for b in batch_dicts:
        if len(b.get("files", [])) > MAX_FILES_PER_PR:
            raise RuntimeError(f"PR batch exceeded max_files={MAX_FILES_PER_PR}")

    error_msg = ""
    status = "merged" if mark_merged else "created"
    branch_name = step.branch_name or (batch_dicts[0]["branch_name"] if batch_dicts else f"docgraph/{plan.change_id}")
    pr_url = ""
    commit_sha = ""

    try:
        if executor is not None:
            res = _invoke_step_executor(executor, plan, step, target_repo, files, dry_run)
            if res is False:
                status = "failed"
                error_msg = f"Executor returned False for repository '{target_repo}'."
            elif isinstance(res, dict):
                res_status = str(res.get("status") or "").strip().lower()
                if res.get("ok") is False or res_status == "failed" or res.get("error"):
                    status = "failed"
                    error_msg = str(
                        res.get("error") or res.get("detail") or f"PR execution failed for '{target_repo}'."
                    )
                else:
                    if res_status in {"merged", "created"}:
                        status = res_status
                    pr_url = str(res.get("pr_url") or pr_url)
                    branch_name = str(res.get("branch_name") or branch_name)
                    commit_sha = str(res.get("commit_sha") or commit_sha)
        else:
            if not dry_run and repo_dir.exists() and is_git_repo(repo_dir) and get_head_commit(repo_dir):
                created_batches = create_pr_batches(
                    repo_path=repo_dir,
                    changed_files=files,
                    change_id=plan.change_id or plan.plan_id,
                    title=f"[{target_repo}] DocGraph change {plan.change_id or plan.plan_id}",
                    body=f"Step {step.step_number}/{max(1, len(plan.pr_steps))} (non-atomic federation PR).",
                    max_files=MAX_FILES_PER_PR,
                )
                if created_batches:
                    batch_dicts = [b.model_dump(mode="json") for b in created_batches]
                    branch_name = created_batches[0].branch_name
                    commit_sha = created_batches[0].commit_sha or ""
            if repo_cfg and repo_cfg.url and not pr_url:
                pr_url = f"{repo_cfg.url.rstrip('/')}/pull/new/{branch_name}"
    except Exception as exc:
        status = "failed"
        error_msg = str(exc) or exc.__class__.__name__

    step.status = status
    step.batches = batch_dicts
    step.branch_name = branch_name
    step.pr_url = pr_url
    step.commit_sha = commit_sha
    step.error = error_msg
    plan.step_statuses[target_repo] = status

    # Check for partial failure: earlier PR(s) succeeded/merged while this PR failed
    partial_failure = False
    warning = ""
    rollback_steps: list[str] = []

    if status == "failed":
        earlier_succeeded = [
            s
            for s in plan.pr_steps
            if s.repo != target_repo and s.status in {"merged", "created"}
        ]
        if earlier_succeeded:
            partial_failure = True
            first_prev = earlier_succeeded[0]
            if first_prev.step_number == 1 and step.step_number == 2:
                warning = "PR 1 merged, PR 2 failed - manual rollback needed"
            else:
                warning = (
                    f"PR {first_prev.step_number} merged, PR {step.step_number} failed - manual rollback needed"
                )
            for s in earlier_succeeded:
                ref_label = s.branch_name or f"docgraph/{plan.change_id or plan.plan_id}"
                sha_note = f" (commit {s.commit_sha})" if s.commit_sha else ""
                rollback_steps.append(
                    f"Manually revert PR {s.step_number} in '{s.repo}' (branch '{ref_label}'{sha_note})"
                )
            rollback_steps.append(
                f"Investigate failure in '{target_repo}': {error_msg or 'PR creation failed'}"
            )
            rollback_steps.append(
                f"Re-validate cross-repo references across {', '.join(plan.order)} after manual rollback"
            )

    return MultiRepoStepResult(
        plan_id=plan.plan_id,
        repo=target_repo,
        step_number=step.step_number,
        status=status,
        files=files,
        file_count=len(files),
        batches=batch_dicts,
        pr_url=pr_url,
        branch_name=branch_name,
        commit_sha=commit_sha,
        dry_run=dry_run,
        partial_failure=partial_failure,
        warning=warning,
        error=error_msg,
        rollback_steps=rollback_steps,
        step_statuses=dict(plan.step_statuses),
    )
