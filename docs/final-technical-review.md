# Final technical review

The two published macro-F1 scores reproduce from the original frozen predictions. They show weak automated requirement interpretation on the 30-case synthetic holdout. The result also exposed one defect in a rule used by the workbench. A negated comparison could be interpreted as evidence that the same pain scale was used. The successor candidate corrects that defect. The interface, offline ZIP and historical experiment results retain their original bytes. BC-029 remains pending. Exact candidate and regression evidence

## Why the scores are low

The scorer gives each of six statuses equal weight, including classes with no predictions. MET and NOT_MET are decisive. Unknown, unverified, ambiguous and conflicting results remain in the 30-target denominator. Phi proposes atomic facts and the shared deterministic rules assign status. This arm used Phi candidates only, with an empty batch on model failure. Both primary arms simulate acknowledgement of contextually supported facts, so these results measure the automated chain under assumed acceptance.

| Gold status | Targets | Rules correct | Phi correct | Rules F1 | Phi F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Met | 9 | 1 | 0 | 0.182 | 0.000 |
| Not met | 10 | 3 | 3 | 0.462 | 0.462 |
| Ambiguous | 5 | 0 | 0 | 0.000 | 0.000 |
| Conflicting | 1 | 0 | 0 | 0.000 | 0.000 |
| Not documented | 3 | 3 | 1 | 0.214 | 0.200 |
| Not documented, unverified | 2 | 0 | 1 | 0.000 | 0.091 |
| **Macro-F1** | **30** | | | **0.142940** | **0.125408** |

- **Contextual rules** predicted 25 not documented, three not met and two met. Five decisions were decisive, four of them correct. Eight of nine gold-met targets were missed. Six of those eight had no extraction candidates. Two had some supported evidence with insufficient coverage to establish met. The false met was **1/21** gold non-met and **1/2** predicted met. It was a measurement criterion with explicit contrary evidence.
- **Contextual Phi** predicted 20 unverified, seven not documented and three not met. All three decisive decisions correctly identified an explicit failure. It missed all nine gold-met targets. All nine had raw candidates, five had at least one raw exact fact match and seven had no fact supported after verification. The two other cases had some supported facts, but their requirements still did not reach met. Phi's **0/21** false met reflects the absence of any met prediction. False met per predicted met is undefined.
- **Raw fact matching** had 28 reference facts. Rules had 7 exact matches from 16 predictions, and Phi had 15 from 43. That leaves 9 versus 28 unmatched predictions and 21 versus 13 missed references. An unmatched candidate can be a valid ancillary fact outside the target annotation. F1 was 0.318 [0.136, 0.500] versus 0.423 [0.265, 0.580]. Span-overlap F1 was 0.409 [0.222, 0.578] versus 0.479 [0.319, 0.632]. Context supported 11/16 and 7/43 respectively. A value and overlapping quote can match without establishing all required context.
- **Ablations** clarify the trade-off. Phi span-only and unchecked after parsing both scored 0.304, with 11/30 decisive, 3/9 met recall and 1/21 false met. They coincide because the adapter already requires literal source localization. Direct Phi scored 0.208, made 27/30 decisive calls and miscalled 2/21 gold non-met as met. Before simulated acknowledgement, neither primary arm was decisive in any case. The retained ledger gives counts by verdict and target. It cannot attribute all 36 contextually unverified Phi candidates to individual failure reasons or identify which raw exact matches survived context. Full confusion matrices, verdicts and denominators · [Original locked report](../evaluation/extraction-report.md)

## Method and annotation checks

An independent scorer reproduced all five confusion matrices, six-class F1 values and both paired intervals from the saved predictions. The Phi-minus-rules difference was −0.0175, with a 30-patient paired bootstrap 95% interval of [−0.0959, +0.0618]. The five-writing-family sensitivity interval was [−0.0587, +0.0111]. Each used 10,000 draws. The data do not establish a benefit for Phi. H1 missed its effect target and H2 missed the equal-or-better met-recall requirement. Zero observed false-met calls with no positive predictions yields no estimate of positive predictive value.

The audit matched the lock, historical code at `cc1bfc9`, validation score files, run-start record, row ledger, original aggregate and all source seals. The 24 development, 24 validation and 30 final cases had disjoint patients, episodes, document IDs, text hashes, writing families, periods and regimes. Gold spans matched the stored source and cutoff. Exact matching is one-to-one on scoped document and key with overlapping spans, normalized value/unit and candidate polarity and subject filters. It is a raw metric, with temporal, procedure and other contextual checks scored separately. The sealed status label and separate blinded source audit agreed on 30/30 (κ=1.00). The same implementer performed both passes. This measures repeat consistency, with no second-human or clinical validation and no separate fact-level agreement estimate. One target per case and five final writing families limit generalization. The original one-shot model inference was not repeated. [Protocol](../evaluation/protocol.md) · [Candidate lock](../evaluation/extraction-lock.json) · [Rubric](../evaluation/annotation_rubric.md) · [Seal](../evaluation/split-manifest.json)

## Retrieval, verification and latency

| Evaluation | Recall@1 | Recall@3 / @5 | MRR |
| --- | ---: | ---: | ---: |
| Validation BM25 | 17/23 | 23/23 and 23/23 | 0.870 |
| Validation, first three source-order windows | 20/23 | 23/23 and 23/23 within the three-window cap | 0.935 |
| Held-out BM25 | 23/28 | 28/28 and 28/28 | 0.911 |

The five held-out spans missed at rank one were all at rank two, inside both primary arms' inputs. No labeled span missed the retrieval cutoff. This establishes span availability on short synthetic records. It cannot test the retrieval ceiling on long, noisy records. Source order was an unranked capped comparator. The study did not measure an unrestricted full-note arm. Context and window-cap ablations tied on four validation targets. With decoding unconstrained, all four outputs failed schema. Q8 and the larger checkpoint lacked a feasible local run. Validation BM25 · Source-order output · [Model card and hardware](model-card.md)

The 24-target H4 study found **23/23** spans, **11/23** supported exact matches and **13/24** cases with supported candidates in both arms. Each arm produced 17 supported candidates. The paired recall change was 0 pp, bootstrap interval [0, 0] at this sample ceiling. Fixed retrieval took **0.92/1.57 ms** p50/p95. Bounded Phi planning took **6.77/9.22 s**, about **7,382×** median wall time. All 24 plans were admissible, with no primary-run fallback, scope failure or acknowledgement. Maximum planner use was five calls, two windows and 166 code points. The 60-second, six-call, five-window and 4,000-code-point limits and fallback also had deterministic controls. The live workbench uses fixed retrieval. [H4 report](../evaluation/evidence-agent-report.md) · Machine summary

Phi extraction took **14.07/20.42 s** p50/p95 on 28 successful final calls. Two of 30 hit the output cap and two citations failed exact localization among returned outputs. Direct classification took **1.39/3.17 s** on 30 completed calls. Contextual validation timing was **12.24/17.01 s** for Phi and **21.47/28.80 s** for Qwen. Single cold runs took 25.32 s for Phi and 31.25 s for Qwen, including 6.07 s and 7.65 s load respectively. These are local Apple M4 measurements. One cold sample per model cannot estimate cold tails. [Model sizes, timings and runner memory](model-card.md)

The controlled guards rejected all six shifted anchors and all 60 known-invalid full-context variants. The 60 variants share ten families. On the separate relief-subpredicate comparison, span-only gave 54/60 false promotions versus 0/60 with context. Both passed 10/10 positive controls. Decisive coverage fell from 64/70 to 10/70, so the coverage gate was missed. These are scoped defensive controls. They supply no independent-trial estimate of general unsafe output. [Evidence checks](evidence-verification.md) · [Challenge details](../evaluation/extraction-report.md)

## Operational consequences and correction

The workbench runs fixed BM25, deterministic templates, allowlisted structured fields where the immutable case fixture provides them, and the contextual verifier. It does not use the Phi extraction, direct classification, bounded planner or denial-risk models. Before extracted evidence can count in readiness, an assigned human must open its source and acknowledge it on the current case version. The server checks source identity, scope and contextual support again. A separate reviewer must approve the exact draft version and payload hash before a simulated submission. This independently checks the approval action and payload identity. It does not guarantee a second independent reading of each source or correct clinical interpretation. The static replay uses authored synthetic fixtures, including some structured evidence, so its success cannot validate general free-text extraction.

The original false met was operationally relevant because the verifier and template extractor shared the same lexical rule. A phrase asserting the same instrument matched inside an explicit denial. The mock workflow still required human acknowledgement and exact review, but a person could acknowledge an incorrectly supported suggestion. The behavior reproduced on newly written examples outside the benchmark. The fix prevents affirmative scale evidence from negated comparisons, tests legitimate positive controls, and rechecks affected older positive text evidence at read, review and draft time. An invalid old acknowledgement is withdrawn from current readiness, with the original database record and audit history preserved. The repair enforces source polarity on independently written fixtures. Prompts, model settings, benchmark labels and policy criteria stayed frozen. The revised candidate has no new held-out performance estimate. Measuring its accuracy would require a fresh prospective holdout. Other wording and composed requirements still need human review. Regression failure before correction · Legacy-record test · [Application review service](../src/before_care/api/workbench.py)

## Traditional ML

These are equally weighted fixed-regime means across 16 cells per extraction arm, with absolute in-regime AP and 95% Monte Carlo intervals. AP is stepwise average precision. The study used 100 replicates per cell, independently sampled 2,000/500/1,000 train/validation/test cases and 200/1,000 separately labeled shift-calibration/shift-test cases per replicate. Fictional payers, clustered repeat patients, two prevalences, two noise levels and two interaction strengths were simulated. Validation selected hyperparameters. No post-submission features were supplied. The observed-error arm used Phi's development-era validation error pattern. Shift adds 10 pp prevalence and halves checklist and interaction effects.

| Extraction | Model | AP [95% MC interval] | Brier in / shift / recalibrated | AP shift / recalibrated | Calibration slope in / shift / recalibrated |
| --- | --- | --- | --- | --- | --- |
| Error-free | Prevalence | .1764 [.1750, .1777] | .1397 / .2046 / .1951 | .2756 / .2756 | Undefined |
| Error-free | Checklist | .3086 [.3065, .3107] | .1274 / .2007 / .1903 | .3463 / .3452 | 1.004 / .521 / 1.276 |
| Error-free | Logistic | .4255 [.4231, .4279] | .1192 / .1983 / .1862 | .4025 / .4015 | .947 / .462 / 1.115 |
| Error-free | Histogram boost | .3979 [.3955, .4003] | .1222 / .2005 / .1876 | .3910 / .3898 | .825 / .402 / 1.290 |
| Observed-error | Prevalence | .1764 [.1750, .1777] | .1397 / .2046 / .1951 | .2756 / .2756 | Undefined |
| Observed-error | Checklist | .2124 [.2109, .2140] | .1381 / .2040 / .1953 | .2988 / .2914 | 1.067 / .541 / .454 |
| Observed-error | Logistic | .3199 [.3178, .3220] | .1306 / .2020 / .1913 | .3537 / .3487 | .721 / .363 / .737 |
| Observed-error | Histogram boost | .2988 [.2968, .3008] | .1334 / .2043 / .1920 | .3434 / .3387 | .558 / .283 / .567 |

The observed-error logistic-minus-checklist AP differences were +.0095 [.0084, .0105] with no modeled interaction and +.2054 [.2028, .2080] with strong interaction. Error-free gains were +.0292 [.0282, .0303] and +.2046 [.2022, .2070]. The error-free low-interaction contrast missed its target. The tie-sensitivity comparison reversed that small gain to −.0078. Largest paired AP MCSE was .00491. At threshold .20 and a 20% review cap, observed-error in-regime net benefit was .0063 prevalence, .0148 checklist, .0306 logistic and .0266 boost. AP under shift reflects the changed prevalence. Calibration deteriorated substantially even when AP rose, and 200-label recalibration improved logistic Brier but recovered its observed-error slope only to .737. These are properties of a fictional generator. The full tables include intervals, calibration intercept, review share and replicate dispersion for each of 32 cells, four methods and three phases. Complete metric CSV · [Design and paired contrasts](../evaluation/authorization-report.md) · Machine summary

## Financial simulation

Two thousand paired draws follow 240 episodes from 80 fictional members across 52 weeks. The documentation scenario moves the first-pass, recovered pend, recovered denial and unrecovered weights from 70/15/8/7% to 80/8/6/6%, adding ten minutes of labor per path at $40/hour. Recoverable paths use $1,000 allowed, 95/90/85% service completion, 97% paid-claim probability and 60% patient collection. The scenario holds conditional rates and lag assumptions constant between arms. Accumulators post sequentially and reset by service year. Dirichlet concentration 180, Beta concentration 120, shifted lognormal delays and 55% abandonment among unserved episodes at horizon are assumed inputs. The alternative copula has latent correlation .55 with matched marginals.

| Paired change | Independent-rate mean [95% MC interval] | Correlated-rate mean [95% MC interval] |
| --- | --- | --- |
| Combined receipts per episode | +$13.10 [$12.71, $13.49] | +$13.27 [$12.91, $13.62] |
| Payer cash per episode | +$11.23 [$10.91, $11.55] | +$11.33 [$11.04, $11.63] |
| Patient cash per episode | +$1.87 [$1.76, $1.99] | +$1.93 [$1.83, $2.03] |
| Served share | +1.49 pp [1.45, 1.53] | +1.49 pp [1.45, 1.53] |
| Abandoned share | −0.82 pp [−0.84, −0.79] | −0.82 pp [−0.84, −0.79] |
| Labor per episode | +$4.50 [$4.48, $4.51] | +$4.50 [$4.48, $4.51] |

The paired independent receipt differences had a simulated 5th/50th/95th percentile of **$0.03/$12.05/$28.61**. Those percentiles measure variation between forecasts, while the narrower MC interval measures precision of the simulated mean. Weekly cash percentiles are retained separately for payer and patient. The largest MCSE was $0.94 per episode and 0.076 pp served. In 3,584 independent-latent Sobol evaluations, the leading total-order indices for receipts were first-pass service .352 ± .061, denial recovery stick .163 ± .035 and first-pass payment .144 ± .033. For served share they were .431 ± .069, .227 ± .046 and the pend recovery stick .150 ± .034. The one-way 10th/90th percentile first-pass service change shifted cash by −$24.39/+$19.08 per episode and service by −2.78/+1.94 pp. The sensitivity estimates follow the chosen latent parameterization. All receipts and costs are simulated, with no implied clinical effect, savings or profit. Full forecast, weekly percentiles and sensitivity · [Forecast design](../evaluation/finance-design.json) · [Reference assumptions](../assumptions/facet-reference-v1.json) · [Documentation scenario](../assumptions/facet-documentation-scenario-v1.json)

## Security and remaining limits

| Bandit low finding | Count | Scope and residual implication |
| --- | ---: | --- |
| B311 weak RNG | 35 | Seeded synthetic generation, bootstrap and simulation. Live tokens use a separate cryptographic path. |
| B101 assert used | 3 | Evaluation locking and generator assertions. Python can omit assertions in optimized mode. |
| B404 subprocess import | 3 | Local validation and repository tools that spawn child processes. |
| B603 subprocess without shell | 3 | Fixed argument vectors in those tools. Inputs and tool provenance still matter. |
| B607 partial executable path | 2 | Local Java validator launch depends on a trusted PATH. |
| B405 XML standard-library import | 1 | Parse error type import. Workbook parsing uses defusedxml with DTDs prohibited. |

The scoped scans show zero medium or high Bandit results, zero Gitleaks matches, and zero known findings in the previously checked pinned dependency advisory feeds. The corrected candidate changed no locks. Defensive controls covered case and field authorization, CSRF and loopback restrictions, stale approval rejection, replay-safe receipts and ledger, structured pointer and quote integrity, scope and agent budgets, audit consistency and content handling. The evidence does not establish attack rates for novel or independent inputs. Direct local OS access, signing-key compromise, production identity and TLS remain outside the verified surface. [Security evidence and control map](security.md) · Exact Bandit findings

The corrected candidate passed 190 unit tests, 56 integration tests, 10,000 property examples, six frontend tests and four authenticated browser workflows. Base R4 validation passed on 405 bundles and rejected its negative control. The current and previous browser assets and ZIP match byte for byte. The release manifest binds corrected commit `3a2ee8829900ca7976b65144e46616a048eeff40` and new evidence. Its SHA-256 is `7b55d87df285b90d2d4d9979acc64b5b31be1b603bd1b97a166865bc2d772785`.

The product is synthetic and local only. The benchmark does not establish clinical accuracy, real payer prediction or rare-failure performance. The other research retains its negative findings for queue policy, small-group drift detection, and one-shot ESI transfer. Base FHIR R4 exports remain verified. The approved R18 exception defers PAS profile conformance and transport, executable DTR and Inferno testing. The release makes no certification or production-interoperability claim. BC-029, GitHub publication and Cloudflare deployment each remain pending. External expenditure was $0. [Research index](research.md) · [R18 decision](decisions/011-pas-validation-boundary.md)
