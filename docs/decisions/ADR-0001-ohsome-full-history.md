# ADR-0001: Use ohsome FullHistory as the real-data source

## Status

Accepted for the M0/M8 calibration and holdout workflows.

## Context

The ohsome metadata and aggregate endpoints were available during the initial probe, but the accepted environment returned HTTP 403 from `/elements/geometry`. Silent fallback between endpoints would make the frozen input contract ambiguous and would weaken reproducibility.

## Decision

Use `/elementsFullHistory/geometry` as the only real-data acquisition endpoint for the accepted workflows. Persist request parameters, response metadata, source licensing, raw file hashes, canonical content hashes, and the materialized snapshot hashes. Keep raw extracts in local `.roadguard/` directories rather than in Git.

## Consequences

- The pipeline can materialize both snapshot dates from one immutable history response.
- A repeated fetch can be compared by canonical content even when upstream feature order changes.
- The endpoint restriction is an explicit limitation, not a hidden fallback.
- A future endpoint change requires a new contract, validation evidence, and documentation update.
