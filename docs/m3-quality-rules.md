# M3 quality rules

M3 emits deterministic, structured findings for geometry, attributes, topology, and road semantics. Each rule has a stable `rule_id`, description, severity, applicability, required fields, deterministic output, and fixture coverage.

## Rule contract

Rules `RG001`–`RG203` cover coordinate bounds, geometry validity, road-class and attribute completeness, oneway transitions, duplicate segments, endpoint near misses, and topology risk. Rules report candidate evidence; they do not claim that every finding is a confirmed real-world defect.

Each issue stores the run, rule ID, severity, associated source features, evidence geometry, actual value, expected value, and an explanation. The gate consumes these records without deleting or rewriting the original finding.

## Structured evidence

Issue IDs are deterministic functions of the run, rule, source IDs, and evidence identity. Evidence geometries are exported in WGS84 while calculations use the study-area analysis CRS. A rule change requires a regression fixture, an explicit contract/version update where semantics change, and updated claim limits.

## Golden acceptance

```bash
make m3-integration
make m8-verify
```

Golden fixtures cover valid input, invalid classes, missing attributes, geometry displacement, duplicate segments, endpoint shifts, and the boundary behavior corrected by M8. The M5 benchmark verifies that the declared synthetic faults reach their expected rules; that benchmark is not a real-world precision/recall estimate.

## Limitations

Attribute maintenance can appear as a change without being an error. Duplicate and near-miss topology findings around parallel roads, bridges, tunnels, and missing layer tags require human review. The graph rules and gate aggregation are described in [M4](m4-network-gate.md).
