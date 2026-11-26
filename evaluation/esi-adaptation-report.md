# ESI rules adaptation

Only the adapted parser and its separate comparison cohort enter this report. The primary transfer scores remain in the [transfer report](esi-transfer-report.md). Both arms used the same retrieved chart windows, exact source references and requirement predicates with simulated evidence acknowledgement. The research adapter adds explicit imaging concordance, duration normalization, named baseline instruments, order guidance, reconciled frequency and measured prior response. It abstains on unsupported contexts and preserves explicit ranges.

| Result on 18 paired synthetic cases | Frozen facet | ESI adapter |
| --- | ---: | ---: |
| Six-class status macro-F1 | 0.111 | 0.362 |
| Retrieved gold spans | 14/14 | 14/14 |
| Exact fact matches | 1/14 | 8/14 |
| Recall among gold met | 1/6 | 4/6 |
| Decisive cases | 1/18 | 8/18 |
| False met among gold non-met | 0/12 | 0/12 |
| False met among predicted met | 0/1 | 0/4 |

The paired gain was **+0.251** (case-clustered percentile 95% interval **+0.128 to +0.355**, 10,000 resamples). The adapter's own macro-F1 interval was 0.230 to 0.452. Missing class contributions use the same fixed six-class scoring as the transfer. Zero observed false-met in this small, synthetic cohort provides limited information on rates. The adapter missed half the cases as decisive outcomes and the scoring covers selected single requirements. The same implementer authored and separately source-audited the chart labels. The adapter stays outside the workbench, as does the ESI policy.

The 18-case cohort was sealed with the 30-case transfer set. The adapter was configured on six separate development cases after the transfer run and committed before scoring the adaptation cohort. Commit `194ae24` fixed adapter SHA-256 `3ae47cca407df5415dacedb889551bba02a7e15c1493a8772a654fe1d03e8713`. Raw SHA-256 `02deba86e9db87ac5f74702313def6714533d1f472b45330f8095f3b737c6485`. Summary SHA-256 `4255eec43011f51258c1f766df635991198e8e5be6c91d3192fed123a3ca8b9e`. Local commands are `PYTHONPATH=src uv run python evaluation/esi_adaptation.py --verify-development` and `PYTHONPATH=src uv run python evaluation/esi_adaptation.py`. The latter uses only the separately sealed adaptation cohort; it does not evaluate the transfer set.
