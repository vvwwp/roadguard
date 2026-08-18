# M9 real-world review evidence and graph robustness

M9 addresses questions left open by M8: whether RoadGuard can reduce review effort under a fixed review budget and whether fixed OD sampling or rule candidates create uncontrolled alert noise.

M9 does not turn synthetic detection rates into real precision/recall. The repository provides two pieces of infrastructure that do not require external labels:

- `roadguard review-template` and `roadguard evaluate-reviews` record issue identity, rule, severity, independent reviewer, classification rationale, review time, and input hashes, then report coverage, agreement, disagreements, and rule-level distributions.
- `scripts/build_m9_evidence.py` executes a five-seed × five-OD-budget sensitivity matrix on the golden network and protects small-budget misses and larger-budget stability as regression evidence.

## Review labels

Every finding must use one of these five labels:

| Label | Meaning |
|---|---|
| `confirmed_regression` | A candidate-only road-data degradation supported by sufficient evidence. |
| `baseline_existing_issue` | A real issue already present in the baseline, not newly introduced by the candidate. |
| `legitimate_edit` | An intentional edit supported by a changeset, local knowledge, or other evidence. |
| `algorithm_artifact` | A false candidate produced by rule, matching, or graph semantics. |
| `insufficient_information` | Evidence is insufficient to classify the finding more strongly. |

Rationales must contain at least 10 characters. `review_seconds` is optional but recommended. Two reviewers should work independently and must not see the other's labels before completing their own review. The template hashes its issue input and must not be edited after assignment.

## Running an evaluation

Create a reviewer template from M8 stage exports:

```bash
uv run roadguard review-template \
  --study berlin-2024-2025 \
  --reviewer-id reviewer-a \
  --validation-issues .roadguard/m8/holdout-berlin-2024-2025-validation-first/issues.json \
  --graph-issues .roadguard/m8/holdout-berlin-2024-2025-graph-first/issues.json \
  --out .roadguard/m9/berlin-review-a.json
```

Give the same input to a second reviewer with another `--reviewer-id`. After filling all labels, rationales, and available review times:

```bash
uv run roadguard evaluate-reviews \
  --review .roadguard/m9/berlin-review-a.json \
  --review .roadguard/m9/berlin-review-b.json \
  --out-dir .roadguard/m9/berlin-evaluation
```

The output includes `review-evaluation.json`, `review-evaluation.md`, and a hashed `manifest.json`. `confirmed_regression_share_*` is the distribution among labeled findings, not full-dataset precision. Recall is intentionally not calculated because the finding file contains no defects that the rules failed to discover.

## Graph-sampling sensitivity

```bash
make m9-verify
```

The frozen golden matrix is in `reports/m9/graph-sensitivity.json` and `.md`. On this micro-network, a 10-pair budget misses the injected RG303 impact for one seed; 25 pairs and above are stable, while 100 and 300 pairs exhaust all 56 reachable ordered pairs. This is regression evidence, not a production sampling recommendation.

## External inputs still required

The following cannot be replaced by synthetic fixtures:

1. At least two independent reviewers labeling all findings in one or more real holdouts, including review time.
2. A reviewer-independent set of known defects or a defined negative-sample protocol to estimate missed defects rather than only counting detected findings.
3. A downstream trial recording data preparation time, pipeline time, findings per run, review time, release decision, and unexplained results.
4. A license-clear, shareable non-ohsome sample if general road-data adapters are to be validated.

Until these inputs exist, M9 demonstrates evaluation infrastructure and offline sensitivity regression, not real-world accuracy or user-value validation.
