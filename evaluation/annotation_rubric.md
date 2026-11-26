# Evidence and requirement annotation rubric

Version 1.0 · November 24, 2026

Annotate a synthetic case's prespecified requirement targets against the document snapshot at index time. Use the intended service date to select L35936 version 55 or 59 and apply the associated project interpretation. Verify the LCD section itself and the corresponding [fictional requirements](../policy/facet-requirements.md). The output describes the available documentation. Annotator labels neither authorize care nor decide medical necessity.

## Atomic facts

Record episode, requirement, fact key, normalized value and unit, event context, subject, procedure region and applicable side, effective date if known, negation, hedge, and exact half-open offsets. Use integer basis points for relief (79.9% is 7990), retain every stated range, and distinguish confidence about the source from strength of support. Quote the shortest complete evidence span that resolves polarity and scope. Use multiple spans when necessary. Do not join contradictory evidence into a single statement. Structured evidence may use resource identity and JSON Pointer when its value and context are verifiable.

When document authors use relative dates, resolve them only against a reliable authoring/event time and preserve ambiguity otherwise. A reference after the index cutoff is ineligible. An actual procedure differs from a scheduled procedure. A document about someone else, the wrong spinal target, or the wrong side cannot establish the required fact. Do not infer completion from an order, an absence from silence, or prior procedure counts from an incomplete history.

## Requirement gold

| Label | Decision |
| --- | --- |
| met | The applicable requirement is supported by explicit, coherent documentation with adequate information for the source criterion. |
| not_met | Applicable, verified evidence explicitly fails at least one required condition. A missing essential condition alone is insufficient. |
| ambiguous | Relevant evidence supports multiple reasonable interpretations, crosses a cut point, or raises a documented exception requiring manual consideration. |
| conflicting | Two admissible, unsuperseded records give incompatible values or accounts with material effect on the requirement. |
| not_documented | The available authorized snapshot omits a material fact and contains no otherwise plausible failed candidate for that fact. |
| not_documented_unverified | An apparently relevant candidate cannot establish the fact because of integrity, ownership, scope, documented uncertainty of source reliability, or failed contextual confirmation. |

Use both facts when a conflict matters. Do not use a rounded point to replace a range. For frequency, verify adequate history and count distinct sessions per region. For quoted numeric endpoints, assess whether other conditions, including agent-consistent duration and anatomical match, are documented when required. Use calendar-month subtraction for month windows and actual elapsed calendar days for day windows. Record uncertainty in the observation instead of asking for specific values to be added.

## Split and adjudication controls

Compute membership first. A split has an exclusive patient, episode, source document identity, wording family, date regime and authored text fingerprint. Public development tests may read development fixtures. Validation comparison tooling may read validation after the protocol is locked. The final set is stored under the ignored `evaluation/heldout/sealed/` directory, with only versioned fingerprints and public counts committed. The training, prompting and generator entry points must exclude held-out paths.

Separate evidence annotation and requirement-status audit before any model produces outputs. For the eventual reviewer handoff, provide a copy of the inputs and this rubric with case IDs pseudorandomly ordered. Use a reviewer distinct from the original annotator for at least 20 final cases if available. Reviewers receive no candidate outputs or earlier labels. Preserve both label sets, report exact agreement and Cohen's kappa when labels are available, adjudicate discrepancies against the applicable source, and record any limitation. A repeat manual source audit is an explicit single-author fallback and carries no independent human validation claim. Keep the adjudication records sealed until the candidate lock and evaluation.
