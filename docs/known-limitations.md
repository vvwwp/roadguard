# Known limitations and unsupported scenarios

## Data scope

- Validation covers two Heidelberg periods and one approximately 10 km × 10 km area each in Berlin and Seattle. It does not represent city-wide, national, or global scale.
- Only configured motor-vehicle road classes and `service=alley` are retained. Walking, cycling, rail, waterway, and complete traffic-restriction semantics are outside the scope.
- The accepted environment returned HTTP 403 from ohsome `/elements/geometry`; real acquisition therefore uses FullHistory and never silently switches sources.
- Raw OSM extracts are not distributed. Offline reproduction uses the synthetic golden network.

## Diff and rules

- `split` and `merge` are geometry-overlap candidates, not factual OSM edit labels. Nearby parallel roads and major redraws require review.
- An attribute change includes ordinary tag maintenance and is not automatically a quality error.
- `RG201` duplicate-road and `RG202` near-miss endpoint findings can require review around parallel roads, bridges, or missing layer tags.
- The M5 100% match rate only means that seven declared synthetic degradations were found by their expected rules; it is not precision/recall for all real errors.

## Network analysis

- Graph weights are geometric distance, not travel time. Turn restrictions, traffic, slope, and vehicle profiles are not modeled.
- OSM node IDs are not retained; intersections are inferred from projected geometry. Missing bridge/tunnel/layer semantics can incorrectly connect grade-separated roads.
- `unknown` oneway values are treated as bidirectional. Missing values produce attribute-risk findings rather than fabricated unreachability.
- Fixed OD samples are repeatable samples, not all-to-all analysis. Candidate-anchor mapping loss above 5% emits `RG304_SAMPLE_MAPPING_LOSS` but is not misclassified as unreachable. `RG303` is transparent path-attribution evidence, not a per-edit counterfactual proof.

## API and Web UI

- API and Web are read-only. They do not support online editing, run creation, approval, accounts, permissions, or multi-tenancy.
- The GeoJSON client paginates matching evidence. Heidelberg's 1,898 changes are about 1.56 MB, below the measured threshold for vector tiles.
- The MapLibre main bundle is about 1.07 MB (about 290 kB gzip); first load depends on the network and device.
- OSM raster tiles require external network access. If they fail, a neutral background and PostGIS evidence remain available without map context.
- The MVP has no high availability, backup orchestration, authentication, rate limiting, or public-production hardening.

## Runtime and platform

- The supported reproduction path targets Python 3.11–3.13, Node.js 22, PostgreSQL/PostGIS 16, and Docker Compose v2.
- Compose default credentials are for local demonstration only and must not be used for shared or public deployments.
- Performance reports are observations on the acceptance machine, not cross-machine SLAs; CI compares deterministic results rather than exact timing.

These limitations define the public pre-release boundary. Incremental computation, vector tiles, general data adapters, and production deployment require new evidence and explicit scope decisions.
