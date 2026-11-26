# Before Care architecture

The replay and workbench share presentation conventions and domain fixtures. They have separate builds and distinct trust boundaries.

```mermaid
flowchart LR
  Offline["Offline React replay"] --> Fixtures["Curated synthetic cases"]
  Offline --> Calculator["TypeScript finance scenarios"]
  Offline --> CMS["Approved CMS aggregate"]
  Workbench["Authenticated React workbench"] --> API["Loopback FastAPI"]
  API --> Evidence["Scoped evidence and dated policy"]
  API --> Workflow["Lifecycle, mock payer and claims"]
  API --> Finance["Exact-cent adjudication"]
  API --> Atlas["Attributed aggregate atlas"]
  Evidence --> Store["SQLite and signed checkpoints"]
  Workflow --> Store
  Finance --> Store
  Research["Offline generator and evaluation"] --> Reports["Measured reports and exported findings"]
  Reports --> Offline
  Reports --> Workbench
```

## Authorization and money

Policy resolution uses the intended service date, benefit evidence and the signed policy version. Evidence binds to case, source version, hashes and reviewed spans or structured fields. The specialist prepares the draft and a reviewer approves its exact version and hash. Edits advance the draft and invalidate the previous approval.

The canonical [transition table](../lifecycle/transitions.json) governs transaction and retry eligibility. Mock payer responses carry auditable idempotency keys and constraints. After a service is recorded, reconciliation compares the performed and billed service with the active simulated authorization. An eligible posting writes the exact-cent allocation and accumulator update in one transaction. Forecast assumptions, payer receipts, patient collections and served share have distinct meanings.

## Storage and verification

Local login, sessions, scope checks, signed policy activation and an append-only audit chain protect the workbench boundary. Verified checkpoints provide a restore reference. The replay uses precomputed source evidence and transitions and stays usable without a network connection.

Synthetic generation records layer and split provenance. Aggregate statistics retain publisher, population and denominator definitions. Local open-weight inference, the evidence planner and the ESI transfer adapter support offline experiments. The workbench uses fixed retrieval and manual source acknowledgement. [Research results](research.md) describe the experiments and [ADRs](decisions/README.md) record the engineering boundaries.
