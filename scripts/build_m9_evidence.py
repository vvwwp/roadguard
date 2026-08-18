"""Build and verify offline M9 graph-sampling sensitivity evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from roadguard.geojson import load_feature_collection
from roadguard.graph import GraphSettings, analyze_graph_versions
from roadguard.normalization import normalize_features

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "reports" / "m9"
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "golden"
ANALYSIS_CRS = "EPSG:32631"
PAIR_COUNTS = (10, 25, 50, 100, 300)
SEEDS = (11, 29, 47, 83, 20260817)
REPORT_SCHEMA_VERSION = "roadguard-m9-graph-sensitivity/v1"
MANIFEST_SCHEMA_VERSION = "roadguard-m9-evidence-artifacts/v1"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_features(name: str) -> list[Any]:
    document = load_feature_collection(FIXTURE_DIR / name)
    return normalize_features(
        document["features"],
        source_crs="EPSG:4326",
        analysis_crs=ANALYSIS_CRS,
    )


def _run_matrix() -> dict[str, Any]:
    baseline = _load_features("baseline.geojson")
    normal = _load_features("candidate-normal.geojson")
    network_fault = _load_features("candidate-network-fault.geojson")
    rows: list[dict[str, Any]] = []
    for pair_count in PAIR_COUNTS:
        for seed in SEEDS:
            settings = GraphSettings(sample_pair_count=pair_count, sample_seed=seed)
            normal_result = analyze_graph_versions(
                baseline,
                normal,
                analysis_crs=ANALYSIS_CRS,
                settings=settings,
                identity=f"m9-normal-{pair_count}-{seed}",
            )
            fault_result = analyze_graph_versions(
                baseline,
                network_fault,
                analysis_crs=ANALYSIS_CRS,
                settings=settings,
                identity=f"m9-network-fault-{pair_count}-{seed}",
            )
            fault_rules = fault_result.summary["rule_counts"]
            rows.append(
                {
                    "sample_pair_count": pair_count,
                    "sample_seed": seed,
                    "selected_pair_count": fault_result.summary["sampling"]["selected_pair_count"],
                    "mapped_pair_count": fault_result.summary["sampling"]["mapped_pair_count"],
                    "normal_rule_counts": normal_result.summary["rule_counts"],
                    "network_fault_rule_counts": fault_rules,
                    "network_impact_detected": any(
                        fault_rules.get(rule_id, 0) > 0
                        for rule_id in (
                            "RG301_REACHABILITY_LOSS",
                            "RG302_ROUTE_STRETCH",
                            "RG303_SMALL_EDIT_LARGE_IMPACT",
                        )
                    ),
                    "rg303_detected": fault_rules.get("RG303_SMALL_EDIT_LARGE_IMPACT", 0) > 0,
                }
            )

    summaries: dict[str, Any] = {}
    for pair_count in PAIR_COUNTS:
        active = [row for row in rows if row["sample_pair_count"] == pair_count]
        normal_clean = sum(not row["normal_rule_counts"] for row in active)
        network_detected = sum(bool(row["network_impact_detected"]) for row in active)
        rg303_detected = sum(bool(row["rg303_detected"]) for row in active)
        summaries[str(pair_count)] = {
            "run_count": len(active),
            "normal_clean_run_count": normal_clean,
            "normal_clean_rate": normal_clean / len(active),
            "network_impact_detection_count": network_detected,
            "network_impact_detection_rate": network_detected / len(active),
            "rg303_detection_count": rg303_detected,
            "rg303_detection_rate": rg303_detected / len(active),
            "selected_pair_count_min": min(row["selected_pair_count"] for row in active),
            "selected_pair_count_max": max(row["selected_pair_count"] for row in active),
        }
    stable_counts = [
        pair_count
        for pair_count in PAIR_COUNTS
        if summaries[str(pair_count)]["rg303_detection_rate"] == 1.0
    ]
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "fixture": {
            "baseline": {
                "path": "tests/fixtures/golden/baseline.geojson",
                "sha256": _sha256(FIXTURE_DIR / "baseline.geojson"),
            },
            "normal_candidate": {
                "path": "tests/fixtures/golden/candidate-normal.geojson",
                "sha256": _sha256(FIXTURE_DIR / "candidate-normal.geojson"),
            },
            "network_fault_candidate": {
                "path": "tests/fixtures/golden/candidate-network-fault.geojson",
                "sha256": _sha256(FIXTURE_DIR / "candidate-network-fault.geojson"),
            },
            "analysis_crs": ANALYSIS_CRS,
        },
        "matrix": rows,
        "by_sample_pair_count": summaries,
        "summary": {
            "matrix_run_count": len(rows) * 2,
            "seed_count": len(SEEDS),
            "sample_pair_count_count": len(PAIR_COUNTS),
            "golden_fixture_all_seed_rg303_floor": min(stable_counts),
            "default_300_selected_pair_count": summaries["300"]["selected_pair_count_min"],
            "ten_pair_missed_seed_count": len(SEEDS)
            - summaries["10"]["network_impact_detection_count"],
        },
        "claim_scope": (
            "This deterministic matrix measures sampling sensitivity on one synthetic "
            "micro-network. "
            "It demonstrates a small-budget miss and protects the current fixture contract; it is "
            "not evidence that 25 or 300 OD pairs are sufficient for real city networks."
        ),
    }


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# M9 graph-sampling sensitivity",
        "",
        "The matrix varies five deterministic seeds and five OD budgets on the normal and "
        "critical-edge-deletion golden candidates.",
        "",
        "| Requested OD pairs | Seeds | Normal clean | Network impact detected | RG303 detected |",
        "|---:|---:|---:|---:|---:|",
    ]
    for pair_count in PAIR_COUNTS:
        item = report["by_sample_pair_count"][str(pair_count)]
        normal_clean = item["normal_clean_run_count"]
        lines.append(
            f"| {pair_count} | {item['run_count']} | {normal_clean} / {item['run_count']} | "
            f"{item['network_impact_detection_count']} / {item['run_count']} | "
            f"{item['rg303_detection_count']} / {item['run_count']} |"
        )
    lines.extend(
        [
            "",
            "The 10-pair budget misses the injected network impact for one frozen seed. "
            "At 100 and 300 requested pairs this micro-network exhausts all 56 reachable ordered "
            "pairs. These results are regression evidence, not a production sampling "
            "recommendation.",
            "",
        ]
    )
    return "\n".join(lines)


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _manifest() -> dict[str, Any]:
    names = ("graph-sensitivity.json", "graph-sensitivity.md")
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "artifacts": {
            name: {"bytes": (OUT_DIR / name).stat().st_size, "sha256": _sha256(OUT_DIR / name)}
            for name in names
        },
    }


def build() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = _run_matrix()
    _write_json(OUT_DIR / "graph-sensitivity.json", report)
    (OUT_DIR / "graph-sensitivity.md").write_text(_markdown(report), encoding="utf-8")
    _write_json(OUT_DIR / "manifest.json", _manifest())
    print(
        "built M9 graph sensitivity: "
        f"{report['summary']['matrix_run_count']} scenario runs, "
        f"10-pair misses={report['summary']['ten_pair_missed_seed_count']}"
    )


def verify() -> None:
    frozen = json.loads((OUT_DIR / "graph-sensitivity.json").read_text(encoding="utf-8"))
    rebuilt = _run_matrix()
    if frozen != rebuilt:
        raise SystemExit("M9 graph-sensitivity report differs from a fresh offline evaluation")
    if (OUT_DIR / "graph-sensitivity.md").read_text(encoding="utf-8") != _markdown(rebuilt):
        raise SystemExit("M9 graph-sensitivity Markdown differs from the JSON report")
    if json.loads((OUT_DIR / "manifest.json").read_text(encoding="utf-8")) != _manifest():
        raise SystemExit("M9 evidence artifact hashes do not match the manifest")
    summary = rebuilt["summary"]
    if summary["ten_pair_missed_seed_count"] < 1:
        raise SystemExit("M9 sensitivity evidence must retain the known small-budget miss")
    if rebuilt["by_sample_pair_count"]["300"]["rg303_detection_rate"] != 1.0:
        raise SystemExit("M9 default graph sample budget must detect RG303 for every frozen seed")
    print("verified M9 graph sensitivity: multi-seed small-budget miss and 300-pair stability")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "verify"))
    args = parser.parse_args()
    build() if args.command == "build" else verify()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
