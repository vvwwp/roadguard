# M7 frozen golden benchmark

The deterministic fields in this report are rebuilt and compared in CI. Timings are an acceptance snapshot and are not used as exact regression thresholds.

- Scenarios: 8
- Fault occurrences matched: 9 / 9
- Injection-to-issue match rate: 100.00%
- Normal candidate issues: 0
- Normal gate: `PASS`

## Fault types

| Type | Injected | Detected | Rate |
|---|---:|---:|---:|
| `delete_critical_edge` | 1 | 1 | 100.00% |
| `displace_geometry` | 1 | 1 | 100.00% |
| `duplicate_segment` | 1 | 1 | 100.00% |
| `flip_oneway` | 1 | 1 | 100.00% |
| `invalid_road_class` | 2 | 2 | 100.00% |
| `remove_key_attribute` | 1 | 1 | 100.00% |
| `shift_endpoint` | 2 | 2 | 100.00% |

## Scenario gates

| Scenario | Kind | Gate |
|---|---|---|
| `single-delete-critical-edge` | single | `FAIL` |
| `single-shift-endpoint` | single | `WARN` |
| `single-duplicate-segment` | single | `FAIL` |
| `single-flip-oneway` | single | `FAIL` |
| `single-invalid-road-class` | single | `FAIL` |
| `single-remove-key-attribute` | single | `WARN` |
| `single-displace-geometry` | single | `FAIL` |
| `combined-shift-endpoint-and-invalid-road-class` | combination | `FAIL` |

## Acceptance performance snapshot

Recorded at `2026-08-18T12:42:10+00:00` with Python `3.12.13`.

- Wall clock: 0.944 s
- Full-pipeline stage total: 0.858 s
- Python allocation peak: 1507095 bytes

## Scope

Synthetic faults test known degradations; these rates are not precision/recall estimates for all real road-data errors.

- A match requires the declared expected rule and overlap with a target source ID.
- Undeclared fault types and real-world edit intent are outside this evaluation.
- A diff-only change is not an M3/M4 issue unless a rule emits evidence.
