# Local extraction evaluation

The 24 development and 24 validation targets use separate synthetic patients, notes, wording families and periods. The 30 final targets were authored and hashed before extractor tuning. Gold facts and statuses come from manual annotation and a separate blinded source audit by the same implementer. There was no second human reviewer. This limits annotation independence and rules out claims of independent expert validation. The benchmark is small, uses selected targets, and cannot establish clinical performance or rare-error safety.

## Selection and study methods

The two Q4 checkpoints ran with the same permitted fact keys, up to five BM25 windows, 4,096 context tokens, 320 output tokens and temperature zero. The independent validator checks provenance and context. Reviewer acknowledgement is simulated offline only for supported observations. The status engine consumes the same versioned predicates in both primary arms. An unavailable candidate counts under its own arm as an abstention. The shipped workflow retains explicit human review. The raw candidate comparison, model provenance and measured host memory are in the [model card](../docs/model-card.md).

Cases are the unit of paired measurement, clustered by synthetic patient. Exact-value matches require a one-to-one match on normalized value/unit, key and overlapping document span. Unmatched candidates and reference facts remain in their respective denominators. Exact span integrity and contextual support are different measures. The program reports confusion counts for all six statuses, false met against gold non-met and against predicted met, decisive coverage, and precision among decisive decisions. It resamples patients 10,000 times with a fixed seed for percentile intervals on the primary paired effect and included ratio estimates. The family-cluster comparison is a sensitivity analysis. When denominators are empty, the estimate is undefined. A zero observed numerator gives no general claim of zero risk.

The validation comparator that read the first three source windows in order retrieved 20/23 full gold spans at rank one (MRR 0.935). BM25 with up to five windows retrieved 17/23 at rank one (MRR 0.870). Both recovered 23/23 within three windows and gave the same rules F1 on these short notes. This comparison involves retrieval order and the window cap on a small set. It gives no evidence of BM25 improving end-to-end performance here.

The challenge suite in `tests/unit/test_contextual_verification.py` is an independently preserved mechanical regression. All six deliberately shifted source offsets were unsupported after the span check, while the unchecked evidence comparator accepted them. The full-context gate accepted zero among 60 known-invalid variants from ten dependent construction families. These results measure fact promotion under controlled inputs. The holdout integrative comparisons measure requirement status and separate versioned pipeline variants. Because local model parsing already requires an exact quote, the runtime's unchecked arm cannot recover quotes rejected at the adapter. The controlled offset exercise is needed to measure that distinct boundary.

In the isolated relief-threshold challenge, an experimental span-only comparator promoted 54/60 ineligible variants after simulated review. The contextual comparator promoted 0/60. All ten supplied positive controls passed both comparators. Decisive coverage was 64/70 versus 10/70, so the study misses the registered H3b coverage and coverage-retention targets despite eliminating observed false promotion. This is a controlled subpredicate test of the evidence guard. The 60 ineligible variants share ten writing families, so these fractions support no independence-based rare-error interval or population claim.

## Locked validation selection

| Pipeline | False met among gold non-met | Decisive coverage | Status macro-F1 | Contextual comparison p95 |
| --- | ---: | ---: | ---: | ---: |
| Rules with context | 0/15 | 5/24 | 0.303 | No model request |
| Phi Q4 with context | 0/15 | 3/24 | 0.205 | 17.0 s |
| Qwen Q4 with context | 0/15 | 2/24 | 0.108 | 28.8 s |

Both candidates passed the observed validation false-met screen. Phi ranked first on coverage and was selected as the experimental comparator. The existing rules/manual product path remains the default. The [candidate lock](extraction-lock.json) binds the validation artifacts, code and policies, split manifest, model digest, prompt, runtime and parameters before the final benchmark opens. Its SHA-256 is `0f00ec221fc1f7d739c29562d168f62992f8cf0f228b30bfdbd1b8a562e3bb76`.

## One-shot final results

The committed lock `cc1bfc9` was verified before the final notes were opened. All 30 targets were scored once. Readiness labels comprise nine gold-met and 21 gold-non-met targets. Artifact SHA-256 is `86bbb1f9cd4782fd4631ae912ba44767efe10a2fd681513f39c8a53ae60469e6`. The sealed source and row-level results remain in ignored local storage.

| Pipeline | Macro-F1 | False met over gold non-met | False met over predicted met | Met recall | Decisive coverage |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rules baseline with context | 0.143 | 1/21 | 1/2 | 1/9 | 5/30 |
| Phi plus rules, contextual | 0.125 | 0/21 | Undefined (0 predicted met) | 0/9 | 3/30 |
| Phi plus rules, exact-span only | 0.304 | 1/21 | 1/4 | 3/9 | 11/30 |
| Phi plus rules, unchecked after model parsing | 0.304 | 1/21 | 1/4 | 3/9 | 11/30 |
| Direct Phi classification, offline comparator | 0.208 | 2/21 | 2/3 | 1/9 | 27/30 |

The primary paired macro-F1 difference was **−0.018** for full contextual Phi minus the rules baseline, with patient-cluster 95% percentile interval **[−0.096, +0.062]**. The five-family sensitivity interval was [−0.059, +0.011]. H1 missed the registered effect threshold. H2 missed the equal-or-better met-recall gate despite fewer observed false-met events. Span-only and unchecked outcomes coincide after the runtime quote guard. The shifted-offset control confirms failure detection at the offset boundary, with no final-set evidence of H3a improvement after adapter filtering. H3b missed the coverage and retention targets on the controlled subpredicate challenge. These results support keeping any open-weight model outside product readiness. The local rules supply candidates for documented human review. One baseline false-met result under simulated acknowledgement rules out relying on that score automatically. No prompt, rules, verifier or threshold was changed based on the final findings.

There were 28 gold facts. Baseline raw candidates had 7 exact matches out of 16 predictions, exact F1 0.318 (95% cluster interval [0.136, 0.500]) and span F1 0.409. Phi had 15 exact matches out of 43 candidates after the literal guard, exact F1 0.423 (95% cluster interval [0.265, 0.580]) and span F1 0.479. Two model citations failed exact localization before candidate construction. Independent contextual checking supported 7 of the 43 remaining Phi candidates, versus 11 of 16 rules candidates. Better raw fact F1 did not translate to better requirement status. Retrieval found 23/28 full gold spans at rank one and all 28 within three windows. Two of 30 extraction requests hit the output limit. The 28 successful extraction calls took 14.1 s p50 and 20.4 s p95. The separate direct comparator returned a status for all 30.

This dataset measures synthetic source interpretation at one preselected requirement per case. Some targets have adjudicated composite clinical evidence that the extractor must express as supported component facts. The independent source audit was performed by the author in a separate pass. Advancement in the application requires human acknowledgement and a separate review of the exact draft. None of the research acknowledgement events is eligible for application approval.

The registered context and decoder ablations ran on the first four validation targets after the final run, with the lock left intact. At the 4k/five-window reference, 2k context, and three-window cap, each arm produced six candidates with two exact matches against three reference facts and the same four requirement statuses. Without constrained decoding, all four responses failed the output schema and produced no candidates. This deliberately small exploratory subset cannot establish equivalence of context sizes. The Q8 retest was infeasible with local storage, so it has no measured result. Model-family and no-reranking comparisons are reported above.
