"""Typer command-line entry point for the M0 workflow."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from roadguard import __version__
from roadguard.config import load_config
from roadguard.errors import ContractError, RoadGuardError
from roadguard.normalization import normalize_run
from roadguard.pipeline import acquire, probe_data
from roadguard.storage import get_feature, list_versions, load_normalized, query_features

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


@app.command("normalize")
def normalize_command(
    run_dir: Annotated[Path, typer.Option("--run-dir", help="Immutable M0 acquisition directory.")],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    out_dir: Annotated[
        Path | None, typer.Option("--out-dir", help="New normalized output directory.")
    ] = None,
) -> None:
    """Normalize an immutable M0 run into deterministic GeoParquet files."""
    try:
        report = normalize_run(load_config(config), run_dir, out_dir)
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    versions = report["versions"]
    typer.echo(
        f"wrote {out_dir or run_dir / 'normalized'} "
        f"({versions['baseline']['feature_count']} baseline, "
        f"{versions['candidate']['feature_count']} candidate features)"
    )


def _parse_version(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise ContractError(f"invalid dataset version UUID: {value}") from exc


def _parse_bbox(value: str | None) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    try:
        parts = tuple(float(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise ContractError("bbox must be min_lon,min_lat,max_lon,max_lat") from exc
    if len(parts) != 4 or not (parts[0] < parts[2] and parts[1] < parts[3]):
        raise ContractError("bbox must be min_lon,min_lat,max_lon,max_lat")
    return (parts[0], parts[1], parts[2], parts[3])


@app.command("load")
def load_command(
    normalized_dir: Annotated[
        Path, typer.Option("--normalized-dir", help="M1 normalized output directory.")
    ],
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """Load a normalized run into PostGIS transactionally and idempotently."""
    try:
        result = load_normalized(normalized_dir, database_url)
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("versions")
def versions_command(
    area_id: Annotated[str | None, typer.Option("--area", help="Filter by area id.")] = None,
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """List imported dataset versions and their metrics."""
    try:
        result = list_versions(database_url, area_id)
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("feature")
def feature_command(
    version_id: Annotated[str, typer.Option("--version-id")],
    source_id: Annotated[str, typer.Option("--source-id")],
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """Fetch one feature by stable source id."""
    try:
        result = get_feature(_parse_version(version_id), source_id, database_url)
        if result is None:
            raise RoadGuardError(f"feature not found: {source_id}")
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("features")
def features_command(
    version_id: Annotated[str, typer.Option("--version-id")],
    bbox: Annotated[
        str | None, typer.Option("--bbox", help="min_lon,min_lat,max_lon,max_lat")
    ] = None,
    road_class: Annotated[str | None, typer.Option("--road-class")] = None,
    limit: Annotated[int, typer.Option("--limit", min=1, max=1000)] = 100,
    offset: Annotated[int, typer.Option("--offset", min=0)] = 0,
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """Query features by bbox and road class with deterministic pagination."""
    try:
        result = query_features(
            _parse_version(version_id),
            bbox=_parse_bbox(bbox),
            road_class=road_class,
            limit=limit,
            offset=offset,
            database_url=database_url,
        )
    except (RoadGuardError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=getattr(exc, "exit_code", 2)) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))
