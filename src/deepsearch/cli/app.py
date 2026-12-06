"""The ``deepsearch`` command-line entry point."""

from typing import Annotated

import typer

from deepsearch import __version__
from deepsearch.core.config import ConfigError, load_settings
from deepsearch.models.registry import ModelError, get_model
from deepsearch.models.sentence_transformer import download_model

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


models_app = typer.Typer(
    help="Embedding models: download once, then indexing and search work offline.",
    no_args_is_help=True,
)
app.add_typer(models_app, name="models")


@models_app.command("download")
def models_download(
    name: Annotated[
        str | None,
        typer.Argument(help="Model to download. Default: the one in the configuration."),
    ] = None,
) -> None:
    """Download an embedding model, at the version pinned in the model registry."""
    try:
        spec = get_model(name or load_settings().models.embedder)
        license_note = "" if spec.commercial_use else ", non-commercial use only"
        typer.echo(
            f"Downloading {spec.name} (version {spec.revision[:7]}, "
            f"license {spec.license}{license_note})..."
        )
        download_model(spec)
    except (ConfigError, ModelError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Ready: {spec.name}. Indexing and search will load it from the local cache.")
