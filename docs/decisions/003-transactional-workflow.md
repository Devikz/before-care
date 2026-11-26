# ADR-003 — Shared transition table and SQLite workflow

Accepted November 24, 2026.

Use the versioned JSON in `lifecycle/transitions.json` as the single lifecycle definition. The local boundary loads and validates its states, events, role restrictions, draft guards, and recovery choices before accepting commands. Any browser replay consumes the same table. Ambiguous or unsupported coverage goes to manual review.

Use WAL and foreign keys on local SQLite connections. Each state change checks the caller's expected row version and atomically appends an event with any draft-revision or approval side effects. Store draft revisions and approvals independently of the current case and keep their rows immutable. Revisions clear the active binding. Submission requires the current approved hash and version. Authorization and claim gates use separate events. API orchestration will provide authenticated actors and the verified predicate/reconciliation inputs.

Manual review returns through an explicit authorized event to the recorded earlier state. After a failure during submission, the transaction requires a reconciled outcome to resume. It proceeds to submitted or back to human approved according to that outcome. Mock receipt retrieval, idempotency and exact canonical payload assembly are BC-007 responsibilities. The initial storage module does not call any payer.

A second lifecycle in the browser or in an agent framework would create inconsistent transition rights. Persisting all states and events in one transaction prevents partial progression after a failure. Eighteen SQLite integration tests cover the foundation at zero external service spend.
