"""Typer command-line entry point for the M0 workflow."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from roadguard import __version__
from roadguard.config import load_config
from roadguard.errors import RoadGuardError
from roadguard.pipeline import acquire, probe_data

app = typer.Typer(
    name="roadguard",
    help="Auditable quality gates for road network version updates.",
    no_args_is_help=True,
    invoke_without_command=True,
    add_completion=False,
)


@app.callback()
def main(
    version: Annotated[bool, typer.Option("--version", help="Show the package version.")] = False,
) -> None:
    if version:
        typer.echo(__version__)
        raise typer.Exit()


@app.command("probe-data")
def probe_data_command(
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    out: Annotated[Path, typer.Option("--out", help="Output probe JSON path.")] = Path(
        "reports/m0/probe.json"
    ),
) -> None:
    """Probe candidate areas through read-only ohsome aggregations."""
    try:
        report = probe_data(load_config(config), out)
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(f"wrote {out} ({len(report['areas'])} areas)")


@app.command("acquire")
def acquire_command(
    area: Annotated[str, typer.Option("--area", help="Configured area id.")],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    out_dir: Annotated[Path, typer.Option("--out-dir", help="New immutable run directory.")] = Path(
        ".roadguard/runs/m0"
    ),
) -> None:
    """Acquire FullHistory data and materialize the frozen snapshots."""
    try:
        manifest = acquire(load_config(config), area, out_dir)
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(
        f"wrote {out_dir} ({manifest['snapshots']['baseline']['feature_count']} baseline, "
        f"{manifest['snapshots']['candidate']['feature_count']} candidate features)"
    )
