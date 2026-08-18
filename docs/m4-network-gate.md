# M4 network impact and quality gate

M4 builds a directed road graph from candidate geometry, evaluates fixed OD samples, and combines network findings with validation findings into a transparent release gate.

## Graph and sampling contract

- Graph edges use projected geometry distance as weight.
- Intersections are inferred from geometry; OSM node IDs are not retained.
- OD pairs are generated deterministically from a seed and a requested budget.
- Reachability, detour ratio, mapping loss, and source-edge attribution are persisted as metrics or evidence.

The current contract does not model travel time, turn restrictions, traffic, grade, vehicle profiles, or complete bridge/tunnel/layer semantics.

## Network rules

`RG301` records reachability changes, `RG302` records material detours, `RG303` identifies small edits associated with high-impact paths, and `RG304_SAMPLE_MAPPING_LOSS` records candidate-anchor mapping loss. Mapping loss stays in the requested denominator and is never misreported as a disconnected path.

## Persistence and artifacts

Graph runs retain input versions, graph settings, seed, requested OD budget, mapped and excluded samples, metrics, source-edge evidence, and configuration hashes. Repeated runs with the same inputs and settings are idempotent and deterministic.

## Gate aggregation

Gate results record `PASS`, `WARN`, or `FAIL`, thresholds, observed values, triggered rule counts, configuration hash, raw severity counts, and issue-level dispositions. `PASS` and `WARN` return exit code `0`; `FAIL` returns `1`.

## Acceptance

```bash
make m4-integration
make m8-verify
```

The golden network detects the declared critical-edge deletion and small-edit/large-impact scenarios. The M9 sensitivity matrix separately documents how detection changes with OD budget and seed.

## Known limitations

The distance-weighted graph is a review aid rather than a navigation engine. Fixed OD samples are not exhaustive; low budgets can miss an impact. Missing vertical-layer semantics can connect grade-separated roads incorrectly.
