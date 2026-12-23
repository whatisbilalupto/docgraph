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
from docgraph.graph import GraphStore, migrate_v1_to_v2
from docgraph.impact import analyze_impact
from docgraph.indexer import index_repo
from docgraph.intent import ChangeIntent, IntentValidationError, parse_change_yaml, parse_jira_ticket
from docgraph.mcp import get_topic_graph, serve_stdio
from docgraph.parser import ParsedMap, ParsedTopic, safe_parse_dita_file
from docgraph.parser.dita_parser import normalize_file_path
from docgraph.placement import (
    ApprovalRequiredError,
    find_orphans,
    insert_topicref,
    suggest_placement,
)
from docgraph.refactor import (
    InvalidSplitPlanError,
    MergeBlockedError,
    merge_topics,
    split_topic,
)
from docgraph.semantic import (
    find_semantic_duplicates,
    load_embeddings_config,
    reindex_embeddings,
)
from docgraph.validator import ConcurrentEditError, validate_repo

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
    approve: bool = typer.Option(
        True,
        "--approve/--no-approve",
        help="Human approval confirmation for applying changes.",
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

    if not approve:
        msg = "Human approval required before applying changes."
        if json_output:
            typer.echo(json.dumps({"approved": False, "error": msg}, indent=2))
        else:
            typer.echo(f"Error: {msg}")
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
    except (NotImplementedError, ConcurrentEditError) as exc:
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


@app.command()
def orphans(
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
    include_archived: bool = typer.Option(
        True,
        "--include-archived/--exclude-archived",
        help="Whether to treat topics referenced only by archive-*.ditamap as non-orphans.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print orphan topics as JSON to stdout.",
    ),
) -> None:
    """List DITA topics in the graph not included by any map."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    db_path = _resolve_db_path(repo, db)
    if not db_path.exists():
        typer.echo(f"Error: Graph database not found at '{db_path}'. Run 'docgraph index' first.")
        raise typer.Exit(code=1)

    with GraphStore(db_path) as store:
        orphan_list = find_orphans(store, include_archived_maps=include_archived)

    if json_output:
        payload = {
            "total": len(orphan_list),
            "orphans": [item.model_dump(mode="json") for item in orphan_list],
        }
        typer.echo(json.dumps(payload, indent=2))
        return

    typer.echo(f"Orphan topics: {len(orphan_list)}")
    for item in orphan_list:
        typer.echo(
            f"  - {item.file_path} (id={item.id!r}, title={item.title!r}, "
            f"product={item.product!r}, version={item.version!r}, audience={item.audience!r})"
        )


@app.command()
def placement(
    new_topic: Path = typer.Option(
        ...,
        "--new-topic",
        "-t",
        help="Path to the new DITA topic file to place.",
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
    insert: bool = typer.Option(
        False,
        "--insert",
        help="Insert a <topicref> into the selected map (requires --approve).",
    ),
    map_file: Optional[Path] = typer.Option(
        None,
        "--map",
        "-m",
        help="Target DITA map path for --insert (defaults to top suggestion).",
    ),
    after: Optional[str] = typer.Option(
        None,
        "--after",
        help="Insert after this topic href in the target map (defaults to top suggestion).",
    ),
    approve: bool = typer.Option(
        False,
        "--approve",
        help="Explicit human approval required to modify a DITA map with --insert.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the placement proposal (and insert result) as JSON to stdout.",
    ),
) -> None:
    """Suggest map placement for a new DITA topic, block duplicates, or insert with approval."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    db_path = _resolve_db_path(repo, db)
    if not db_path.exists():
        typer.echo(f"Error: Graph database not found at '{db_path}'. Run 'docgraph index' first.")
        raise typer.Exit(code=1)

    with GraphStore(db_path) as store:
        proposal = suggest_placement(store, new_topic, repo_path=repo)

    if proposal.status == "invalid_xml":
        if json_output:
            typer.echo(proposal.to_json())
        else:
            typer.echo(f"Error [invalid_xml]: {proposal.message}")
        raise typer.Exit(code=1)

    if proposal.status == "needs_clarification":
        if json_output:
            typer.echo(proposal.to_json())
        else:
            typer.echo(f"Clarification needed for '{proposal.new_topic_path}':")
            for idx, q in enumerate(proposal.questions, start=1):
                typer.echo(f"  {idx}. {q}")
        raise typer.Exit(code=1)

    if proposal.status == "blocked_duplicate":
        if json_output:
            typer.echo(proposal.to_json())
        else:
            typer.echo(f"BLOCKED (duplicate detected): {proposal.message}")
            for match in proposal.duplicate_matches:
                typer.echo(
                    f"  - {match.file_path} (title={match.title!r}, "
                    f"similarity={match.similarity:.2f})"
                )
                typer.echo(f"    Suggested xref:   {match.suggested_xref}")
                typer.echo(f"    Suggested conref: {match.suggested_conref}")
        raise typer.Exit(code=1)

    if not insert:
        if json_output:
            typer.echo(proposal.to_json())
            return

        typer.echo(
            f"Placement proposal for '{proposal.new_topic_path}' "
            f"(product={proposal.product!r}, version={proposal.version!r}, "
            f"audience={proposal.audience!r}):"
        )
        if not proposal.suggestions:
            typer.echo("  No compatible DITA maps found.")
            return
        for idx, sugg in enumerate(proposal.suggestions, start=1):
            typer.echo(
                f"  {idx}. {sugg.map_file_path} (title={sugg.map_title!r}, "
                f"score={sugg.score:.2f}, confidence={sugg.confidence:.2f})"
            )
            typer.echo(
                f"     insert_after={sugg.insert_after_file!r} "
                f"chapter={sugg.chapter_title!r} "
                f"shared={sugg.shared_entities}"
            )
        return

    if not approve:
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "proposal": proposal.to_dict(),
                        "approved": False,
                        "inserted": False,
                        "error": "Human approval required (--approve) before inserting topicref into map.",
                    },
                    indent=2,
                )
            )
        else:
            typer.echo("Human approval required (--approve) before inserting topicref into map.")
        raise typer.Exit(code=1)

    target_map: Path | str
    after_href: str | None = after
    if map_file is not None:
        target_map = map_file
        if after_href is None:
            repo_root = repo.resolve()
            map_path_obj = Path(map_file)
            if map_path_obj.is_absolute():
                resolved_map = map_path_obj.resolve()
            elif (repo_root / map_path_obj).exists():
                resolved_map = (repo_root / map_path_obj).resolve()
            else:
                resolved_map = map_path_obj.resolve()
            norm_target = normalize_file_path(resolved_map, root_dir=repo_root)
            for sugg in proposal.suggestions:
                if sugg.map_file_path == norm_target and sugg.insert_after_file:
                    after_href = sugg.insert_after_file
                    break
    elif proposal.suggestions:
        target_map = proposal.suggestions[0].map_file_path
        if after_href is None and proposal.suggestions[0].insert_after_file:
            after_href = proposal.suggestions[0].insert_after_file
    else:
        typer.echo("Error: No target map specified (--map) and no compatible map suggestions found.")
        raise typer.Exit(code=1)

    try:
        insert_res = insert_topicref(
            repo_path=repo,
            new_topic_path=new_topic,
            map_path=target_map,
            insert_after=after_href,
            approved=approve,
        )
    except (ApprovalRequiredError, FileNotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(
            json.dumps(
                {
                    "proposal": proposal.to_dict(),
                    "insert_result": insert_res.model_dump(mode="json"),
                },
                indent=2,
            )
        )
        return

    status_label = "Inserted" if insert_res.inserted else "Skipped"
    typer.echo(f"{status_label}: {insert_res.message}")


@app.command()
def validate(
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
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the validation report as JSON to stdout.",
    ),
) -> None:
    """Validate DITA XML well-formedness, xrefs, active maps, keyrefs, and conrefs."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    if db is not None:
        if not db.exists():
            typer.echo(f"Error: Graph database not found at '{db}'.")
            raise typer.Exit(code=1)
        with GraphStore(db) as store:
            report = validate_repo(repo_path=repo, store=store)
    else:
        repo_db = repo / ".docgraph" / "docgraph.db"
        if repo_db.exists():
            with GraphStore(repo_db) as store:
                report = validate_repo(repo_path=repo, store=store)
        else:
            report = validate_repo(repo_path=repo, store=None)

    if json_output:
        typer.echo(report.to_json())
    else:
        status_label = "VALID" if report.valid else "INVALID"
        typer.echo(
            f"Validation [{status_label}] repo={report.repo_path} "
            f"files_checked={report.files_checked} "
            f"errors={report.summary.get('errors', 0)} "
            f"warnings={report.summary.get('warnings', 0)} "
            f"total_issues={report.summary.get('total', len(report.issues))}"
        )
        for issue in report.issues:
            loc = f"{issue.file_path}:{issue.line}" if issue.line else issue.file_path
            target_info = f" (target={issue.target})" if issue.target else ""
            typer.echo(
                f"  - [{issue.severity.value.upper()}] {issue.code} "
                f"at {loc}{target_info}: {issue.message}"
            )

    if not report.valid:
        raise typer.Exit(code=1)


@app.command()
def graph(
    topic: str = typer.Option(
        ...,
        "--topic",
        "-t",
        help="Topic node_key, DITA topic id, or file_path to traverse.",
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
    hops: int = typer.Option(
        2,
        "--hops",
        help="Maximum traversal depth in hops.",
    ),
    direction: str = typer.Option(
        "both",
        "--direction",
        "-d",
        help="Traversal direction: both, out, or in.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the topic neighborhood graph as JSON to stdout.",
    ),
) -> None:
    """Inspect the knowledge graph neighborhood around a DITA topic or map."""
    try:
        result = get_topic_graph(
            topic_id=topic,
            repo_path=repo,
            db_path=db,
            hops=hops,
            direction=direction,
        )
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(result, indent=2))
        return

    typer.echo(
        f"Graph query={result['query']!r} hops={result['hops']} direction={result['direction']} "
        f"start_keys={len(result['start_keys'])} nodes={len(result['nodes'])} "
        f"edges={len(result['edges'])}"
    )
    for node in result["nodes"]:
        typer.echo(
            f"  [node:{node.get('node_type', 'node')}] {node.get('node_key')} "
            f"(title={node.get('title')!r})"
        )
    for edge in result["edges"]:
        typer.echo(
            f"  [edge:{edge.get('edge_type')}] {edge.get('source')} -> {edge.get('target')}"
        )


@app.command()
def split(
    plan: Path = typer.Option(
        ...,
        "--plan",
        "-p",
        help="Path to the split plan YAML file.",
    ),
    source: Optional[str] = typer.Option(
        None,
        "--source",
        "-s",
        help="Optional source DITA topic path overriding plan.source_topic.",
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
        help="Preview split changes without modifying files or git.",
    ),
    approve: bool = typer.Option(
        False,
        "--approve",
        help="Explicit human approval required when --dry-run is not set.",
    ),
    no_pr: bool = typer.Option(
        False,
        "--no-pr",
        help="Apply file edits without creating git branches or commits.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the split result as JSON to stdout.",
    ),
) -> None:
    """Split a DITA topic into multiple smaller topics using a YAML split plan."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    if not dry_run and not approve:
        msg = "Human approval required (--approve) when --dry-run is not set."
        if json_output:
            typer.echo(json.dumps({"approved": False, "error": msg}, indent=2))
        else:
            typer.echo(f"Error: {msg}")
        raise typer.Exit(code=1)

    resolved_plan = plan if plan.is_file() else (repo / plan if (repo / plan).is_file() else plan)
    try:
        result = split_topic(
            repo_path=repo,
            plan=resolved_plan,
            source_topic=source,
            dry_run=dry_run,
            approved=approve,
            create_pr=not no_pr,
        )
    except (InvalidSplitPlanError, ApprovalRequiredError, FileNotFoundError, ValueError) as exc:
        if json_output:
            typer.echo(json.dumps({"error": str(exc)}, indent=2))
        else:
            typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(result.to_json())
        return

    mode_label = "DRY-RUN" if result.dry_run else "APPLIED"
    typer.echo(
        f"Split [{mode_label}] source={result.source_topic} ({result.original_topic_status}) "
        f"new_topics={len(result.new_topics)} xrefs_rewritten={len(result.xrefs_rewritten)} "
        f"xrefs_flagged={len(result.xrefs_flagged)} conrefs_updated={len(result.conrefs_updated)} "
        f"maps_updated={len(result.maps_updated)}"
    )
    for nt in result.new_topics:
        typer.echo(f"  + {nt.file_path} (id={nt.id}, title={nt.title!r}, elements={nt.elements})")
    if result.report_path:
        typer.echo(f"Report: {result.report_path}")
    for pr in result.prs:
        sha_info = f" ({pr.commit_sha[:8]})" if pr.commit_sha else ""
        typer.echo(
            f"PR batch {pr.part}/{pr.total_parts}: {pr.branch_name} <- {pr.base_branch} "
            f"[{len(pr.files)} files]{sha_info}"
        )


@app.command()
def merge(
    plan: Path = typer.Option(
        ...,
        "--plan",
        "-p",
        help="Path to the merge plan YAML file.",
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
        help="Preview merge changes without modifying files or git.",
    ),
    approve: bool = typer.Option(
        False,
        "--approve",
        help="Explicit human approval required when --dry-run is not set.",
    ),
    no_pr: bool = typer.Option(
        False,
        "--no-pr",
        help="Apply file edits without creating git branches or commits.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the merge result as JSON to stdout.",
    ),
) -> None:
    """Merge deprecated DITA topics into a canonical topic using a YAML merge plan."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    if not dry_run and not approve:
        msg = "Human approval required (--approve) when --dry-run is not set."
        if json_output:
            typer.echo(json.dumps({"approved": False, "error": msg}, indent=2))
        else:
            typer.echo(f"Error: {msg}")
        raise typer.Exit(code=1)

    resolved_plan = plan if plan.is_file() else (repo / plan if (repo / plan).is_file() else plan)
    try:
        result = merge_topics(
            repo_path=repo,
            plan=resolved_plan,
            dry_run=dry_run,
            approved=approve,
            create_pr=not no_pr,
        )
    except MergeBlockedError as exc:
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "blocked": True,
                        "error": str(exc),
                        "missing_conrefs": exc.missing_conrefs,
                    },
                    indent=2,
                )
            )
        else:
            typer.echo(f"BLOCKED: {exc}")
        raise typer.Exit(code=1) from exc
    except (ApprovalRequiredError, FileNotFoundError, ValueError) as exc:
        if json_output:
            typer.echo(json.dumps({"error": str(exc)}, indent=2))
        else:
            typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(result.to_json())
        return

    mode_label = "DRY-RUN" if result.dry_run else "APPLIED"
    typer.echo(
        f"Merge [{mode_label}] canonical={result.canonical_topic} "
        f"deprecated={len(result.deprecated_topics)} xrefs_rewritten={len(result.xrefs_rewritten)} "
        f"conrefs_rewritten={len(result.conrefs_rewritten)} keydefs_rewritten={len(result.keydefs_rewritten)} "
        f"maps_updated={len(result.maps_updated)}"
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


@app.command()
def embed(
    reindex: bool = typer.Option(
        False,
        "--reindex",
        help="Re-index semantic embeddings for all topics in the graph database.",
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
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        help="Optional path to embeddings.yaml configuration.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print embedding indexing result as JSON to stdout.",
    ),
) -> None:
    """Compute or inspect semantic topic embeddings stored in SQLite."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    db_path = _resolve_db_path(repo, db)
    if not db_path.exists():
        typer.echo(f"Error: Graph database not found at '{db_path}'. Run 'docgraph index' first.")
        raise typer.Exit(code=1)

    if reindex:
        result = reindex_embeddings(db_path, repo_path=repo, config=config)
        if json_output:
            typer.echo(result.to_json())
            return
        typer.echo(
            f"Embeddings ({result.provider}/{result.model}): indexed={result.indexed} "
            f"skipped={result.skipped} total={result.total} "
            f"fallback_used={result.fallback_used} in {result.duration_ms:.2f}ms"
        )
        if result.message:
            typer.echo(result.message)
        return

    cfg = load_embeddings_config(config)
    with GraphStore(db_path) as store:
        topics_count = len(store.get_topics())
        row = store._conn.execute("SELECT COUNT(*) FROM topic_embeddings").fetchone()
        emb_count = int(row[0]) if row is not None else 0

    payload = {
        "indexed": emb_count,
        "total": topics_count,
        "provider": cfg.provider,
        "model": cfg.model,
        "threshold": cfg.threshold,
        "base_url": cfg.base_url,
    }
    if json_output:
        typer.echo(json.dumps(payload, indent=2))
        return
    typer.echo(
        f"Embeddings status: stored={emb_count}/{topics_count} "
        f"(provider={cfg.provider}, model={cfg.model}, threshold={cfg.threshold:.2f}). "
        "Pass --reindex to compute embeddings."
    )


@app.command()
def duplicates(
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
    threshold: Optional[float] = typer.Option(
        None,
        "--threshold",
        help="Similarity threshold (0.0..1.0) for flagging duplicates.",
    ),
    semantic: bool = typer.Option(
        True,
        "--semantic/--lexical",
        help="Use semantic embedding similarity (falls back to lexical if unavailable).",
    ),
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        help="Optional path to embeddings.yaml configuration.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print duplicate detection results as JSON to stdout.",
    ),
) -> None:
    """Find near-duplicate topics using semantic embeddings or lexical similarity."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    db_path = _resolve_db_path(repo, db)
    if not db_path.exists():
        typer.echo(f"Error: Graph database not found at '{db_path}'. Run 'docgraph index' first.")
        raise typer.Exit(code=1)

    mode = "semantic" if semantic else "lexical"
    result = find_semantic_duplicates(
        db_path,
        threshold=threshold,
        repo_path=repo,
        config=config,
        mode=mode,
    )

    if json_output:
        typer.echo(result.to_json())
        return

    typer.echo(
        f"Duplicates ({result.mode}, threshold={result.threshold:.2f}, "
        f"fallback_used={result.fallback_used}): {result.count}"
    )
    if result.message:
        typer.echo(result.message)
    for pair in result.duplicates:
        sem_str = f"{pair.semantic_score:.2f}" if pair.semantic_score is not None else "n/a"
        typer.echo(
            f"  - {pair.title_a!r} ({pair.file_path_a}) <-> {pair.title_b!r} ({pair.file_path_b}) "
            f"[semantic={sem_str}, lexical={pair.lexical_score:.2f}]"
        )


@app.command()
def migrate(
    from_version: str = typer.Option(
        "v1",
        "--from",
        help="Source schema version to migrate from (supported: v1).",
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
        help="Preview V2 schema/config migration without modifying SQLite.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print migration report as JSON to stdout.",
    ),
) -> None:
    """Migrate an existing V1 DocGraph SQLite database and repo configs to V2."""
    try:
        result = migrate_v1_to_v2(
            repo_path=repo,
            db_path=db,
            source_version=from_version,
            dry_run=dry_run,
        )
    except (ValueError, FileNotFoundError) as exc:
        if json_output:
            typer.echo(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(result.to_json())
        if not result.ok:
            raise typer.Exit(code=1)
        return

    typer.echo(result.message)
    typer.echo(
        f"V1 row counts: before={result.v1_row_counts_before} after={result.v1_row_counts_after} "
        f"(preserved={result.data_preserved})"
    )
    typer.echo(
        f"V2 tables: created={result.v2_tables_created} existing={result.v2_tables_existing}"
    )
    typer.echo(
        f"V2 triggers: created={result.v2_triggers_created} existing={result.v2_triggers_existing}"
    )
    if result.change_files_checked:
        typer.echo("V1 change*.yaml compatibility:")
        for item in result.change_files_checked:
            status = "OK" if item["valid"] else f"ERROR ({item['error']})"
            typer.echo(f"  - {item['file']}: {status}")
    typer.echo("V2 config files:")
    for cfg_name, info in result.config_status.items():
        loc = info["location"]
        typer.echo(f"  - {cfg_name}: {loc}")

    if not result.ok:
        raise typer.Exit(code=1)


@app.command()
def readiness(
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
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print the readiness report as JSON to stdout.",
    ),
) -> None:
    """Compute the 0-100 AI agent readiness score for a repository."""
    if not repo.exists() or not repo.is_dir():
        typer.echo(f"Error: Repository path does not exist or is not a directory: '{repo}'")
        raise typer.Exit(code=1)

    db_path = _resolve_db_path(repo, db)
    from docgraph.ai_access.readiness import compute_agent_readiness

    report = compute_agent_readiness(repo_path=repo, db_path=db_path, persist=db_path.parent.exists())
    if json_output:
        typer.echo(json.dumps(report, indent=2))
        return

    bd = report.get("breakdown", {})
    typer.echo(
        f"Agent Readiness: {report['overall_score']}/100 "
        f"(topics={report['topics_total']}, in_llms={report['topics_in_llms']}, "
        f"broken_links={report['broken_links']}, stale={report['stale_topics']})"
    )
    typer.echo(
        f"  retrievability={bd.get('retrievability_score', 0)} "
        f"structure={bd.get('structure_score', 0)} "
        f"llms_coverage={bd.get('llms_coverage_score', 0)} "
        f"link_health={bd.get('link_health_score', 0)} "
        f"freshness={bd.get('freshness_score', 0)}"
    )
    for issue in report.get("issues", [])[:15]:
        loc = f" ({issue['file_path']})" if issue.get("file_path") else ""
        typer.echo(f"  - [{issue.get('severity', 'info').upper()}] {issue.get('category', '')}{loc}: {issue.get('message', '')}")


@app.command()
def census(
    repo: Path = typer.Option(
        Path("."),
        "--repo",
        "-r",
        help="Path to the documentation repository.",
    ),
    write: bool = typer.Option(
        False,
        "--write",
        help="Write committable docgraph.json (never stores credentials).",
    ),
    repo_id: Optional[str] = typer.Option(
        None,
        "--repo-id",
        help="Stable repository identifier for docgraph.json.",
    ),
    backend: str = typer.Option(
        "sqlite",
        "--backend",
        help="Default graph backend: 'sqlite' or 'remote'.",
    ),
    link_code_repo: list[str] = typer.Option(
        [],
        "--link-code-repo",
        help="Linked code repository identifier or credential-free URL (repeatable).",
    ),
    code_graph_url: Optional[str] = typer.Option(
        None,
        "--code-graph-url",
        help="Optional external SpannerCG-compatible HTTP endpoint.",
    ),
    code_graph_path: Optional[str] = typer.Option(
        None,
        "--code-graph-path",
        help="Optional repo-relative JSON symbol-to-doc index path.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print census result as JSON to stdout.",
    ),
) -> None:
    """Detect DITA/MD/MDX/OpenAPI files, filter noise/drafts, and optionally write docgraph.json."""
    from docgraph.indexer.census import run_corpus_census

    cg: dict[str, str] = {}
    if code_graph_url:
        cg["url"] = code_graph_url
    if code_graph_path:
        cg["path"] = code_graph_path
    try:
        res = run_corpus_census(
            repo,
            repo_id=repo_id,
            linked_code_repos=list(link_code_repo) or None,
            code_graph=cg or None,
            backend=backend,
            write_config=write,
        )
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(res, indent=2))
        return

    cfg = res["config"]
    typer.echo(
        f"Census for {cfg['repoId']} (backend={cfg['backend']}): "
        f"total={cfg['totalFiles']} skipped_drafts={cfg['skippedDrafts']} counts={cfg['corpusCounts']}"
    )
    if res["written"]:
        typer.echo(f"Wrote {res['config_path']}")


def _run_mcp_installer(
    repo: Path,
    target: str,
    mode: str,
    backend: str,
    remote_url: Optional[str],
    dry_run: bool,
    json_output: bool,
) -> None:
    from docgraph.mcp.installer import configure_mcp_clients

    try:
        res = configure_mcp_clients(
            repo_path=repo,
            targets=target,
            mode=mode,
            backend=backend,
            remote_url=remote_url,
            dry_run=dry_run,
        )
    except ValueError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(res, indent=2))
        return

    action = "Would configure" if dry_run else "Configured"
    typer.echo(f"{action} {', '.join(res['servers'])} ({res['backend']}) for:")
    for name, info in res["targets"].items():
        typer.echo(f"  - {name}: {info['path']}")


@app.command()
def install(
    repo: Path = typer.Option(Path("."), "--repo", "-r", help="Documentation repository path."),
    target: str = typer.Option(
        "all",
        "--target",
        "-t",
        help="Target client(s): all, antigravity, claude, cursor, codex (comma-separated allowed).",
    ),
    mode: str = typer.Option("both", "--mode", help="MCP mode: reader, authoring, or both."),
    backend: str = typer.Option("sqlite", "--backend", help="Graph backend: sqlite or remote."),
    remote_url: Optional[str] = typer.Option(None, "--remote-url", help="Remote graph API URL."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview config changes without writing files."),
    json_output: bool = typer.Option(False, "--json", help="Print result as JSON."),
) -> None:
    """Auto-configure DocGraph Reader & Authoring MCP servers for Antigravity, Claude Code, Cursor, and Codex CLI."""
    _run_mcp_installer(repo, target, mode, backend, remote_url, dry_run, json_output)


@app.command()
def connect(
    repo: Path = typer.Option(Path("."), "--repo", "-r", help="Documentation repository path."),
    target: str = typer.Option(
        "all",
        "--target",
        "-t",
        help="Target client(s): all, antigravity, claude, cursor, codex (comma-separated allowed).",
    ),
    mode: str = typer.Option("both", "--mode", help="MCP mode: reader, authoring, or both."),
    backend: str = typer.Option("sqlite", "--backend", help="Graph backend: sqlite or remote."),
    remote_url: Optional[str] = typer.Option(None, "--remote-url", help="Remote graph API URL."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview config changes without writing files."),
    json_output: bool = typer.Option(False, "--json", help="Print result as JSON."),
) -> None:
    """Alias for `docgraph install`: auto-configure DocGraph MCP servers into AI coding clients."""
    _run_mcp_installer(repo, target, mode, backend, remote_url, dry_run, json_output)


@app.command()
def mcp(
    mode: str = typer.Option(
        "reader",
        "--mode",
        help="MCP server mode: 'reader' (read-only tools) or 'authoring' (includes approval-gated writes).",
    ),
    backend: str = typer.Option(
        "sqlite",
        "--backend",
        help="Graph storage backend: 'sqlite' (default local) or 'remote' (shared HTTP/SQL store).",
    ),
    remote_url: Optional[str] = typer.Option(
        None,
        "--remote-url",
        help="Remote graph gateway URL when --backend remote is selected.",
    ),
) -> None:
    """Start the DocGraph MCP JSON-RPC 2.0 stdio server."""
    import os

    norm_mode = mode.strip().lower()
    if norm_mode not in {"reader", "authoring"}:
        typer.echo(f"Error: Invalid --mode '{mode}'. Expected 'reader' or 'authoring'.")
        raise typer.Exit(code=1)
    norm_backend = backend.strip().lower()
    if norm_backend not in {"sqlite", "remote"}:
        typer.echo(f"Error: Invalid --backend '{backend}'. Expected 'sqlite' or 'remote'.")
        raise typer.Exit(code=1)
    os.environ["DOCGRAPH_BACKEND"] = norm_backend
    if remote_url:
        os.environ["DOCGRAPH_REMOTE_URL"] = remote_url
    serve_stdio(mode=norm_mode)


if __name__ == "__main__":
    app()
