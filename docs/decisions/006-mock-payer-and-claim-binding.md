# ADR-006 — Durable mock receipts and actual-service reconciliation

Accepted November 24, 2026.

The workflow stores a canonical synthetic draft and its hash in the authorization request revision. The hash includes the exact case, procedure scope, document versions, reviewed evidence snapshot, policy, benefit and finance assumptions. The server compares the current basis during approval and submission. A separate human approver is required by default.

Bind a receipt key in the workflow transaction before a mock payer invocation. The local mock independently binds the key to one exact request version and couples the stored receipt with the deterministic outcome. Record submission before applying that outcome. Restart recovery reads the stored receipt and advances the original request. A timed-out request without a receipt needs an explicit retry with the existing key. Pends and denials may produce a newly approved revision. Reconsideration has distinct lifecycle events, with full case-facing integration pending.

Track a case's actual performed service independently. Claims reconcile the submitted member and coverage, service date, units, site, provider, laterality and levels against both records. An expired window blocks the simulated claim while preserving the actual service. Bind the exact reconciled claim and recheck it before simulated submission. Adjudication uses the accumulator's existing idempotent receipt to recover from an interrupted lifecycle write. Denied and ineligible claim lines have no modeled patient balance.

The project uses original administrative mismatch labels and consults external reason-code references as context. No real payer or X12 transaction is involved. The local test suite covers persistent retries, failures and scope mismatches at $0 external spend.
