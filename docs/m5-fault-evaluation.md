# M5 fault evaluation

M5 injects deterministic synthetic degradations into the golden candidate and checks whether the expected validation or graph rules emit evidence for the injected source features.

## Contract

Each fault has a stable type, seed, target source IDs, parameters, expected rule IDs, and a canonical input/output hash. A fault occurrence is detected only when an expected rule is emitted and the issue evidence overlaps the injected target.

The evaluation deliberately excludes undeclared fault types, real edit intent, and errors that no rule is designed to find. A diff-only change is not automatically an M3/M4 issue.

## Run and artifacts

```bash
make m5-integration
make m8-verify
```

The temporary evaluation directory contains the normal input, injected GeoJSON files, a manifest, and a structured summary. The checked-in reports contain the frozen benchmark and a Markdown summary; local raw run directories remain ignored.

## Golden result

The active benchmark covers eight scenarios and nine declared fault occurrences. It matches all nine expected occurrences and keeps the normal candidate at zero issues and `PASS`.

## Claim boundary

The 100% synthetic match rate is regression evidence for known degradations. It is not a precision/recall estimate for all real road-data errors. Normal-candidate manual review is recorded explicitly when required and is never fabricated when no finding exists.
