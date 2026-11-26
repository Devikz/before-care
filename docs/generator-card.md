# Synthetic cohort generator

Version 1.1 emits local development data for the lumbar facet workbench, evidence handling, process replay, and future simulation studies. Each case is fictional. The fixed reproduction run uses seed `20261124` and 400 episodes.

## Generation layers

| Layer | Inputs and mechanism |
| --- | --- |
| Latent clinical state | Independent seeded draw for background, onset duration from 1 to 19 months, functional ODI raw score from 13 to 37 out of 50, conservative care 7 to 75 days earlier, plausible binary symptom and imaging flags, prior block intervals and paired NRS scores. One or two levels are drawn in a 4:1 ratio and procedures cover both diagnostic phases and initial ablation. The rates are scenario assumptions. |
| Documentation | Separate template and note random streams. The development, validation and stress regimes include candidate facts with probabilities 91%, 84% and 75%, respectively. Eligible prior relief statements use a hedged range 16% of the time. The generator attempts to introduce conflicting conservative-care evidence at 12% and a post-index addendum at 15%. Completed events, units, source offsets and original document hashes are preserved. |
| Payer and operations | Separate draw conditioned on pre-submit documented readiness and synthetic policy version, with reviewer noise and strictness. Initial responses can be approved, pended or denied. The simulation records resubmission, appeal outcomes, approval time, abandonment, performed service, claim status and receipts. A project-defined mismatch scenario references CARC 284 locally. [X12 code reference](https://x12.org/codes/claim-adjustment-reason-codes) |

The Synthea background conversion retains only age and gender in the sanitized pool. Generated patient IDs, coverage and conditions are project-authored. This keeps the two fictional benefit variants and scoped lumbar conditions consistent. The verified Java run used release 3.4.0 and produced 58 eligible background records after filtering. [Synthea v3.4.0](https://github.com/synthetichealth/synthea/releases/tag/v3.4.0)

The documentation truth records whether and where a constructed statement appears. Readiness labels apply the same engine as the application and are tagged `generator_truth_by_construction`. They support pipeline checking and simulation. The separately written and audited benchmark assesses interpretation and policy translation. The sealed final remains private during development.

## Split and storage

The reproducibility run has 240 development episodes in August 2025, 80 validation episodes in January 2026, and 80 stress episodes in June 2026. Each regime has two distinct template families. There are no case, patient, template or index-day intersections. The earlier regimes use the 2025 policy and the stress regime uses the 2026 policy. This couples calendar period and active policy in the generator, so results cannot isolate their effects. Later ADEMP experiments control shift explicitly.

The JSONL and Parquet outputs have separate feature, label and simulation directories. Pre-index feature documents are selected by recorded timestamp and immutable identity. Late addenda go to a retained directory outside the feature tables. SQLite foreign key checks and DuckDB count reconciliation run before the manifest is written. The FHIR JSONL holds R4-shaped collection fixtures with internal reference checks and a quarantine file. Full base R4 validation is tracked separately. Rebuilding verifies byte equality for JSONL and Parquet and row equality for both database formats. Database files have per-run digests.

The reproduced cohort had 53 retained late addenda and 400 valid fixture graphs. It was intentionally more demanding than the broad population figures. There were 269 first-pass approvals (67.25%), 66 information pends (16.5%), and 65 initial denials (16.25%). The broad cited MA aggregates span 7.7% overall and 12% standard, while the Traditional Medicare OPD program affirmed 79.2% of completed reviews. These are plausibility context with different denominators. The simulation tracks pends separately, and the four-source atlas supplies no comparable pend denominator. Eleven of 21 filed synthetic appeals recovered. Neither that fraction nor the claims and collections are calibrated against real payer outcomes. Clinical dependencies, timing, referral practices and individual-level risk remain unverified.

## Reproduction

```sh
mkdir -p .local/synthea
# Download the release asset from the source register and verify its SHA-256 first.
java -Xmx4g -jar .local/synthea/v3.4.0.jar -s 20261124 -cs 20261125 -p 48 -a 45-78 \
  -r 20261101 -e 20261101 --exporter.baseDirectory=.local/synthea/background \
  --exporter.fhir.export=true 'New York'
PYTHONPATH=src uv run --locked python scripts/adapt_synthea.py \
  --jar .local/synthea/v3.4.0.jar --fhir .local/synthea/background/fhir \
  --output .local/synthea/sanitized-pool.json
make cohort COHORT_ARGS='--background .local/synthea/sanitized-pool.json'
PYTHONPATH=src uv run --locked python -m before_care.cli verify-run data/local/generator/run-942dee760931e922
```

`make cohort` also accepts a fixed internal background sampler when the Synthea runtime is unavailable. Synthea raw files, the sanitized pool, generated full databases and any fixture with X12 reference material stay outside the preview package.
