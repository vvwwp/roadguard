"""Typer command-line entry point for the M0 workflow."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from roadguard import __version__
from roadguard.adapters import prepare_geojson_pair
from roadguard.config import load_config
from roadguard.diff import DiffSettings, execute_diff
from roadguard.errors import ContractError, RoadGuardError
from roadguard.faults import FaultSettings, inject_faults
from roadguard.gate import GateSettings, execute_gate, load_disposition_document
from roadguard.graph import GraphSettings, execute_graph_analysis
from roadguard.normalization import normalize_run
from roadguard.orchestration import run_pipeline
from roadguard.pipeline import acquire, probe_data
from roadguard.reporting import (
    benchmark_faults,
    build_review_template,
    evaluate_review_documents,
    export_run_report,
)
from roadguard.storage import get_feature, list_versions, load_normalized, query_features
from roadguard.validation import ValidationSettings, execute_validation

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


@app.command("prepare-geojson")
def prepare_geojson_command(
    baseline: Annotated[
        Path, typer.Option("--baseline", help="Baseline GeoJSON FeatureCollection.")
    ],
    candidate: Annotated[
        Path, typer.Option("--candidate", help="Candidate GeoJSON FeatureCollection.")
    ],
    out_dir: Annotated[
        Path, typer.Option("--out-dir", help="New immutable local input run directory.")
    ],
    area: Annotated[str, typer.Option("--area", help="Configured study-area id.")],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    baseline_at: Annotated[
        str | None,
        typer.Option("--baseline-at", help="ISO-8601 baseline timestamp; defaults to config."),
    ] = None,
    candidate_at: Annotated[
        str | None,
        typer.Option("--candidate-at", help="ISO-8601 candidate timestamp; defaults to config."),
    ] = None,
    input_crs: Annotated[
        str, typer.Option("--input-crs", help="CRS of both input files; defaults to EPSG:4326.")
    ] = "EPSG:4326",
    id_property: Annotated[
        str, typer.Option("--id-property", help="Stable ID property; falls back to Feature.id.")
    ] = "id",
    version_property: Annotated[
        str, typer.Option("--version-property", help="Optional integer source-version property.")
    ] = "version",
    road_class_property: Annotated[
        str, typer.Option("--road-class-property", help="Road-class property mapped to highway.")
    ] = "highway",
    name_property: Annotated[
        str, typer.Option("--name-property", help="Name property mapped to name.")
    ] = "name",
    oneway_property: Annotated[
        str, typer.Option("--oneway-property", help="Oneway property mapped to oneway.")
    ] = "oneway",
    maxspeed_property: Annotated[
        str, typer.Option("--maxspeed-property", help="Speed property mapped to maxspeed.")
    ] = "maxspeed",
    input_license: Annotated[
        str,
        typer.Option(
            "--input-license",
            help="License recorded for local inputs; defaults to user-provided.",
        ),
    ] = "user-provided",
    input_attribution: Annotated[
        str,
        typer.Option(
            "--input-attribution",
            help="Attribution recorded for local inputs.",
        ),
    ] = "See the source data license before redistribution.",
    input_attribution_url: Annotated[
        str,
        typer.Option("--input-attribution-url", help="Attribution URL for local inputs."),
    ] = "",
    input_provider: Annotated[
        str,
        typer.Option("--input-provider", help="Provider recorded for local inputs."),
    ] = "User-provided local GeoJSON",
) -> None:
    """Adapt a local GeoJSON pair into an immutable M0 input run."""
    try:
        manifest = prepare_geojson_pair(
            baseline,
            candidate,
            out_dir,
            config=load_config(config),
            area_id=area,
            baseline_at=baseline_at,
            candidate_at=candidate_at,
            input_crs=input_crs,
            id_property=id_property,
            version_property=version_property,
            road_class_property=road_class_property,
            name_property=name_property,
            oneway_property=oneway_property,
            maxspeed_property=maxspeed_property,
            input_license=input_license,
            input_attribution=input_attribution,
            input_attribution_url=input_attribution_url,
            input_provider=input_provider,
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(
        f"wrote {out_dir} ("
        f"{manifest['snapshots']['baseline']['feature_count']} baseline, "
        f"{manifest['snapshots']['candidate']['feature_count']} candidate features)"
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


@app.command("diff")
def diff_command(
    baseline_version_id: Annotated[str, typer.Option("--baseline-version-id")],
    candidate_version_id: Annotated[str, typer.Option("--candidate-version-id")],
    out_dir: Annotated[Path, typer.Option("--out-dir", help="New M2 diff artifact directory.")],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """Compute, persist, and export a version-to-version road diff."""
    try:
        loaded_config = load_config(config)
        settings = DiffSettings(**loaded_config.diff.model_dump())
        result = execute_diff(
            _parse_version(baseline_version_id),
            _parse_version(candidate_version_id),
            out_dir,
            settings=settings,
            database_url=database_url,
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("validate")
def validate_command(
    baseline_version_id: Annotated[str, typer.Option("--baseline-version-id")],
    candidate_version_id: Annotated[str, typer.Option("--candidate-version-id")],
    out_dir: Annotated[
        Path, typer.Option("--out-dir", help="New M3 validation artifact directory.")
    ],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
    diff_run_id: Annotated[str | None, typer.Option("--diff-run-id")] = None,
) -> None:
    """Run RG001-RG203 against two imported dataset versions."""
    try:
        loaded_config = load_config(config)
        settings = ValidationSettings.from_mapping(loaded_config.validation.model_dump())
        result = execute_validation(
            _parse_version(baseline_version_id),
            _parse_version(candidate_version_id),
            out_dir,
            settings=settings,
            database_url=database_url,
            diff_run_id=None if diff_run_id is None else _parse_version(diff_run_id),
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("analyze-graph")
def analyze_graph_command(
    baseline_version_id: Annotated[str, typer.Option("--baseline-version-id")],
    candidate_version_id: Annotated[str, typer.Option("--candidate-version-id")],
    out_dir: Annotated[
        Path, typer.Option("--out-dir", help="New M4 graph-analysis artifact directory.")
    ],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
    diff_run_id: Annotated[str | None, typer.Option("--diff-run-id")] = None,
) -> None:
    """Build both road graphs and run RG301-RG304 on fixed OD pairs."""
    try:
        loaded_config = load_config(config)
        settings = GraphSettings.from_mapping(loaded_config.graph.model_dump())
        result = execute_graph_analysis(
            _parse_version(baseline_version_id),
            _parse_version(candidate_version_id),
            out_dir,
            settings=settings,
            database_url=database_url,
            diff_run_id=None if diff_run_id is None else _parse_version(diff_run_id),
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("gate")
def gate_command(
    validation_run_id: Annotated[str, typer.Option("--validation-run-id")],
    graph_run_id: Annotated[str, typer.Option("--graph-run-id")],
    out_dir: Annotated[Path, typer.Option("--out-dir", help="New M4 gate artifact directory.")],
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
    dispositions: Annotated[
        Path | None,
        typer.Option(
            "--dispositions",
            help="Audited issue-level disposition document.",
        ),
    ] = None,
) -> None:
    """Aggregate persisted M3 and M4 findings into PASS, WARN, or FAIL."""
    try:
        loaded_config = load_config(config)
        settings = GateSettings.from_mapping(loaded_config.gate.model_dump())
        if dispositions is not None:
            settings = settings.with_disposition_document(load_disposition_document(dispositions))
        result = execute_gate(
            _parse_version(validation_run_id),
            _parse_version(graph_run_id),
            out_dir,
            settings=settings,
            database_url=database_url,
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    if result["status"] == "FAIL":
        raise typer.Exit(code=1)


@app.command("run")
def run_command(
    out_dir: Annotated[Path, typer.Option("--out-dir", help="New pipeline artifact directory.")],
    baseline_version_id: Annotated[str | None, typer.Option("--baseline-version-id")] = None,
    candidate_version_id: Annotated[str | None, typer.Option("--candidate-version-id")] = None,
    normalized_dir: Annotated[
        Path | None,
        typer.Option("--normalized-dir", help="Load this normalized version pair first."),
    ] = None,
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    dispositions: Annotated[
        Path | None, typer.Option("--dispositions", help="Audited gate dispositions.")
    ] = None,
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """Run diff, validation, graph analysis, and gate in one operation."""
    try:
        result = run_pipeline(
            out_dir,
            config=load_config(config),
            baseline_version_id=(
                None if baseline_version_id is None else _parse_version(baseline_version_id)
            ),
            candidate_version_id=(
                None if candidate_version_id is None else _parse_version(candidate_version_id)
            ),
            normalized_dir=normalized_dir,
            disposition_document=(
                None if dispositions is None else load_disposition_document(dispositions)
            ),
            database_url=database_url,
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    if result["status"] == "FAIL":
        raise typer.Exit(code=1)


@app.command("report")
def report_command(
    run_id: Annotated[str, typer.Option("--run-id", help="Persisted gate result UUID.")],
    out_dir: Annotated[Path, typer.Option("--out-dir", help="New report artifact directory.")],
    database_url: Annotated[
        str | None, typer.Option("--database-url", envvar="ROADGUARD_DATABASE_URL")
    ] = None,
) -> None:
    """Export a persisted run as JSON, CSV, and Markdown."""
    try:
        result = export_run_report(
            _parse_version(run_id),
            out_dir,
            database_url=database_url,
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("review-template")
def review_template_command(
    study: Annotated[str, typer.Option("--study", help="Stable study identifier.")],
    reviewer_id: Annotated[
        str,
        typer.Option(
            "--reviewer-id",
            help="Pseudonymous reviewer identifier; use a different id per independent review.",
        ),
    ],
    out: Annotated[Path, typer.Option("--out", help="New review-label JSON file.")],
    validation_issues: Annotated[
        Path | None,
        typer.Option("--validation-issues", help="Exported validation issues.json."),
    ] = None,
    graph_issues: Annotated[
        Path | None,
        typer.Option("--graph-issues", help="Exported graph issues.json."),
    ] = None,
) -> None:
    """Create a strict M9 independent-review template from stage issue exports."""
    issue_files = {}
    if validation_issues is not None:
        issue_files["validation"] = validation_issues
    if graph_issues is not None:
        issue_files["graph"] = graph_issues
    try:
        result = build_review_template(
            out,
            study=study,
            reviewer_id=reviewer_id,
            issue_files=issue_files,  # type: ignore[arg-type]
        )
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(f"wrote {out} ({len(result['labels'])} labels to complete)")


@app.command("evaluate-reviews")
def evaluate_reviews_command(
    reviews: Annotated[
        list[Path],
        typer.Option(
            "--review",
            help="Completed independent-review JSON; repeat for each reviewer.",
        ),
    ],
    out_dir: Annotated[
        Path,
        typer.Option("--out-dir", help="New M9 review-evaluation directory."),
    ],
) -> None:
    """Evaluate independent issue labels without claiming unavailable recall."""
    try:
        result = evaluate_review_documents(reviews, out_dir)
    except RoadGuardError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("inject-faults")
def inject_faults_command(
    candidate: Annotated[
        Path, typer.Option("--candidate", help="Frozen normal candidate GeoJSON.")
    ],
    out_dir: Annotated[
        Path, typer.Option("--out-dir", help="New M5 fault-scenario artifact directory.")
    ],
    area: Annotated[str, typer.Option("--area", help="Configured study-area id.")] = "heidelberg",
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    analysis_crs: Annotated[
        str | None, typer.Option("--analysis-crs", help="Override the area's analysis CRS.")
    ] = None,
    seed: Annotated[int | None, typer.Option("--seed", min=0)] = None,
    include_combination: Annotated[
        bool, typer.Option("--include-combination/--no-combination")
    ] = True,
) -> None:
    """Generate the seven deterministic M5 synthetic-fault classes."""
    try:
        loaded = load_config(config)
        area_config = loaded.area(area)
        values = loaded.fault_evaluation.model_dump()
        values.update(
            {
                "seed": values["seed"] if seed is None else seed,
                "include_default_combination": include_combination,
                "attribute_completeness_drop": loaded.validation.attribute_completeness_drop,
            }
        )
        result = inject_faults(
            candidate,
            out_dir,
            analysis_crs=analysis_crs or area_config.analysis_crs,
            settings=FaultSettings.from_mapping(values),
            graph_settings=GraphSettings.from_mapping(loaded.graph.model_dump()),
        )
    except (RoadGuardError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=getattr(exc, "exit_code", 2)) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("benchmark")
def benchmark_command(
    baseline: Annotated[Path, typer.Option("--baseline", help="Frozen baseline GeoJSON.")],
    fault_dir: Annotated[
        Path, typer.Option("--fault-dir", help="Output from roadguard inject-faults.")
    ],
    out_dir: Annotated[Path, typer.Option("--out-dir", help="New M5 evaluation report directory.")],
    area: Annotated[str, typer.Option("--area", help="Configured study-area id.")] = "heidelberg",
    config: Annotated[Path, typer.Option("--config", help="Path to YAML configuration.")] = Path(
        "config/m0.yaml"
    ),
    analysis_crs: Annotated[
        str | None, typer.Option("--analysis-crs", help="Override the area's analysis CRS.")
    ] = None,
    study_bbox: Annotated[
        str | None, typer.Option("--study-bbox", help="Override min_lon,min_lat,max_lon,max_lat.")
    ] = None,
    manual_review: Annotated[
        Path | None, typer.Option("--manual-review", help="Optional manual-review summary JSON.")
    ] = None,
    database_url: Annotated[
        str | None,
        typer.Option(
            "--database-url",
            envvar="ROADGUARD_DATABASE_URL",
            help="Optional PostgreSQL database whose size should be reported.",
        ),
    ] = None,
) -> None:
    """Benchmark M2-M4 detection against generated M5 fault scenarios."""
    try:
        loaded = load_config(config)
        area_config = loaded.area(area)
        result = benchmark_faults(
            baseline,
            fault_dir,
            out_dir,
            source_crs=loaded.coordinate_reference_system,
            analysis_crs=analysis_crs or area_config.analysis_crs,
            study_bbox=_parse_bbox(study_bbox) or area_config.bbox,
            diff_settings=DiffSettings(**loaded.diff.model_dump()),
            validation_settings=ValidationSettings.from_mapping(loaded.validation.model_dump()),
            graph_settings=GraphSettings.from_mapping(loaded.graph.model_dump()),
            gate_settings=GateSettings.from_mapping(loaded.gate.model_dump()),
            manual_review_path=manual_review,
            database_url=database_url,
        )
    except (RoadGuardError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=getattr(exc, "exit_code", 2)) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2, default=str))
