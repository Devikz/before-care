# Lumbar facet benchmark data card

The data contains original synthetic New York hospital outpatient lumbar facet encounters. The writing rubric models documentation and source interpretation. Each case targets one prespecified requirement and records a reference status assigned separately from candidate outputs and material evidence spans. All writing and source auditing were performed by one implementer in separate passes. The final labels are single-reviewer reference labels.

| Split | Cases | Role |
| --- | ---: | --- |
| Development | 24 | Rule and adapter development |
| Validation | 24 | Candidate selection and registered exploratory ablations |
| Sealed final | 30 | One-shot evaluation after the candidate and comparator lock |

The [split manifest](split-manifest.json) fixes case counts, file hashes, dates and protocol references. Checks verified disjoint patient and episode IDs, writing families, regimes and source periods. The final seal preceded tuning. The locked physical input was evaluated once. Nine final targets had gold status `met`, and 21 had other statuses. The [annotation rubric](annotation_rubric.md) defines the statuses, admissible source notes and adjudication process.

The benchmark measures exact and overlapping fact spans, requirement status, false promotion, decisive coverage and latency on synthetic text. Final results and intervals are in the [extraction report](extraction-report.md). The 60 controlled ineligible variants belong to ten dependent construction families. They exercise source interpretation under different paraphrases and document context. They cannot support a population error bound that assumes 60 independent observations.

The development and validation fixtures are designated CC BY 4.0. Sealed final details stay in ignored local storage. The generator cohort, public aggregate atlas and 16 offline teaching replays derive from separate inputs. The workbench requires explicit source acknowledgement and an exact draft approval before simulated submission. The clinical and payer distributions in this benchmark are fictional and provide no patient, practice or plan performance estimate.

Run `make benchmark-check` to verify the open splits and protocol without opening the final material. See the [generator card](../docs/generator-card.md) for the 400-case simulation, and the [model card](../docs/model-card.md) for weights, runtime and hardware measurements.
