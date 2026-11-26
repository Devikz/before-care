# Staffed authorization queue simulation

The SimPy study ran 200 matched workloads across three dispatch policies. Each policy saw 288,925 accrued synthetic requests, including 268,752 reviewable cases. Unreviewable requests went to manual review (20,173).

| Policy | Eligible deadline misses | Urgent p95 wait | Expedited p95 wait | Routine p95 wait |
| --- | ---: | ---: | ---: | ---: |
| Eligible FIFO | 35,118/268,752 (13.07%) | 35.3 h | 43.9 h | 68.6 h |
| Urgency and deadline | 36,286/268,752 (13.50%) | 35.2 h | 43.8 h | 68.8 h |
| Urgency, deadline and gap | 36,462/268,752 (13.57%) | 35.2 h | 43.8 h | 68.9 h |

| Policy versus eligible FIFO | Missed deadline difference (pp) | Urgent p95 difference (h) | Expedited p95 difference (h) | Routine p95 difference (h) |
| --- | ---: | ---: | ---: | ---: |
| Urgency and deadline | +0.433 [+0.382, +0.485] | -0.056 [-0.121, +0.010] | -0.084 [-0.159, -0.009] | +0.263 [+0.120, +0.405] |
| Urgency, deadline and gap | +0.498 [+0.445, +0.552] | -0.079 [-0.156, -0.002] | -0.082 [-0.163, -0.001] | +0.363 [+0.214, +0.512] |

Observed H8 point estimates missed the combined deadline and upper-tail wait gate. Brackets give paired 95% Monte Carlo intervals across replications.

## Cumulative incidence through 30 days

| Policy | Urgency | Eligible | Served | Abandoned | Denied | Manual escalation |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Eligible FIFO | urgent | 16,049 | 42.3% | 15.4% | 4.0% | 38.3% |
| Eligible FIFO | expedited | 48,305 | 58.8% | 23.2% | 5.5% | 12.6% |
| Eligible FIFO | routine | 204,398 | 60.5% | 33.3% | 5.5% | 0.7% |
| Urgency and deadline | urgent | 16,049 | 42.3% | 15.4% | 4.0% | 38.3% |
| Urgency and deadline | expedited | 48,305 | 58.8% | 23.2% | 5.4% | 12.5% |
| Urgency and deadline | routine | 204,398 | 60.5% | 32.6% | 5.5% | 1.4% |
| Urgency, deadline and gap | urgent | 16,049 | 42.4% | 15.4% | 4.0% | 38.2% |
| Urgency, deadline and gap | expedited | 48,305 | 58.8% | 23.2% | 5.5% | 12.5% |
| Urgency, deadline and gap | routine | 204,398 | 60.4% | 32.6% | 5.5% | 1.5% |

Aalen-Johansen curves treat served, abandonment, final denial and manual escalation as competing events. Administrative follow-up censors unresolved episodes. Curves are averaged over the matched replications. The plotted measure is incidence of served care, with separate urgency panels.

## Design and limits

After a 30-day warm-up, 90 days of arrivals accrued with 30 additional days of follow-up. Background demand continued. Three simulated reviewers worked weekdays from 08:00 to 17:00. Work in progress paused outside these hours. Matched arms received the same case arrivals, documentation delay, review durations, deadlines, patience and post-review outcomes.

Every policy selects from the highest clinician-set urgency among eligible waiters. The FIFO arm uses eligibility time within that stratum. Deadline uses the assigned deadline. The gap policy advances the deadline score by up to 10 hours for documented gaps. The eligible wait limit triggers manual escalation. This bound starts at eligibility. Request-level p95 also includes time awaiting documentation and can exceed the eligible wait limit. The case inputs contain no payment or payer-based priority data.

The deadline measure records whether the case became ready by its internal due time. Its denominator includes every reviewable accrual case, including those with a later manual or competing exit. Wait ends at first review or the observed exit for a case that never starts. Reported p95s are the mean replicate p95s. These are study definitions under the fictional calendar. Results provide no real waiting-time or staffing forecast.

Raw results SHA-256 `8311c03b4411d37edfc34a744e451d573b71e0e30934447efe5e170c1cca884b`. Design SHA-256 `60353d3028ecfbe958ee082718f88d586604f172857cfd373f615dcceaed63bf`.

Run `make queue-study QUEUE_STUDY_OUT=<fresh-local-directory>` and `uv run --locked --group research python evaluation/verify_queue_study.py`. Results and the plot are in `artifacts/research/queue-primary/`. See the [fixed design](queue-design.json).
