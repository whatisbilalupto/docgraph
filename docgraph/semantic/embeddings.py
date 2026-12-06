"""Semantic embedding generation, SQLite vector storage, duplicate detection, and placement scoring."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import difflib
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
import time
from typing import Any, Iterator, Sequence

import httpx
from lxml import etree
import yaml

from docgraph.editor.deprecation import _localname
from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore
from docgraph.placement.engine import (
    _TOKEN_RE,
    _build_map_entries,
    _make_secure_parser,
    _resolve_repo_input_path,
    _resolve_topic_record,
    compute_text_similarity,
    extract_topic_entities,
    suggest_placement,
)
from docgraph.semantic.models import (
    DuplicatePair,
    DuplicatesResult,
    EmbeddingsConfig,
    ReindexResult,
)

logger = logging.getLogger(__name__)

_FALLBACK_LOG_MSG = "Embeddings unavailable, falling back to lexical"
_DEFAULT_CONFIG_PATH = Path("config/embeddings.yaml")
_EMBEDDING_BODY_TAGS = frozenset({"section", "task"})
_FALLBACK_XML_BLOCK_TAGS = frozenset({"step", "substep", "example", "refsyn", "p", "context", "result"})


def _ensure_embeddings_table(conn: sqlite3.Connection) -> None:
    """Create the topic_embeddings SQLite table if it does not exist."""
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS topic_embeddings (
                topic_id TEXT PRIMARY KEY,
                embedding BLOB,
                model TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )


@contextmanager
def _resolve_store(store_or_db_path: GraphStore | Path | str) -> Iterator[GraphStore]:
    """Yield an open GraphStore without closing caller-owned instances."""
    if isinstance(store_or_db_path, GraphStore):
        _ensure_embeddings_table(store_or_db_path._conn)
        yield store_or_db_path
        return

    store = GraphStore(store_or_db_path)
    try:
        _ensure_embeddings_table(store._conn)
        yield store
    finally:
        store.close()


def _infer_repo_root(
    store_or_db_path: GraphStore | Path | str,
    repo_path: Path | str | None,
) -> Path | None:
    """Infer repository root directory from explicit repo_path or database path."""
    if repo_path is not None:
        return Path(repo_path).resolve()
    db_str = (
        store_or_db_path.db_path
        if isinstance(store_or_db_path, GraphStore)
        else str(store_or_db_path)
    )
    if db_str and db_str != ":memory:":
        db_p = Path(db_str).resolve()
        if db_p.parent.name == ".docgraph":
            return db_p.parent.parent
    cwd = Path(".").resolve()
    return cwd


def load_embeddings_config(config_path: Path | str | None = None) -> EmbeddingsConfig:
    """Load EmbeddingsConfig from YAML with DOCGRAPH_EMBEDDINGS_* / OLLAMA_HOST env overrides."""
    raw: dict[str, Any] = {}
    if config_path is not None:
        target = Path(config_path)
        if not target.exists():
            raise FileNotFoundError(f"Embeddings config file not found: '{target}'")
        loaded = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"Embeddings config file '{target}' must contain a YAML mapping.")
        raw.update(loaded)
    elif _DEFAULT_CONFIG_PATH.exists():
        loaded = yaml.safe_load(_DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            raw.update(loaded)

    env_provider = os.environ.get("DOCGRAPH_EMBEDDINGS_PROVIDER", "").strip()
    if env_provider:
        raw["provider"] = env_provider

    env_model = os.environ.get("DOCGRAPH_EMBEDDINGS_MODEL", "").strip()
    if env_model:
        raw["model"] = env_model

    env_url = os.environ.get("DOCGRAPH_EMBEDDINGS_URL", "").strip()
    if env_url:
        raw["base_url"] = env_url
    else:
        ollama_host = os.environ.get("OLLAMA_HOST", "").strip()
        eff_provider = str(raw.get("provider") or "ollama").strip().lower()
        if ollama_host and eff_provider == "ollama":
            if not ollama_host.startswith(("http://", "https://")):
                ollama_host = f"http://{ollama_host}"
            raw["base_url"] = ollama_host

    env_thresh = os.environ.get("DOCGRAPH_EMBEDDINGS_THRESHOLD", "").strip()
    if env_thresh:
        raw["threshold"] = float(env_thresh)

    return EmbeddingsConfig.model_validate(raw)


def _coerce_config(
    config: EmbeddingsConfig | Path | str | dict[str, Any] | None,
    base_url: str | None = None,
) -> EmbeddingsConfig:
    """Resolve an EmbeddingsConfig from various input types and optional base_url override."""
    if config is None:
        cfg = load_embeddings_config()
    elif isinstance(config, EmbeddingsConfig):
        cfg = config.model_copy()
    elif isinstance(config, (Path, str)):
        cfg = load_embeddings_config(config)
    elif isinstance(config, dict):
        cfg = EmbeddingsConfig.model_validate(config)
    else:
        raise TypeError(f"Unsupported config type: {type(config)!r}")

    if base_url is not None and str(base_url).strip():
        cfg = cfg.model_copy(update={"base_url": str(base_url).strip().rstrip("/")})
    return cfg


def _serialize_vector(vec: Sequence[float]) -> bytes:
    """Serialize a float vector into a compact little-endian float64 BLOB."""
    return struct.pack(f"<{len(vec)}d", *(float(x) for x in vec))


def _deserialize_vector(blob: bytes | memoryview | None) -> list[float]:
    """Deserialize a float64 BLOB back into a list of Python floats."""
    if not blob:
        return []
    raw = bytes(blob)
    if len(raw) % 8 != 0:
        return []
    count = len(raw) // 8
    if count == 0:
        return []
    return list(struct.unpack(f"<{count}d", raw))


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute exact cosine similarity between two equal-length vectors without requiring numpy."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0

    dot = math.fsum(float(a) * float(b) for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(math.fsum(float(a) * float(a) for a in vec_a))
    norm_b = math.sqrt(math.fsum(float(b) * float(b) for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    sim = dot / (norm_a * norm_b)
    return max(-1.0, min(1.0, float(sim)))


def _split_words_into_chunks(text: str, max_tokens: int) -> list[str]:
    """Split text into chunks each containing at most max_tokens whitespace tokens."""
    words = text.split()
    if not words:
        return []
    if len(words) <= max_tokens:
        return [" ".join(words)]
    return [
        " ".join(words[i : i + max_tokens])
        for i in range(0, len(words), max_tokens)
    ]


def _split_plain_text_blocks(text: str, max_tokens: int) -> list[str]:
    """Split plain text by paragraph blocks when possible, keeping chunks <= max_tokens."""
    words = text.split()
    if not words:
        return []
    if len(words) <= max_tokens:
        return [" ".join(words)]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    if len(paragraphs) <= 1:
        return _split_words_into_chunks(text, max_tokens)

    chunks: list[str] = []
    current_parts: list[str] = []
    current_count = 0

    for para in paragraphs:
        para_words = para.split()
        if len(para_words) > max_tokens:
            if current_parts:
                chunks.append(" ".join(current_parts))
                current_parts = []
                current_count = 0
            chunks.extend(_split_words_into_chunks(para, max_tokens))
            continue

        if current_count + len(para_words) > max_tokens and current_parts:
            chunks.append(" ".join(current_parts))
            current_parts = [" ".join(para_words)]
            current_count = len(para_words)
        else:
            current_parts.append(" ".join(para_words))
            current_count += len(para_words)

    if current_parts:
        chunks.append(" ".join(current_parts))
    return chunks


def _extract_xml_chunks(root: etree._Element, max_tokens: int) -> list[str]:
    """Extract normalized text from XML and split by <section>/<task> when exceeding max_tokens."""
    full_text = " ".join("".join(root.itertext()).split())
    if not full_text:
        return []
    if len(full_text.split()) <= max_tokens:
        return [full_text]

    raw_blocks: list[str] = []
    title_text = ""
    shortdesc_text = ""

    for child in root:
        if not isinstance(child.tag, str):
            continue
        tag = _localname(child)
        if tag == "title" and not title_text:
            title_text = " ".join("".join(child.itertext()).split())
        elif tag in ("shortdesc", "abstract") and not shortdesc_text:
            shortdesc_text = " ".join("".join(child.itertext()).split())

    header = " ".join(p for p in (title_text, shortdesc_text) if p)

    # Prefer top-level <section> or <task> elements inside the XML tree.
    section_or_task_els: list[etree._Element] = []

    def _collect_sections(el: etree._Element, is_root: bool = False) -> None:
        for child in el:
            if not isinstance(child.tag, str):
                continue
            tag = _localname(child)
            if not is_root and tag in _EMBEDDING_BODY_TAGS:
                section_or_task_els.append(child)
            elif is_root and tag == "task":
                section_or_task_els.append(child)
            else:
                _collect_sections(child, is_root=False)

    _collect_sections(root, is_root=True)

    if section_or_task_els:
        if header:
            raw_blocks.append(header)
        for el in section_or_task_els:
            txt = " ".join("".join(el.itertext()).split())
            if txt:
                raw_blocks.append(txt)
    else:
        # Fallback to granular DITA block elements (<step>, <p>, etc.)
        block_els: list[etree._Element] = []

        def _collect_blocks(el: etree._Element) -> None:
            for child in el:
                if not isinstance(child.tag, str):
                    continue
                if _localname(child) in _FALLBACK_XML_BLOCK_TAGS:
                    block_els.append(child)
                else:
                    _collect_blocks(child)

        _collect_blocks(root)
        if block_els:
            if header:
                raw_blocks.append(header)
            for el in block_els:
                txt = " ".join("".join(el.itertext()).split())
                if txt:
                    raw_blocks.append(txt)

    if not raw_blocks:
        return _split_plain_text_blocks(full_text, max_tokens)

    # Group smaller blocks up to max_tokens and split oversized blocks cleanly.
    chunks: list[str] = []
    current: list[str] = []
    current_count = 0
    for block in raw_blocks:
        words = block.split()
        if len(words) > max_tokens:
            if current:
                chunks.append(" ".join(current))
                current = []
                current_count = 0
            chunks.extend(_split_words_into_chunks(block, max_tokens))
            continue
        if current_count + len(words) > max_tokens and current:
            chunks.append(" ".join(current))
            current = [block]
            current_count = len(words)
        else:
            current.append(block)
            current_count += len(words)
    if current:
        chunks.append(" ".join(current))
    return chunks


def _prepare_chunks(topic_text: str | Path, max_chunk_tokens: int) -> list[str]:
    """Prepare one or more text chunks from raw XML, plain text, or a file path."""
    if isinstance(topic_text, Path):
        try:
            raw_text = topic_text.read_text(encoding="utf-8")
        except OSError:
            return []
    else:
        raw_text = str(topic_text or "")

    stripped = raw_text.strip()
    if not stripped:
        return []

    max_toks = max(1, int(max_chunk_tokens))
    if stripped.startswith("<"):
        try:
            root = etree.fromstring(stripped.encode("utf-8"), parser=_make_secure_parser())
            if root is not None and isinstance(root.tag, str):
                return _extract_xml_chunks(root, max_toks)
        except (etree.XMLSyntaxError, ValueError):
            pass

    return _split_plain_text_blocks(stripped, max_toks)


def _request_embedding(
    text: str,
    cfg: EmbeddingsConfig,
    *,
    client: httpx.Client | None = None,
) -> list[float] | None:
    """Call the configured embedding provider for a single chunk; return None on any error."""
    if not text.strip():
        return None

    provider = cfg.provider
    headers: dict[str, str] = {"Content-Type": "application/json"}
    base = cfg.base_url.rstrip("/")

    if provider == "openai":
        api_key = cfg.api_key or os.environ.get(cfg.openai_api_key_env or "OPENAI_API_KEY", "").strip()
        if not api_key:
            logger.warning(_FALLBACK_LOG_MSG)
            return None
        base = base or "https://api.openai.com/v1"
        if base.endswith("/embeddings"):
            url = base
        elif base.endswith("/v1"):
            url = f"{base}/embeddings"
        else:
            url = f"{base}/v1/embeddings"
        headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {"model": cfg.model, "input": text}
    elif provider == "lm_studio":
        base = base or "http://localhost:1234"
        if base.endswith("/embeddings"):
            url = base
        elif base.endswith("/v1"):
            url = f"{base}/embeddings"
        else:
            url = f"{base}/v1/embeddings"
        payload = {"model": cfg.model, "input": text}
    else:
        # Default: Ollama native /api/embeddings endpoint
        base = base or "http://localhost:11434"
        if base.endswith("/v1"):
            base = base[:-3]
        url = base if base.endswith("/api/embeddings") else f"{base}/api/embeddings"
        payload = {"model": cfg.model, "prompt": text}

    try:
        if client is not None:
            resp = client.post(url, headers=headers, json=payload)
        else:
            with httpx.Client(timeout=float(cfg.timeout)) as local_client:
                resp = local_client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            logger.warning(_FALLBACK_LOG_MSG)
            return None
        data = resp.json()
    except Exception:
        logger.warning(_FALLBACK_LOG_MSG)
        return None

    if not isinstance(data, dict):
        logger.warning(_FALLBACK_LOG_MSG)
        return None

    raw_vec: Any = None
    if provider == "ollama":
        raw_vec = data.get("embedding")
        if raw_vec is None and isinstance(data.get("embeddings"), list) and data["embeddings"]:
            raw_vec = data["embeddings"][0]
    else:
        items = data.get("data")
        if isinstance(items, list) and items and isinstance(items[0], dict):
            raw_vec = items[0].get("embedding")
        if raw_vec is None:
            raw_vec = data.get("embedding")

    if not isinstance(raw_vec, list) or not raw_vec:
        logger.warning(_FALLBACK_LOG_MSG)
        return None

    try:
        vec = [float(x) for x in raw_vec if not isinstance(x, bool)]
    except (TypeError, ValueError):
        logger.warning(_FALLBACK_LOG_MSG)
        return None

    if len(vec) != len(raw_vec):
        logger.warning(_FALLBACK_LOG_MSG)
        return None
    return vec


def embed_topic(
    topic_text: str | Path,
    config: EmbeddingsConfig | Path | str | dict[str, Any] | None = None,
    base_url: str | None = None,
    *,
    client: httpx.Client | None = None,
) -> list[float] | None:
    """Embed topic XML or text, chunking >max_chunk_tokens inputs and averaging chunk vectors."""
    cfg = _coerce_config(config, base_url=base_url)
    chunks = _prepare_chunks(topic_text, cfg.max_chunk_tokens)
    if not chunks:
        return None

    chunk_vecs: list[list[float]] = []
    for chunk in chunks:
        vec = _request_embedding(chunk, cfg, client=client)
        if vec is None:
            return None
        chunk_vecs.append(vec)

    if len(chunk_vecs) == 1:
        return chunk_vecs[0]

    dim = len(chunk_vecs[0])
    if any(len(v) != dim for v in chunk_vecs):
        logger.warning(_FALLBACK_LOG_MSG)
        return None

    n = float(len(chunk_vecs))
    return [math.fsum(v[i] for v in chunk_vecs) / n for i in range(dim)]


def _read_topic_text_for_embedding(
    topic: dict[str, Any],
    repo_root: Path | None,
) -> str:
    """Read raw DITA XML from disk when available, else synthesize text from GraphStore metadata."""
    file_path = normalize_path(str(topic.get("file_path") or ""))
    if repo_root is not None and file_path:
        disk_path = repo_root / file_path
        if disk_path.exists() and disk_path.is_file():
            try:
                raw = disk_path.read_text(encoding="utf-8")
                if raw.strip():
                    return raw
            except OSError:
                pass
    parts = [
        str(topic.get("title") or "").strip(),
        str(topic.get("shortdesc") or "").strip(),
        str(topic.get("id") or "").strip(),
        file_path,
    ]
    return " ".join(p for p in parts if p)


def _read_topic_text_for_lexical(
    topic: dict[str, Any],
    repo_root: Path | None,
    cache: dict[str, str],
) -> str:
    """Extract clean full_text for lexical similarity comparison (cached per file_path)."""
    file_path = normalize_path(str(topic.get("file_path") or ""))
    if file_path and file_path in cache:
        return cache[file_path]

    if repo_root is not None and file_path:
        disk_path = repo_root / file_path
        if disk_path.exists() and disk_path.is_file():
            ent = extract_topic_entities(disk_path)
            if ent.get("valid") and ent.get("full_text"):
                text = str(ent["full_text"])
                cache[file_path] = text
                return text

    fallback = " ".join(
        p
        for p in (
            str(topic.get("title") or "").strip(),
            str(topic.get("shortdesc") or "").strip(),
            str(topic.get("id") or "").strip(),
        )
        if p
    )
    if file_path:
        cache[file_path] = fallback
    return fallback


def _load_stored_embeddings(
    conn: sqlite3.Connection,
    model: str | None = None,
) -> dict[str, tuple[list[float], str]]:
    """Load cached embeddings from topic_embeddings table keyed by topic_id (node_key)."""
    _ensure_embeddings_table(conn)
    if model:
        rows = conn.execute(
            "SELECT topic_id, embedding, model FROM topic_embeddings WHERE model = ?",
            (model,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT topic_id, embedding, model FROM topic_embeddings"
        ).fetchall()

    result: dict[str, tuple[list[float], str]] = {}
    for row in rows:
        vec = _deserialize_vector(row["embedding"])
        if vec:
            result[str(row["topic_id"])] = (vec, str(row["model"] or ""))
    return result


def _upsert_embedding(
    conn: sqlite3.Connection,
    topic_id: str,
    vec: Sequence[float],
    model: str,
    *,
    commit: bool = True,
) -> None:
    """Persist a topic embedding vector into topic_embeddings."""
    blob = _serialize_vector(vec)
    now_iso = datetime.now(timezone.utc).isoformat()
    if commit:
        with conn:
            conn.execute(
                """
                INSERT INTO topic_embeddings (topic_id, embedding, model, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(topic_id) DO UPDATE SET
                    embedding = excluded.embedding,
                    model = excluded.model,
                    updated_at = excluded.updated_at
                """,
                (topic_id, blob, model, now_iso),
            )
    else:
        conn.execute(
            """
            INSERT INTO topic_embeddings (topic_id, embedding, model, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(topic_id) DO UPDATE SET
                embedding = excluded.embedding,
                model = excluded.model,
                updated_at = excluded.updated_at
            """,
            (topic_id, blob, model, now_iso),
        )


def reindex_embeddings(
    store_or_db_path: GraphStore | Path | str,
    repo_path: Path | str | None = None,
    config: EmbeddingsConfig | Path | str | dict[str, Any] | None = None,
    *,
    base_url: str | None = None,
) -> ReindexResult:
    """Embed all topics in the graph database and store vectors in topic_embeddings."""
    started = time.perf_counter()
    cfg = _coerce_config(config, base_url=base_url)
    repo_root = _infer_repo_root(store_or_db_path, repo_path)

    with _resolve_store(store_or_db_path) as store:
        topics = store.get_topics()
        total = len(topics)
        indexed = 0
        skipped = 0
        fallback_used = False
        file_vec_cache: dict[str, list[float]] = {}
        pending_writes: list[tuple[str, bytes, str, str]] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        with httpx.Client(timeout=float(cfg.timeout)) as client:
            for idx, topic in enumerate(topics):
                node_key = str(topic.get("node_key") or "")
                file_path = normalize_path(str(topic.get("file_path") or ""))
                if not node_key:
                    skipped += 1
                    continue

                if file_path and file_path in file_vec_cache:
                    vec = file_vec_cache[file_path]
                else:
                    raw_text = _read_topic_text_for_embedding(topic, repo_root)
                    if not raw_text.strip():
                        skipped += 1
                        continue
                    vec_opt = embed_topic(raw_text, config=cfg, client=client)
                    if vec_opt is None:
                        fallback_used = True
                        skipped += total - idx
                        break
                    vec = vec_opt
                    if file_path:
                        file_vec_cache[file_path] = vec

                pending_writes.append((node_key, _serialize_vector(vec), cfg.model, now_iso))
                indexed += 1

        if pending_writes:
            with store._conn:
                store._conn.executemany(
                    """
                    INSERT INTO topic_embeddings (topic_id, embedding, model, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(topic_id) DO UPDATE SET
                        embedding = excluded.embedding,
                        model = excluded.model,
                        updated_at = excluded.updated_at
                    """,
                    pending_writes,
                )

    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
    if fallback_used:
        msg = f"{_FALLBACK_LOG_MSG} (indexed={indexed}, skipped={skipped})."
    else:
        msg = f"Indexed {indexed} topic embedding(s) using {cfg.provider}/{cfg.model}."

    return ReindexResult(
        indexed=indexed,
        skipped=skipped,
        total=total,
        model=cfg.model,
        provider=cfg.provider,
        fallback_used=fallback_used,
        duration_ms=duration_ms,
        message=msg,
    )


def _passes_lexical_upper_bound(text_a: str, text_b: str, threshold: float) -> bool:
    """Exact upper bound check for compute_text_similarity >= threshold."""
    norm_a = " ".join((text_a or "").lower().split())
    norm_b = " ".join((text_b or "").lower().split())
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    sm = difflib.SequenceMatcher(None, norm_a, norm_b)
    if 0.7 * sm.real_quick_ratio() + 0.3 < threshold:
        return False
    if 0.7 * sm.quick_ratio() + 0.3 < threshold:
        return False
    return True


def find_semantic_duplicates(
    store_or_db_path: GraphStore | Path | str,
    threshold: float | None = None,
    repo_path: Path | str | None = None,
    config: EmbeddingsConfig | Path | str | dict[str, Any] | None = None,
    mode: str = "semantic",
    *,
    base_url: str | None = None,
) -> DuplicatesResult:
    """Detect near-duplicate topics using semantic embeddings with graceful lexical fallback."""
    cfg = _coerce_config(config, base_url=base_url)
    eff_threshold = float(cfg.threshold if threshold is None else threshold)
    req_mode = str(mode or "semantic").strip().lower()
    if req_mode not in ("semantic", "lexical"):
        req_mode = "semantic"

    repo_root = _infer_repo_root(store_or_db_path, repo_path)

    with _resolve_store(store_or_db_path) as store:
        topics = store.get_topics()
        lexical_cache: dict[str, str] = {}
        topic_lex_texts: list[str] = [
            _read_topic_text_for_lexical(t, repo_root, lexical_cache) for t in topics
        ]

        stored = _load_stored_embeddings(store._conn, model=cfg.model)
        if not stored:
            stored = _load_stored_embeddings(store._conn, model=None)

        vectors: dict[str, list[float]] = {k: v[0] for k, v in stored.items()}
        fallback_used = False
        effective_mode = req_mode

        if req_mode == "semantic" and topics:
            missing_indices = [
                i
                for i, t in enumerate(topics)
                if str(t.get("node_key") or "") and str(t.get("node_key") or "") not in vectors
            ]
            if missing_indices:
                file_vec_cache: dict[str, list[float]] = {}
                for t in topics:
                    nk = str(t.get("node_key") or "")
                    fp = normalize_path(str(t.get("file_path") or ""))
                    if nk in vectors and fp and fp not in file_vec_cache:
                        file_vec_cache[fp] = vectors[nk]

                new_rows: list[tuple[str, bytes, str, str]] = []
                now_iso = datetime.now(timezone.utc).isoformat()
                provider_down = False
                with httpx.Client(timeout=float(cfg.timeout)) as client:
                    for idx in missing_indices:
                        t = topics[idx]
                        nk = str(t.get("node_key") or "")
                        fp = normalize_path(str(t.get("file_path") or ""))
                        if fp and fp in file_vec_cache:
                            vec = file_vec_cache[fp]
                        else:
                            raw_text = _read_topic_text_for_embedding(t, repo_root)
                            if not raw_text.strip():
                                continue
                            vec_opt = embed_topic(raw_text, config=cfg, client=client)
                            if vec_opt is None:
                                provider_down = True
                                break
                            vec = vec_opt
                            if fp:
                                file_vec_cache[fp] = vec
                        vectors[nk] = vec
                        new_rows.append((nk, _serialize_vector(vec), cfg.model, now_iso))

                if new_rows:
                    with store._conn:
                        store._conn.executemany(
                            """
                            INSERT INTO topic_embeddings (topic_id, embedding, model, updated_at)
                            VALUES (?, ?, ?, ?)
                            ON CONFLICT(topic_id) DO UPDATE SET
                                embedding = excluded.embedding,
                                model = excluded.model,
                                updated_at = excluded.updated_at
                            """,
                            new_rows,
                        )

                if provider_down and len(vectors) < 2:
                    fallback_used = True
                    effective_mode = "lexical"

            elif len(vectors) < 2 and len(topics) >= 2:
                logger.warning(_FALLBACK_LOG_MSG)
                fallback_used = True
                effective_mode = "lexical"

        # Precompute norms for fast pure-Python cosine similarity across pairs
        norms: dict[str, float] = {}
        for nk, vec in vectors.items():
            norms[nk] = math.sqrt(math.fsum(x * x for x in vec))

        pairs: list[DuplicatePair] = []
        seen_file_pairs: set[tuple[str, str]] = set()
        n_topics = len(topics)

        for i in range(n_topics):
            t1 = topics[i]
            nk1 = str(t1.get("node_key") or "")
            fp1 = normalize_path(str(t1.get("file_path") or ""))
            txt1 = topic_lex_texts[i]
            vec1 = vectors.get(nk1)
            norm1 = norms.get(nk1, 0.0)

            for j in range(i + 1, n_topics):
                t2 = topics[j]
                nk2 = str(t2.get("node_key") or "")
                fp2 = normalize_path(str(t2.get("file_path") or ""))
                if fp1 and fp2 and fp1 == fp2:
                    continue

                fpair = (min(fp1, fp2), max(fp1, fp2))
                if fp1 and fp2 and fpair in seen_file_pairs:
                    continue

                txt2 = topic_lex_texts[j]
                vec2 = vectors.get(nk2)
                norm2 = norms.get(nk2, 0.0)

                sem_score: float | None = None
                if vec1 is not None and vec2 is not None and len(vec1) == len(vec2) and norm1 > 0.0 and norm2 > 0.0:
                    dot = math.fsum(a * b for a, b in zip(vec1, vec2))
                    sem_score = round(max(-1.0, min(1.0, dot / (norm1 * norm2))), 4)

                if effective_mode == "semantic" and sem_score is not None:
                    if sem_score < eff_threshold:
                        continue
                    lex_score = compute_text_similarity(txt1, txt2)
                    primary_sim = sem_score
                else:
                    if not _passes_lexical_upper_bound(txt1, txt2, eff_threshold):
                        continue
                    lex_score = compute_text_similarity(txt1, txt2)
                    if lex_score < eff_threshold:
                        continue
                    primary_sim = lex_score

                if fp1 and fp2:
                    seen_file_pairs.add(fpair)

                title1 = str(t1.get("title") or fp1 or nk1)
                title2 = str(t2.get("title") or fp2 or nk2)
                pairs.append(
                    DuplicatePair(
                        topic_a=nk1,
                        topic_b=nk2,
                        title_a=title1,
                        title_b=title2,
                        file_path_a=fp1,
                        file_path_b=fp2,
                        semantic_score=sem_score,
                        lexical_score=lex_score,
                        similarity=primary_sim,
                        merge_suggestion={
                            "canonical_topic": fp1,
                            "deprecated_topics": [fp2] if fp2 else [],
                            "redirect": True,
                        },
                    )
                )

    pairs.sort(key=lambda p: (-p.similarity, -p.lexical_score, p.file_path_a, p.file_path_b))
    if fallback_used:
        msg = f"{_FALLBACK_LOG_MSG}. Found {len(pairs)} duplicate pair(s) via lexical similarity."
    else:
        msg = f"Found {len(pairs)} duplicate pair(s) using {effective_mode} similarity (threshold={eff_threshold:.2f})."

    return DuplicatesResult(
        duplicates=pairs,
        count=len(pairs),
        mode=effective_mode,
        threshold=eff_threshold,
        fallback_used=fallback_used,
        message=msg,
    )


def suggest_placement_semantic(
    store_or_db_path: GraphStore | Path | str,
    new_topic: Path | str,
    repo_path: Path | str | None = None,
    config: EmbeddingsConfig | Path | str | dict[str, Any] | None = None,
    *,
    top_k: int = 2,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Run V1 placement compatibility/lexical scoring and blend with semantic vector similarity."""
    cfg = _coerce_config(config, base_url=base_url)
    repo_root = _infer_repo_root(store_or_db_path, repo_path)

    with _resolve_store(store_or_db_path) as store:
        # Ask V1 for all compatible maps so low-lexical / high-semantic maps are still discovered.
        v1_full = suggest_placement(
            store,
            new_topic,
            repo_path=repo_root,
            top_k=100,
        )
        result = v1_full.to_dict()

        if v1_full.status in ("invalid_xml", "needs_clarification", "blocked_duplicate"):
            result.update(
                {
                    "mode": "lexical",
                    "fallback_used": False,
                    "lexical_score": 0.0,
                    "semantic_score": 0.0,
                    "combined_score": 0.0,
                }
            )
            return result

        # Resolve raw topic XML text for embedding the new topic
        if repo_root is not None:
            topic_disk = _resolve_repo_input_path(repo_root, new_topic)
        else:
            topic_disk = Path(new_topic)

        new_topic_text = ""
        try:
            new_topic_text = topic_disk.read_text(encoding="utf-8")
        except OSError:
            new_topic_text = str(new_topic)

        with httpx.Client(timeout=float(cfg.timeout)) as client:
            new_vec = embed_topic(new_topic_text, config=cfg, client=client)

            if new_vec is None:
                # Graceful fallback to V1 lexical suggestions
                sliced = result.get("suggestions", [])[: max(0, top_k)]
                for sugg in sliced:
                    lex = round(float(sugg.get("confidence") or 0.0), 4)
                    sugg["lexical_score"] = lex
                    sugg["semantic_score"] = 0.0
                    sugg["combined_score"] = lex
                result["suggestions"] = sliced
                top_lex = sliced[0]["lexical_score"] if sliced else 0.0
                result.update(
                    {
                        "mode": "lexical",
                        "fallback_used": True,
                        "lexical_score": top_lex,
                        "semantic_score": 0.0,
                        "combined_score": top_lex,
                    }
                )
                return result

            stored = _load_stored_embeddings(store._conn, model=cfg.model)
            if not stored:
                stored = _load_stored_embeddings(store._conn, model=None)
            vectors: dict[str, list[float]] = {k: v[0] for k, v in stored.items()}

            all_maps_by_key = {str(m.get("node_key") or ""): m for m in store.get_maps()}
            product = v1_full.product
            version = v1_full.version
            provider_failed = False
            any_semantic_hit = False

            enriched_suggestions: list[dict[str, Any]] = []
            for sugg in result.get("suggestions", []):
                lex_score = round(float(sugg.get("confidence") or 0.0), 4)
                map_key = str(sugg.get("map_node_key") or "")
                map_row = all_maps_by_key.get(map_key)

                best_sem = 0.0
                best_sem_entry = None
                best_sem_title = ""

                if map_row is not None:
                    entries = _build_map_entries(store, map_row, repo_root)
                    for entry in entries:
                        rec = _resolve_topic_record(store, entry.file_path, product, version)
                        if rec is None:
                            continue
                        rec_key = str(rec.get("node_key") or "")
                        if not rec_key:
                            continue

                        cand_vec = vectors.get(rec_key)
                        if cand_vec is None and not provider_failed:
                            cand_text = _read_topic_text_for_embedding(rec, repo_root)
                            if cand_text.strip():
                                cand_vec = embed_topic(cand_text, config=cfg, client=client)
                                if cand_vec is not None:
                                    vectors[rec_key] = cand_vec
                                    _upsert_embedding(store._conn, rec_key, cand_vec, cfg.model)
                                else:
                                    provider_failed = True

                        if cand_vec is not None:
                            any_semantic_hit = True
                            sim = max(0.0, min(1.0, cosine_similarity(new_vec, cand_vec)))
                            if sim > best_sem:
                                best_sem = sim
                                best_sem_entry = entry
                                best_sem_title = str(rec.get("title") or entry.navtitle or entry.file_path)

                sem_score = round(best_sem, 4)
                combined_score = round(0.5 * lex_score + 0.5 * sem_score, 4)

                updated = dict(sugg)
                updated["lexical_score"] = lex_score
                updated["semantic_score"] = sem_score
                updated["combined_score"] = combined_score
                updated["confidence"] = combined_score

                if lex_score == 0.0 and best_sem_entry is not None:
                    updated["insert_after_file"] = best_sem_entry.file_path
                    updated["insert_after_title"] = best_sem_title
                    updated["insert_position_index"] = best_sem_entry.position_index + 1
                    updated["chapter_title"] = best_sem_entry.chapter_title
                    updated["reason"] = (
                        f"{updated.get('reason', '')}; semantic neighbor: '{best_sem_title}' "
                        f"(cosine={sem_score:.2f})"
                    ).strip("; ")

                enriched_suggestions.append(updated)

        if provider_failed and not any_semantic_hit and enriched_suggestions:
            sliced = enriched_suggestions[: max(0, top_k)]
            for s in sliced:
                s["semantic_score"] = 0.0
                s["combined_score"] = s["lexical_score"]
                s["confidence"] = s["lexical_score"]
            result["suggestions"] = sliced
            top_lex = sliced[0]["lexical_score"] if sliced else 0.0
            result.update(
                {
                    "mode": "lexical",
                    "fallback_used": True,
                    "lexical_score": top_lex,
                    "semantic_score": 0.0,
                    "combined_score": top_lex,
                }
            )
            return result

        enriched_suggestions.sort(
            key=lambda s: (
                -float(s.get("combined_score") or 0.0),
                -float(s.get("semantic_score") or 0.0),
                -float(s.get("lexical_score") or 0.0),
                str(s.get("map_file_path") or ""),
            )
        )
        sliced = enriched_suggestions[: max(0, top_k)]
        result["suggestions"] = sliced

        top_lex = sliced[0]["lexical_score"] if sliced else 0.0
        top_sem = sliced[0]["semantic_score"] if sliced else 0.0
        top_comb = sliced[0]["combined_score"] if sliced else 0.0
        result.update(
            {
                "mode": "semantic",
                "fallback_used": False,
                "lexical_score": top_lex,
                "semantic_score": top_sem,
                "combined_score": top_comb,
            }
        )
        return result
