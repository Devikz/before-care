# Enterprise permissions

The authenticated workbench uses six exclusive employee roles. The active role belongs to the signed-in account. A local request has to pass the role check, the active-account check and, for case operations, the current assignment. Source, billing, report and export endpoints have their own field and phase boundaries. The public selector uses synthetic replay state in one browser.

| Operation | Specialist | Clinician | Reviewer | Billing and finance | Management | Administrator |
| --- | --- | --- | --- | --- | --- | --- |
| Assigned authorization queue, case and scoped history | Yes | Yes | Requests with a draft history | Billing projection only | — | Assignment identifiers only |
| Original note, structured evidence review and source view | Yes | Yes | Confirmed supporting excerpts and field references | — | — | — |
| Resolve, find evidence, create from an existing assigned request | Yes | — | — | — | — | — |
| Route an unresolved case for manual verification or return to its review state | Yes | Yes | Return draft for revision | — | — | — |
| Confirm source meaning and close the evidence gate | — | Yes | — | — | — | — |
| Prepare, submit, recover, track simulated authorization and payer responses | Yes | Read assigned results | Assigned review history | Authorization summary after approval | — | — |
| Return or approve the exact pending draft | — | — | Yes, with assignment and separate identity | — | — | — |
| Schedule and record the performed service fixture | Yes | — | — | Read billing projection | — | — |
| Reconcile, submit and adjudicate the simulated claim | — | — | — | Yes, assigned and in billing stage | — | — |
| Case finance estimate | Yes | — | — | Yes, assigned and in billing stage | — | — |
| Authorization and adjudication FHIR R4 download | Yes, assigned | — | — | — | — | — |
| Public statistics, synthetic aggregate operations and research | Yes | Yes | Yes | Yes | Yes | Yes |
| Register non-admin identities, update role and activation, manage assignments | — | — | — | — | — | Yes |
| Queue settings and signed policy activation | — | — | — | — | — | Yes |
| Case audit | Assigned | Assigned | Assigned review history | — | — | Administrative events only |

An em dash indicates a denied operation. The [server capability registry](../src/before_care/api/permissions.py) defines the grants. Workflow transitions also validate role, active account, and assignment inside the writer transaction. The canonical state table retains the historical standalone workflow modes used by offline tests. The live workbench adds the exclusive employee checks at the API and transaction boundary.

The authenticated Permissions page reads the canonical capability grants through the administrator endpoint. The offline page labels its controls as simulated and uses a read-only export of the same grants. `make local-api-contracts-check` compares the export with the server definitions. The display distinguishes allowed workspace access, limited access with case or stage scope, and restricted operations.

## Data and identity boundaries

- Billing receives a typed view with case reference, service code, site-specific measurements needed for reconciliation, authorization window, and allowed financial metrics. Account data, full notes, source text, patient identifiers, hashes and clinical events are outside the billing response.
- Management receives aggregate counts and labeled research and forecasts. Administrator views show account identities, assignment identifiers, signed policy metadata and redacted administrative events. Administrative changes append actor, target, action and outcome.
- Clinical confirmation requires an assigned clinician, the current source view and explicit attestation. Confirmed source evidence is bound to its fact digest. The authorization reviewer sees evidence already confirmed, and approves the exact draft hash and version. The draft preparer and its clinical confirmer cannot approve it through a role change.
- Role changes revoke all stored sessions and clear old assignments. Account disable revokes sessions. Assignment revocation takes effect on the next request and is checked again for transactional workflow actions. An administrator cannot update an administrator's role or activation. Registering a new identity allocates an inactive account. The local operator provisions credentials privately.
- The workbook, local records and test credentials remain on loopback. Public assets contain only reviewed synthetic data, permitted aggregate statistics and display summaries.

## Verification matrix

| Boundary | Evidence |
| --- | --- |
| Six-role access, anonymous access, cross-case source path and FHIR denial | [Enterprise API regression](../tests/integration/test_enterprise_permissions.py) · [Existing local API regression](../tests/integration/test_local_api.py) |
| Separate clinical and exact reviewer decisions, payload binding, timeout and claim integrity | [Workflow tests](../tests/integration/test_workflow.py) · [Local API workflow](../tests/integration/test_local_api.py) |
| Billing projection, unrelated case denial and administrator controls | [Billing and six-role API regression](../tests/integration/test_enterprise_permissions.py) · [Full case regression](../tests/integration/test_local_api.py) |
| Role/account revocation, assignment removal, privilege attempts and retained audit | [Enterprise API regression](../tests/integration/test_enterprise_permissions.py) |
| Host, Origin, CSRF, session limits and tamper evidence | [Local API regression](../tests/integration/test_local_api.py) · [Security report](security.md) |
| Public role switching, isolated demo changes and browser reset | [Static browser suite](../frontend/e2e/preview.spec.ts) |
