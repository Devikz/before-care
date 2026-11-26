# Local security verification

The authenticated workbench binds to IPv4 loopback and accepts explicit synthetic fixtures. The local OS account holds the workspace and signing key. Use of the host account or direct database write access is outside the API trust boundary. The public-style preview is a separate browser-only build and serves precomputed cases, aggregate public statistics and fictional finance scenarios.

## Verified controls

| Scope | Evidence |
| --- | --- |
| Assigned-case and field separation (A01, A02, A11, A18, A30) | Case, notes, FHIR and finance routes apply role and object checks. Integration checks cover specialist isolation and the finance view. Candidate, evidence and document identities bind to the case snapshot. The static preview scan rejects local endpoint and model prompt markers. |
| Approval and lifecycle (A03–A07, A23, A24, A27, A28, A33) | Transactional tests cover illegal transitions, tampered or stale approval digests, concurrent writes, recovery and idempotent payer and ledger postings. Browser evidence covers a laterality mismatch and retry after correction. Date-bound policy and urgent manual routing tests passed. |
| Evidence and bounded input (A08–A10, A12, A13, A17, A22, A26, A31, A36) | Context and provenance tests cover fabricated or displaced spans, quote identity, negation, related persons, stale snapshots and contradictory sources. Typed policy predicates are data with a fixed operation set. Model tests cover unexpected fields, a wrong model digest, malformed local responses and the response size budget. Finance tests enforce integer-cent and probability domains. |
| Transport and local audit (A14–A16, A20, A29, A35) | Host, Origin, CSRF, role, idle expiration and session replacement assertions passed. SQLite triggers reject audit mutation. Signed checkpoints detect a stale restore. The enrolled public key can verify after private key loss. Request access logs are disabled and structured audit entries use an allowlist. |
| Browser and release (A19–A21, A25, A34) | Source quotations are React text nodes and DOM review found zero raw HTML insertion calls in application code. The smoke and four-case browser runs observed zero cross-origin requests. The repository index and exact static artifact inventory passed restricted-path, digest and credential checks. The former pytest pin served as a positive advisory control. |
| Bounded evidence agent (A32) | The current workbench has no agent tool surface. The isolated BC-023 experiment verified read-only scope, tool budgets and the fixed fallback. |

The local checks cover defensive authorization, provenance and content-handling invariants. They include source review and benign synthetic fixtures. The exercise did not run an exploit campaign. The 60 policy-context challenge inputs are correlated variants. The [locked extraction report](../evaluation/extraction-report.md) gives their counts, uncertainty and remaining semantic errors. They do not estimate a general security failure probability.

## Findings and fixes

- Both Python advisory tools found the known issue associated with pytest 9.0.2. The lock now pins 9.0.3. Re-audit reported zero findings in the updated Python and npm locks. pip-audit inspected 36 applicable pins with zero skips. npm audit reported zero advisories and 123 dependency entries.
- Bandit flagged three workbook XML parse sites and two dynamically built generator SQL queries. The pinned workbook now uses defusedxml with DTDs forbidden and parsed the original 96 retained groups. Generator writes use fixed statements and the DuckDB relation count API. The MVP Bandit scan had zero medium or high results. Its 43 low findings cover deterministic simulation RNG, development assertions, fixed-argument local tool invocations and a type-only XML standard-library import.
- Gitleaks reported zero matches in the local history scanned through the BC-017 commit and the three-file static build. The archive checker confirms the entry names, allowed file extensions, bytes and SHA-256 against the manifest. That MVP ZIP contained three manifest-listed preview assets. Workbench screenshots, downloads, exports and private material stay in local ignored storage.
- CodeQL was outside this local run. GitHub's documented CLI eligibility depends on a qualifying repository or license. No hosted checks ran. See the [official CLI eligibility notes](https://docs.github.com/en/code-security/concepts/code-scanning/codeql/codeql-cli).
- A user who controls the database and signing key can recreate a signed chain. Keep verified checkpoints independently from the working database for restore comparison. Local HTTP uses application restrictions and a loopback bind. Production IAM, TLS, operator audit and security review are separate requirements.

## Reproduce

Use the local tool versions in the [source register](source-register/manifest.json). Run Gitleaks 8.30.1 on Git history and the exact preview directory with redaction. Run Bandit 1.9.4 on `src scripts`. Run pip-audit 2.10.1 on an exact `uv export --locked --all-groups --no-emit-project` requirements file, and OSV-Scanner 2.7.1 against both locks. Run npm audit with `--package-lock-only`. The advisory lookups transmit dependency metadata. Scanner reports, results for the original pin and the matched updated-lock reports are retained under `artifacts/security/`. Run `make preview-package` to reproduce the archive inventory, and run the regression targets recorded in the checklist.

## Integrated candidate

The final scoped scan covered application code, research and scripts. Bandit reported 47 low findings and zero medium or high findings. Review covered seeded simulation randomness, development assertions, fixed local process calls, and the XML exception type import. Gitleaks reported zero leaks in the 34-commit application history and the five final static files. The exact archive was extracted and checked against the manifest. Transfer-only charts, weights, private inputs, the local KFF extracts and workbench credentials are outside that inventory.

pip-audit checked 73 applicable Python pins with zero skips and no advisories. OSV checked 75 uv, 123 app npm and 133 isolated Wrangler entries with no advisory matches. Both npm scans reported zero findings. The positive Schemathesis test generates 60 valid pagination examples over a disposable authenticated queue and checks bounded inputs, schema-valid responses and returned rows. The role and workflow integration suite covers the remaining exercised API boundaries. Records are retained under `artifacts/release`.

The signed policy and checkpoint limits remain those described above. Chrome verified the static Content Security Policy, click protection, no-referrer, local cache rules and detached default CORS header in the Pages emulator. The local release summary records the exact archive reviewed.

## Final local recheck

The November 25 interface candidate repeated the scoped history and both-build Gitleaks scans with zero findings. Bandit reported 47 low findings, zero medium or high findings and zero scan errors across app, scripts and evaluation. The dependency locks retained zero known findings in the same checked OSV, npm and PyPI advisory feeds. The exact static archive contains five allowlisted assets, including its notices. The responsive browser audit observed no unexpected requests or CSP events. The authenticated browser runs verified 289 hash-chained audit events from the isolated test workspace and exact role-scoped workflows, including both export types. The release manifest lists each scanner and browser evidence file and its digest. Local-only operating assumptions and checkpoint signing are documented above.

## Enterprise candidate recheck

The enterprise permission layer denies unsupported roles, checks the current account and assignment at the API boundary and verifies both again inside workflow transactions. The six-role integration tests cover direct requests, unrelated cases, field disclosure, independent clinician and draft approval, administration attempts, account and assignment revocation, and the legacy account migration. Billing receives a limited service and reconciliation projection. Management receives aggregates. Administrative operations omit notes and add audit events. [Complete permission and test matrix](permissions.md)

- Gitleaks found zero matches across the 43 source commits and both exact browser builds. The archive restricted-content check passed. Private account credentials are stored with mode 0600 and omitted from the release artifacts. History · Public assets · Workbench assets
- Bandit reported 47 low findings, zero medium or high findings, and zero scan errors. The 47 include 35 non-cryptographic random calls in simulation or input generation, three subprocess imports, three fixed local subprocess invocations, two executable path checks, three assertions and one XML exception-type import. Bandit report
- The fresh advisory checks covered 73 pinned Python packages, 123 application npm entries and 133 Pages emulator npm entries. They reported zero known advisories at the time of the scan. Python · Application · Emulator
- Chrome covered all six role workspaces, separation of duties, an actual-versus-billed mismatch and restored ledger display. No cross-origin requests or unexpected CSP events appeared in the responsive run. The disposable workflow workspace verified 296 audit events. Browser gallery results · Audit verification

This remains a loopback deployment under one trusted host operator. Production identity management, TLS, external payer and EHR connections and regulatory assurance remain outside the local demonstration.

## Retest after the final usability refinement

The refinement reuses the existing authenticated projections and transactions. The role, separation-of-duties, session and field-scope regressions passed. The public capability reference is checked against the canonical grants and the authenticated matrix reads the existing administrator endpoint. Local Gitleaks again reported zero source-history or build matches. Bandit remained at 47 low findings and zero medium or high findings. Both dependency locks were verified unchanged. Source scan · Bandit report · Workflow evidence
