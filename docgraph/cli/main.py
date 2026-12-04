"""DocGraph CLI entrypoint."""

import typer

from docgraph import __version__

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


if __name__ == "__main__":
    app()
