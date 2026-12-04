"""DocGraph CLI entrypoint."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from typing import Optional

import typer

from docgraph import __version__
from docgraph.editor import apply_change
from docgraph.graph import GraphStore
from docgraph.impact import analyze_impact
from docgraph.indexer import index_repo
from docgraph.intent import ChangeIntent, IntentValidationError, parse_change_yaml, parse_jira_ticket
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


@app.command()
def intent(
    change_file: Path = typer.Argument(
        ...,
        help="Path to a change specification YAML file or Jira ticket JSON/YAML file.",
    ),
    jira: bool = typer.Option(
        False,
        "--jira",
        help="Parse the input file as a Jira ticket payload.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the parsed ChangeIntent or validation error as JSON.",
    ),
) -> None:
    """Parse and validate a change specification YAML or Jira ticket."""
    try:
        if jira or change_file.suffix.lower() == ".json":
            parsed_intent = parse_jira_ticket(change_file)
        else:
            parsed_intent = parse_change_yaml(change_file)
    except IntentValidationError as exc:
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "valid": False,
                        "error": exc.message,
                        "code": exc.code,
                        "questions": exc.questions,
                    },
                    indent=2,
                )
            )
        else:
            typer.echo(f"Validation error [{exc.code}]: {exc.message}")
            if exc.questions:
                typer.echo("Clarifying questions:")
                for idx, question in enumerate(exc.questions, start=1):
                    typer.echo(f"  {idx}. {question}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(parsed_intent.to_dict(), indent=2))
        return

    typer.echo(
        f"Intent [{parsed_intent.change_id}] type={parsed_intent.type.value} "
        f"product={parsed_intent.product!r} version={parsed_intent.version!r} "
        f"action_mode={parsed_intent.action_mode}"
    )
    if parsed_intent.replacement_version:
        typer.echo(f"  replacement_version: {parsed_intent.replacement_version}")
    if parsed_intent.replacement_topic:
        typer.echo(f"  replacement_topic: {parsed_intent.replacement_topic}")
    if parsed_intent.eol_date:
        typer.echo(f"  eol_date: {parsed_intent.eol_date}")
    if parsed_intent.old_command or parsed_intent.new_command:
        typer.echo(
            f"  command: {parsed_intent.old_command!r} -> {parsed_intent.new_command!r}"
        )
    if parsed_intent.old_term or parsed_intent.new_term:
        typer.echo(f"  term: {parsed_intent.old_term!r} -> {parsed_intent.new_term!r}")
    if parsed_intent.new_product:
        typer.echo(f"  new_product: {parsed_intent.new_product!r}")
    typer.echo(f"  exclude_changelogs: {parsed_intent.exclude_changelogs}")


def _load_intent_or_exit(
    change_file: Path,
    *,
    jira: bool,
    json_output: bool,
) -> ChangeIntent:
    """Parse a change YAML or Jira ticket file, or print structured error and exit."""
    try:
        if jira or change_file.suffix.lower() == ".json":
            return parse_jira_ticket(change_file)
        return parse_change_yaml(change_file)
    except IntentValidationError as exc:
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "valid": False,
                        "error": exc.message,
                        "code": exc.code,
                        "questions": exc.questions,
                    },
                    indent=2,
                )
            )
        else:
            typer.echo(f"Validation error [{exc.code}]: {exc.message}")
            if exc.questions:
                typer.echo("Clarifying questions:")
                for idx, question in enumerate(exc.questions, start=1):
                    typer.echo(f"  {idx}. {question}")
        raise typer.Exit(code=1) from exc


def _resolve_db_path(repo: Path, db: Optional[Path]) -> Path:
    """Resolve the GraphStore SQLite path for a repository."""
    if db is not None:
        return db
    repo_db = repo / ".docgraph" / "docgraph.db"
    cwd_db = Path(".docgraph") / "docgraph.db"
    return repo_db if repo_db.exists() else cwd_db


@app.command()
def impact(
    change: Path = typer.Option(
        ...,
        "--change",
        "-c",
        help="Path to a change specification YAML or Jira ticket JSON/YAML file.",
    ),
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
    output: Optional[Path] = typer.Option(
        None,
        "--output",
        "-o",
        help="Optional path to write the impact report JSON.",
    ),
    jira: bool = typer.Option(
        False,
        "--jira",
        help="Parse the change file as a Jira ticket payload.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the full impact report as JSON to stdout.",
    ),
) -> None:
    """Analyze documentation impact for a change specification against the graph."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    parsed_intent = _load_intent_or_exit(change, jira=jira, json_output=json_output)
    db_path = _resolve_db_path(repo, db)

    if not db_path.exists():
        typer.echo(f"Error: Graph database not found at '{db_path}'. Run 'docgraph index' first.")
        raise typer.Exit(code=1)

    with GraphStore(db_path) as store:
        report = analyze_impact(store, parsed_intent, repo_path=repo)

    report_json = report.to_json()
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report_json, encoding="utf-8")

    if json_output:
        typer.echo(report_json)
        return

    typer.echo(
        f"Impact [{report.change_id}] type={report.change_type} "
        f"product={report.product!r} version={report.version!r} "
        f"total_impacted={report.total_impacted}"
    )
    typer.echo(
        f"Summary: auto-fixable={report.summary.get('auto-fixable', 0)} "
        f"needs-review={report.summary.get('needs-review', 0)} "
        f"keep-as-is={report.summary.get('keep-as-is', 0)} "
        f"needs-screenshot={report.summary.get('needs-screenshot', 0)} "
        f"excluded={len(report.excluded_topics)} "
        f"key_expansions={len(report.key_expansions)} "
        f"impacted_keydefs={len(report.impacted_keydefs)}"
    )
    for item in report.impacted_topics:
        flags: list[str] = []
        if item.is_shared:
            flags.append("shared")
        if item.deprecate:
            flags.append("deprecate")
        if item.conref_flagged:
            flags.append("conref")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        typer.echo(
            f"  - {item.file_path} ({item.classification.value}, action={item.action}, "
            f"via={item.via}, hop={item.hop_distance}){flag_str}"
        )
    if output is not None:
        typer.echo(f"Wrote impact report to {output}")


@app.command()
def apply(
    change: Path = typer.Option(
        ...,
        "--change",
        "-c",
        help="Path to a change specification YAML or Jira ticket JSON/YAML file.",
    ),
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
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Preview changes without modifying files or git.",
    ),
    no_pr: bool = typer.Option(
        False,
        "--no-pr",
        help="Apply file edits without creating git branches or commits.",
    ),
    approve_conrefs: bool = typer.Option(
        False,
        "--approve-conrefs",
        help="Allow fixing flagged conref source topics once (consumers are never edited).",
    ),
    jira: bool = typer.Option(
        False,
        "--jira",
        help="Parse the change file as a Jira ticket payload.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the apply result as JSON to stdout.",
    ),
) -> None:
    """Apply a validated documentation change safely to a DITA repository."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    parsed_intent = _load_intent_or_exit(change, jira=jira, json_output=json_output)
    target_db = db if db is not None else (repo / ".docgraph" / "docgraph.db")

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    try:
        if target_db.exists():
            effective_db = target_db
        elif dry_run:
            temp_dir = tempfile.TemporaryDirectory()
            effective_db = Path(temp_dir.name) / "docgraph.db"
            index_repo(repo_path=repo, db_path=effective_db)
        else:
            effective_db = target_db
            index_repo(repo_path=repo, db_path=effective_db)

        with GraphStore(effective_db) as store:
            report = analyze_impact(store, parsed_intent, repo_path=repo)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    try:
        result = apply_change(
            repo_path=repo,
            intent=parsed_intent,
            report=report,
            dry_run=dry_run,
            create_pr=not no_pr,
            approve_conref_sources=approve_conrefs,
        )
    except NotImplementedError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(result.to_json())
        return

    mode_label = "DRY-RUN" if result.dry_run else "APPLIED"
    typer.echo(
        f"Apply [{result.change_id}] ({mode_label}) type={result.change_type} "
        f"deprecated={result.counts.get('deprecated', 0)} "
        f"xrefs_fixed={result.counts.get('xrefs_fixed', 0)} "
        f"keydefs_fixed={result.counts.get('keydefs_fixed', 0)} "
        f"occurrences_fixed={result.counts.get('occurrences_fixed', 0)} "
        f"conref_sources_fixed={result.counts.get('conref_sources_fixed', 0)} "
        f"conrefs_flagged={result.counts.get('conrefs_flagged', 0)} "
        f"maps_cleaned={result.counts.get('maps_cleaned', 0)} "
        f"kept_as_is={result.counts.get('kept_as_is', 0)} "
        f"needs_screenshot={result.counts.get('needs_screenshot', 0)} "
        f"total_files_changed={result.counts.get('total_files_changed', 0)}"
    )
    if result.archive_map:
        typer.echo(f"Archive map: {result.archive_map}")
    if result.report_path:
        typer.echo(f"Report: {result.report_path}")
    for pr in result.prs:
        sha_info = f" ({pr.commit_sha[:8]})" if pr.commit_sha else ""
        typer.echo(
            f"PR batch {pr.part}/{pr.total_parts}: {pr.branch_name} <- {pr.base_branch} "
            f"[{len(pr.files)} files]{sha_info}"
        )


if __name__ == "__main__":
    app()
