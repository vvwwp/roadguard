"""Export persisted run reports in JSON, CSV, and Markdown."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID

from roadguard.api.errors import ApiNotFoundError
from roadguard.api.repository import load_run, run_report
from roadguard.build import build_identity
from roadguard.canonical import file_sha256
from roadguard.errors import ReproducibilityError, StorageError
from roadguard.storage.database import create_db_engine

REPORT_SCHEMA_VERSION = "roadguard-report/v1"


def _write_csv(path: Path, report: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("section", "name", "value", "unit"))
        writer.writerow(("gate", "status", report["gate"]["status"], ""))
        for name, value in sorted(report["counts"].items()):
            writer.writerow(("count", name, "" if value is None else value, "count"))
        for metric in sorted(report["metrics"], key=lambda item: item["name"]):
            writer.writerow(("metric", metric["name"], metric["value"], metric["unit"]))


def _write_markdown(path: Path, report: dict[str, Any]) -> None:
    run = report["run"]
    lines = [
        "# RoadGuard Run Report",
        "",
        f"- Gate: **{report['gate']['status']}**",
        f"- Run ID: `{run['id']}`",
        f"- Area: {run['area']['name']} (`{run['area']['id']}`)",
        f"- Baseline: `{run['baseline']['id']}`",
        f"- Candidate: `{run['candidate']['id']}`",
        "",
        "## Counts",
        "",
        "| Name | Value |",
        "|---|---:|",
    ]
    lines.extend(
        f"| {name} | {'n/a' if value is None else value} |"
        for name, value in sorted(report["counts"].items())
    )
    lines.extend(["", "## Metrics", "", "| Name | Value | Unit |", "|---|---:|---|"])
    lines.extend(
        f"| {metric['name']} | {metric['value']} | {metric['unit']} |"
        for metric in sorted(report["metrics"], key=lambda item: item["name"])
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def export_run_report(
    run_id: UUID,
    out_dir: Path,
    *,
    database_url: str | None = None,
) -> dict[str, Any]:
    """Export the same persisted report contract served by the read-only API."""
    if out_dir.exists():
        raise ReproducibilityError(f"report output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            report = run_report(connection, load_run(connection, run_id))
        (partial / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _write_csv(partial / "report.csv", report)
        _write_markdown(partial / "report.md", report)
        artifacts = {
            name: {"sha256": file_sha256(str(partial / name))}
            for name in ("report.json", "report.csv", "report.md")
        }
        manifest = {
            "schema_version": REPORT_SCHEMA_VERSION,
            "run_id": str(run_id),
            "status": report["gate"]["status"],
            "counts": report["counts"],
            "build": build_identity(),
            "artifacts": artifacts,
        }
        (partial / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        partial.rename(out_dir)
        return {**manifest, "out_dir": str(out_dir)}
    except ApiNotFoundError as exc:
        shutil.rmtree(partial, ignore_errors=True)
        raise StorageError(str(exc)) from exc
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        engine.dispose()
