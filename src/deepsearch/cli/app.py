"""The ``deepsearch`` command-line entry point."""

from typing import Annotated

import typer

from deepsearch import __version__

app = typer.Typer(
    name="deepsearch",
    help="Local, bilingual (Hebrew + English) file search by content and meaning.",
    no_args_is_help=True,
    add_completion=False,
)


def _print_version(value: bool) -> None:
    """Eager ``--version`` callback: print and stop before any command runs."""
    if value:
        typer.echo(f"deepsearch {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """DeepSearch command-line interface."""
