# Integrating RoadGuard into CI

The repository provides a reusable GitHub Actions example at [examples/ci/roadguard-gate.yml](../examples/ci/roadguard-gate.yml). It uses `config/ci-golden.yaml` and the golden fixtures to prepare a local GeoJSON pair, normalize it, load PostGIS, run `roadguard run`, and upload pipeline manifests, reports, and map evidence.

When copying the example into another repository, replace at least:

- `--baseline` and `--candidate` with your two `LineString` GeoJSON files or artifact paths;
- `--area` and `--config` with the study-area bbox, analysis CRS, and thresholds;
- `--id-property`, `--road-class-property`, and any other field mappings;
- `--input-license`, `--input-attribution`, and the related licensing metadata.

`roadguard run` is the CI gate interface: `PASS` and `WARN` return `0`, `FAIL` returns `1`, and input or environment errors use other non-zero codes. The example deliberately preserves the `FAIL` exit code so a quality gate can block a release; reports are uploaded with `if: always()` for review.

The example uses a GitHub Actions PostGIS service and the Docker Hub `postgis/postgis:16-3.4` image. Real data should not be written to the repository or artifacts unless its license explicitly permits it. The local adapter defaults to `user-provided` and does not make a public-distribution claim for callers.
