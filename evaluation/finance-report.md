# Paired cash and access forecast

The simulation used 2,000 paired runs of 240 synthetic episodes across 80 fictional members and two benefit variants. Cash totals reflect 52 forecast weeks. The maximum Monte Carlo standard error (MCSE) was **$0.94 per episode** for combined receipts and **0.076 percentage points** for served share.

| Rate dependence | Assumptions | Payer cash per episode | Patient cash per episode | Served | Abandoned | Labor per episode |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| independent | reference | $637.08 | $121.49 | 86.87% | 7.23% | $20.99 |
| independent | documentation | $648.31 | $123.36 | 88.36% | 6.42% | $25.49 |
| correlated | reference | $637.64 | $121.85 | 86.91% | 7.21% | $20.99 |
| correlated | documentation | $648.97 | $123.79 | 88.40% | 6.39% | $25.49 |

| Rate dependence | Paired receipts per episode (95% MC interval) | Paired served change (95% MC interval, pp) |
| --- | ---: | ---: |
| independent | +$13.10 [+$12.71, +$13.49] | +1.49 [+1.45, +1.53] |
| correlated | +$13.27 [+$12.91, +$13.62] | +1.49 [+1.45, +1.53] |

The weekly cash figures show the simulated 5th, 50th and 95th percentiles for each payer and patient series. These bands describe variation across simulated forecast realizations. The table intervals describe precision of the paired mean.

## Sensitivity

SALib used 256 base Sobol draws and 3,584 evaluations. Each estimate averaged three fixed event draws. The factors are independent uniform coordinates transformed into Dirichlet sticks and Beta conditional rates. The study also varied one coordinate at a time between its 10th and 90th percentiles.

| Metric | Leading independent latent | First-order index | Total-order index (95% bootstrap half-width) |
| --- | --- | ---: | ---: |
| total cents per episode | first pass service | 0.349 | 0.352 ± 0.061 |
| total cents per episode | denial recovered probability stick | 0.178 | 0.163 ± 0.035 |
| total cents per episode | first pass claim | 0.150 | 0.144 ± 0.033 |
| served share | first pass service | 0.451 | 0.431 ± 0.069 |
| served share | denial recovered probability stick | 0.264 | 0.227 ± 0.046 |
| served share | pend recovered probability stick | 0.125 | 0.150 ± 0.034 |

The correlation check uses a Gaussian copula with 0.55 latent correlation between conditional rates and retains the same marginals. It uses the same event streams as the independent run. The reported Sobol indices apply to the independent latent design.

## Design and limits

Path weights have Dirichlet concentration 180. Conditional Beta rates use concentration 120. These spreads are scenario assumptions. Event random streams are separate from the parameter streams and shared across both scenarios. Positive delays use shifted lognormal draws around the assumption file medians. The 52-week boundary censors receipts after week 52. An assumed 55% of episodes unserved at the horizon are assigned modeled abandonment.

Eligible adjudications update the original production benefit allocation sequentially by simulated posting time. The accumulator key uses the service year. Each member may post multiple claims. The reference independent arm averaged 56.9 repeated same-year postings and $442.65 of cash after the reporting horizon across the cohort.

Results describe the fictional scenarios. The model estimates cash receipts and access under the stated assumptions. It does not estimate measured savings, profit or clinical outcomes.

Design SHA-256 `9ae714d1a192e44289c394a21432bf2c0d8b3a044a32b412cad7454fc84212e9`. Raw paired run SHA-256 `fcd288d290f1aff99bbcd14918bc6302eee18b62e7d08ba15312cbf9c287eb80`.

Run `make finance-study FINANCE_STUDY_OUT=<fresh-local-directory>`. Verify with `PYTHONPATH=src uv run --locked --group research python evaluation/verify_finance_forecast.py`. The machine summary and figures remain under `artifacts/research/finance-primary/`.
