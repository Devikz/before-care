# ADR-005 — Exact-cent finance and replayable accumulator corrections

Accepted November 24, 2026.

The local implementation uses SQLite for a separate member–plan–benefit-year ledger. Immutable receipts include allocation changes. Server-side posting checks claim-line uniqueness and the expected balance revision in one transaction. Replayed receipts follow adjudication time plus immutable event ID, with reversal removing the original allocation and recording downstream corrections. The yearly opening records immutable plan terms and start balances for this synthetic product.

Use integer cents for cost sharing and 50-digit Decimal precision for expected cash and present value across paths. Round line coinsurance and public financial totals half up. Calculate contrasts before cent rounding. Keep service completion, claim payment, patient collections, labor and variable delivery cost independent in the output. The formulas and CLI are in [finance methods](../finance_methods.md).

A mutable balance alone could not reproduce out-of-order or reversed receipts. An event store without transactional idempotency could allow duplicate postings. The local ledger verifies both properties with disposable SQLite tests. Hypothesis 6.151.9 is pinned as a development dependency for exact-cent and scenario invariants. The scope and dependencies incur $0 external service spend.
