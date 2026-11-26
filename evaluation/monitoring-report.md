# Synthetic monitoring, drift and detection power

Each cell used 2,000 independent seeded trials and two fixed groups of five-person clusters. Outcomes used an ICC of 0.05. The target absolute gap was five points from 20%, and the input shift was 0.30 standard deviations.

## H9 when both effects are present

| Participants per group | Gap detected (95% MC interval) | Drift detected (95% MC interval) |
| ---: | ---: | ---: |
| 200 | 14.15% [12.7, 15.8] | 13.75% [12.3, 15.3] |
| 250 | 16.50% [14.9, 18.2] | 17.45% [15.8, 19.2] |
| 800 | 52.50% [50.3, 54.7] | 54.65% [52.4, 56.8] |
| 1,590 | 85.80% [84.2, 87.3] | 89.90% [88.5, 91.2] |
| 2,400 | 96.05% [95.1, 96.9] | 98.30% [97.6, 98.8] |

The design calculation was 1,325 independent participants per group and 1,590 after clustering. The approximate 80%-power gap with 250 per group was 13.32 points. In the prespecified grid the first disparity-only gap with point-estimate power above 80% was 15 points for both 200 and 250 per group.

The disparity statistic uses one mean per cluster with a two-sided Welch test. The drift statistic uses one independent observation per cluster and a two-sided asymptotic KS test. Holm controls the two comparisons at familywise 0.05. Intervals are exact binomial Monte Carlo intervals.

## All simulation cells

| Participants per group | Gap (pp) | Shift (SD) | Disparity rejections | Drift rejections | Any rejection |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 200 | 0.0 | 0.00 | 43 | 61 | 96 |
| 200 | 0.0 | 0.30 | 34 | 286 | 313 |
| 200 | 5.0 | 0.00 | 251 | 57 | 294 |
| 200 | 5.0 | 0.30 | 283 | 275 | 495 |
| 250 | 0.0 | 0.00 | 56 | 41 | 96 |
| 250 | 0.0 | 0.30 | 49 | 307 | 340 |
| 250 | 5.0 | 0.00 | 314 | 53 | 349 |
| 250 | 5.0 | 0.30 | 330 | 349 | 597 |
| 800 | 0.0 | 0.00 | 58 | 40 | 93 |
| 800 | 0.0 | 0.30 | 72 | 978 | 996 |
| 800 | 5.0 | 0.00 | 960 | 90 | 980 |
| 800 | 5.0 | 0.30 | 1050 | 1093 | 1450 |
| 1590 | 0.0 | 0.00 | 51 | 32 | 82 |
| 1590 | 0.0 | 0.30 | 100 | 1728 | 1732 |
| 1590 | 5.0 | 0.00 | 1600 | 92 | 1608 |
| 1590 | 5.0 | 0.30 | 1716 | 1798 | 1938 |
| 2400 | 0.0 | 0.00 | 48 | 47 | 91 |
| 2400 | 0.0 | 0.30 | 101 | 1917 | 1917 |
| 2400 | 5.0 | 0.00 | 1880 | 115 | 1880 |
| 2400 | 5.0 | 0.30 | 1921 | 1966 | 1997 |
| 200 | 7.5 | 0.00 | 514 | 63 | 550 |
| 200 | 10.0 | 0.00 | 866 | 92 | 897 |
| 200 | 12.5 | 0.00 | 1274 | 78 | 1287 |
| 200 | 15.0 | 0.00 | 1611 | 90 | 1618 |
| 200 | 17.5 | 0.00 | 1812 | 107 | 1814 |
| 200 | 20.0 | 0.00 | 1919 | 113 | 1922 |
| 250 | 7.5 | 0.00 | 648 | 43 | 668 |
| 250 | 10.0 | 0.00 | 1068 | 60 | 1085 |
| 250 | 12.5 | 0.00 | 1487 | 82 | 1497 |
| 250 | 15.0 | 0.00 | 1727 | 62 | 1729 |
| 250 | 17.5 | 0.00 | 1918 | 84 | 1919 |
| 250 | 20.0 | 0.00 | 1978 | 83 | 1978 |

## H6 on the already locked authorization experiment

| Extraction | In-regime slope | Shift slope | Slope after 200 separate labels | H6 restoration gate |
| --- | ---: | ---: | ---: | --- |
| error free | 0.947 [0.941, 0.953] | 0.462 [0.457, 0.466] | 1.115 [0.963, 1.267] | missed |
| observed error | 0.721 [0.712, 0.730] | 0.363 [0.356, 0.370] | 0.737 [0.501, 0.974] | missed |

The shifted model used the untouched shifted test cohorts. Calibration parameters were fitted on exactly 200 separate target-regime labels in each replicate. Reported slope intervals describe Monte Carlo precision pooled equally across the 16 regime cells in each arm. The observed deterioration met the first H6 criterion. Mean restoration missed the registered range in both arms. The original model and application rules are unchanged.

## Evidence-safety interpretation

The independent zero-event design calculation gives a one-sided 95% bound of 4.87% for a hypothetical 60 independent trials. An upper bound of 1% after no events requires 299 trials. The prior 60 source-context variants share ten construction families. The observed contextual count was 0/60, and 54/60 for the span-only guard. These observed fixture counts support no independence-based security bound. See the [evidence verification report](extraction-report.md).

This experiment measures detection under deliberately planted distributions. It provides no real-world disparity prevalence or evidence of clinical equity.

Raw p-value archive SHA-256 `bd570917f511bff9dfef708edc58b3f5c1eacc0a40b5e503292312b202173950`. Design SHA-256 `5fdb44c156f509e12b14e079318df8f5585548af3c204480b15ab86a6c29069c`.

Run `make monitoring-study MONITORING_STUDY_OUT=<fresh-local-directory>` after reproducing the [authorization study](authorization-report.md). Verify with `uv run --locked --group research python evaluation/verify_monitoring_study.py`. Full cell intervals and the figure are under `artifacts/research/monitoring-primary/`.
