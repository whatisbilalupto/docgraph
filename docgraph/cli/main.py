"""DocGraph CLI entrypoint."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Optional

import typer

from docgraph import __version__
from docgraph.indexer import index_repo
from docgraph.parser import ParsedMap, ParsedTopic, safe_parse_dita_file

app = typer.Typer(
    name="docgraph",
    help="DocGraph DITA Knowledge Graph CLI",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """DocGraph DITA Knowledge Graph CLI."""


@app.command()
def version() -> None:
    """Print the current DocGraph version."""
    typer.echo(f"docgraph {__version__}")


@app.command()
def parse(
    file: Path = typer.Argument(..., help="Path to a DITA topic (.dita) or map (.ditamap) file."),
    root_dir: Optional[Path] = typer.Option(
        None,
        "--root-dir",
        "-r",
        help="Optional root directory for normalizing file_path.",
    ),
    summary: bool = typer.Option(
        False,
        "--summary",
        help="Print a concise human-readable summary instead of full JSON.",
    ),
) -> None:
    """Parse a DITA topic or map file and print extracted metadata and links."""
    parsed, error_info = safe_parse_dita_file(file, root_dir=root_dir)
    if error_info is not None or parsed is None:
        msg = error_info.error if error_info is not None else "Unknown parse error"
        target = error_info.file_path if error_info is not None else str(file)
        typer.echo(f"Failed to parse '{target}': {msg}")
        raise typer.Exit(code=1)

    if summary:
        if isinstance(parsed, ParsedTopic):
            typer.echo(
                f"Topic [{parsed.topic_type}] id={parsed.id!r} title={parsed.title!r} "
                f"product={parsed.product!r} version={parsed.version!r} "
                f"audience={parsed.audience!r} status={parsed.status!r} "
                f"xrefs={len(parsed.xrefs)} conrefs={len(parsed.conrefs)} keyrefs={len(parsed.keyrefs)}"
            )
        elif isinstance(parsed, ParsedMap):
            typer.echo(
                f"Map [{parsed.map_type}] id={parsed.id!r} title={parsed.title!r} "
                f"product={parsed.product!r} version={parsed.version!r} "
                f"topicrefs={len(parsed.topicrefs)} keydefs={len(parsed.keydefs)}"
            )
        return

    typer.echo(json.dumps(asdict(parsed), indent=2))


@app.command()
def index(
    repo: Path = typer.Option(
        Path("."),
        "--repo",
        "-r",
        help="Path to the DITA repository directory.",
    ),
    db: Optional[Path] = typer.Option(
        None,
        "--db",
        help="Optional path to the SQLite graph database.",
    ),
    full: bool = typer.Option(
        False,
        "--full",
        help="Force a full re-index instead of incremental.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the indexing result as JSON.",
    ),
) -> None:
    """Index a DITA repository into the SQLite knowledge graph."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    result = index_repo(repo_path=repo, db_path=db, full=full)

    if json_output:
        typer.echo(json.dumps(asdict(result), indent=2))
        return

    typer.echo(
        f"Indexed ({result.mode}) repo={result.repo_path} db={result.db_path} "
        f"in {result.duration_ms:.2f}ms"
    )
    typer.echo(
        f"Files: scanned={result.files_scanned} parsed={len(result.files_parsed)} "
        f"changed={len(result.changed_files)} neighbors={len(result.neighbor_files)} "
        f"deleted={len(result.deleted_files)} skipped={len(result.skipped_files)}"
    )
    typer.echo(
        f"Graph: topics={result.topics_count} maps={result.maps_count} edges={result.edges_count}"
    )

    for err in result.errors:
        typer.echo(f"WARNING: Skipped '{err.file_path}': {err.error}")


if __name__ == "__main__":
    app()
