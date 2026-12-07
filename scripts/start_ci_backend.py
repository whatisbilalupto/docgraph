"""Index examples/nimbusx-demo if needed and launch FastAPI backend for Playwright E2E."""

from __future__ import annotations

import os
from pathlib import Path

from docgraph.graph import GraphStore
from docgraph.indexer import index_repo
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = Path(os.environ.get("DOCGRAPH_REPO") or (ROOT / "examples" / "nimbusx-demo")).resolve()
DEFAULT_DB = Path(os.environ.get("DOCGRAPH_DB") or (DEFAULT_REPO / ".docgraph" / "docgraph.db")).resolve()


def main() -> None:
    os.environ["DOCGRAPH_REPO"] = str(DEFAULT_REPO)
    os.environ["DOCGRAPH_DB"] = str(DEFAULT_DB)
    os.environ.setdefault("DOCGRAPH_REPOS_CONFIG", str((ROOT / "examples" / "federation-demo" / "repos.yaml").resolve()))
    os.environ.setdefault("DITA_OT_MOCK", "true")

    needs_index = not DEFAULT_DB.is_file()
    if not needs_index:
        with GraphStore(DEFAULT_DB) as store:
            needs_index = len(store.get_topics()) == 0

    if needs_index and DEFAULT_REPO.is_dir():
        summary = index_repo(DEFAULT_REPO, db_path=DEFAULT_DB)
        print(f"Indexed {DEFAULT_REPO}: topics={summary.topics_count} maps={summary.maps_count}", flush=True)

    from docgraph.api.main import app

    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
