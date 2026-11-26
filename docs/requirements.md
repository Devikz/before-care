# Requirement traceability

Requirement wording and acceptance gates appear in Appendix A Section 05.
Implementation status is maintained in the canonical progress checklist.

| Requirement | Tier | Implementation checklist | Paths / evidence | Status / exception |
| --- | --- | --- | --- | --- |
| R01 | P0 | BC-003, BC-012, BC-017 | src/before_care/episodes.py, tests/unit/test_contracts.py | Episode contract and final 405-bundle base R4 regression verified, including five new downloads and the rejected required-field control. |
| R02 | P0 | BC-002, BC-005 | coverage.py, tests/unit/test_coverage.py, ADR-001 | Verified |
| R03 | P0 | BC-002, BC-003, BC-005 | policy/bundles, policy_contracts.py, tests/unit/test_predicates.py | Verified with signed policy activation and rollback |
| R04 | P0 | BC-013, BC-014, BC-015 | src/before_care/extraction, evaluation/extraction-report.md, docs/model-card.md | Fixed retrieval and local experimental inference verified. Contextual verification and explicit clinician confirmation are required in the workbench. |
| R05 | P0 | BC-005, BC-014 | core/predicates.py, frontend/src/LocalWorkbench.tsx, scripts/verify_local_workflow.mjs | Six typed statuses and versioned evidence drawer verified through the local workflow. |
| R06 | P0 | BC-005, BC-014 | core/predicates.py, frontend/src/LocalWorkbench.tsx, tests/unit/test_predicates.py | Neutral readiness, review gaps and manual review verified. |
| R07 | P0 | BC-006 | core/finance.py, docs/finance_methods.md, tests/property/test_finance_properties.py | Scenario estimates and CLI verified |
| R08 | P0 | BC-004, BC-007, BC-016 | lifecycle/transitions.json, storage/workflow.py, tests/integration/test_authorization.py, tests/integration/test_workflow.py | Transactional exact-payload approval, separate clinician and authorization reviewer identities and restart/recovery verified through the API and browser. |
| R09 | P0 | BC-007, BC-016 | mock_payer/gateway.py, tests/integration/test_authorization.py | Deterministic local outcomes and receipts verified |
| R10 | P0 | BC-007, BC-017 | core/authorization.py, services/authorization.py, tests/integration/test_authorization.py | Actual service and submission reconciliation verified |
| R11 | P0 | BC-016, BC-018 | docs/security.md, docs/permissions.md, tests/integration/test_enterprise_permissions.py | Verified six local roles, assignment and field scope, account revocation, session boundaries and audit |
| R12 | P0 | BC-009, BC-012 | data/public_metrics, docs/atlas_methods.md, tests/unit/test_atlas.py | Four attributed aggregate reporting sources in the workbench. The browser-only archive includes the cleared CMS source. Responsive testing verified the visible reporting period and available numerator and denominator. |
| R13 | P0 | BC-008, BC-010, BC-012, BC-015 | evaluation/split-manifest.json, evaluation/extraction-report.md, scripts/verify_benchmark.py | Preregistered with sealed final evaluation. A single implementer performed the separate blinded source audit under the Appendix A §09 fallback. The extraction report discloses the lack of a second reviewer and the remaining labeling uncertainty. |
| R14 | P0 | BC-011, BC-017, BC-028 | frontend/src, frontend/e2e/preview.spec.ts, scripts/verify_enterprise_views.mjs | Chrome function, keyboard and accessibility probes passed on the exact candidate across five widths. |
| R15 | P0 | BC-012, BC-015, BC-018, BC-019 | evaluation/data-card.md, docs/mvp-local.md, docs/generator-card.md, docs/model-card.md | Locked clean offline rebuild reproduced both asset trees, the five-file preview ZIP and its manifest byte for byte. |
| R16 | P1 | BC-020 | evaluation/authorization-report.md, evaluation/authorization-design.json | Verified 32 design cells at the MCSE tolerance. H5 support varied across extraction arms. |
| R17 | P1 | BC-021 | evaluation/finance-report.md, evaluation/finance-design.json, evaluation/verify_finance_forecast.py | Verified 2,000 paired scenarios, independent-latent Sobol and alternate dependence. |
| R18 | P1 | BC-022, BC-027 | [Focused assessment](r18-interoperability.md), evaluation/validate_pas_profiles.py, tests/unit/test_pas_study.py, [ADR-011](decisions/011-pas-validation-boundary.md) | **Approved scope exception, 2026-11-25.** Retain the verified synthetic base R4 authorization and adjudication exports. PAS conformance and transport, executable DTR integration and Inferno testing are deferred. Original and subsequent evidence retained. |
| R19 | P1 | BC-023 | evaluation/evidence-agent-report.md, tests/unit/test_evidence_agent.py | Read-only experiment verified. H4 missed recall and latency targets. Fixed retrieval remains active. |
| R20 | P1 | BC-024 | evaluation/queue-report.md, evaluation/queue_study.py | Verified hard urgency and competing outcomes over 200 matched workloads. H8 missed its gate. |
| R21 | P1 | BC-025 | evaluation/monitoring-report.md, evaluation/verify_monitoring_study.py | Planted drift and disparity verified. H6 restoration missed. |
| R22 | P1 | BC-026 | policy/esi, evaluation/esi-transfer-report.md, evaluation/esi-adaptation-report.md | Verified sealed transfer and separate adaptation results. No live ESI eligibility. |
| R23 | P2 | — | — | Deferred |
| R24 | P2 | — | — | Deferred |
| R25 | P2 | — | — | Deferred |
| R26 | P2 | — | — | Deferred |
| R27 | P2 | — | — | Deferred |
| R28 | P0 | BC-003, BC-014, BC-016 | src/before_care/evidence.py, extraction/verification.py, tests/integration/test_local_api.py | Hashed source anchors, contextual verdict and required explicit clinician confirmation verified. Stale or conflicting evidence does not establish met. |
| R29 | P0 | BC-006, BC-017 | storage/accumulators.py, tests/integration/test_accumulators.py | Transactional ledger, adjudication and 80 cross-runtime finance checks verified |
| R30 | P0 | BC-011, BC-028 | frontend/e2e/preview.spec.ts, scripts/package_preview.py, docs/final-local.md | All 16 cases worked offline with WebGPU disabled. Ten functional tests passed against the corrected five-file archive. |
| R31 | P1 | BC-025 | evaluation/power_design.py, evaluation/monitoring-report.md | Verified design, achieved power and challenge independence limits. |
| R32 | P0 | BC-002, BC-018, BC-027 | docs/source-register/manifest.json, docs/security.md, scripts/verify_repository.py | 274 source records, exact asset allowlist, third-party notices and artifact/history secret checks verified locally. Public release requires the separately approved export inventory. |

## Local release gate audit

All 27 mandatory requirements were rechecked against the corrected case-context candidate for BC-029 approval. The local gates were satisfied with R18 recorded as a bounded exception.

The mandatory local gates were rechecked after the limited usability refinement on November 25, 2026. The refined release manifest identifies the exact source, both builds and the verification evidence. The previous enterprise manifest and the permanent progress checklist are retained.

| Gate | Evidence and disposition |
| --- | --- |
| G0 · Source and policy | Verified MAC J-K, LCD L35936 versions 55 and 59, effective dates, associated article scope and paraphrased policy inputs. Fictional plan assumptions remain labeled. [ADR-001](decisions/001-lumbar-facet-scope.md) · [Rights register](source-register/manifest.json) |
| G1 · Data | Verified four local aggregate sources, their reporting periods and denominator limits, release-cleared CMS data and frozen benchmark split. [Atlas methods](atlas_methods.md) · [Split manifest](../evaluation/split-manifest.json) |
| G2 · Local hardware and licensing | Recorded exact model files, provenance, licenses, Apple M4 performance and memory constraints. Experimental inference runs locally. [Model card](model-card.md) |
| G3 · Research | Verified retained results against preregistered protocols, split controls and fallback decisions. The disclosed single-implementer source audit follows Appendix A's fallback. Measured negative results remain reported. [Research](research.md) · [Extraction](../evaluation/extraction-report.md) |
| G4 · Interoperability | Mandatory base R4 export and integrity checks passed. R18 is an approved scope exception for PAS profile conformance and transport, executable DTR integration and Inferno testing. [ADR-011](decisions/011-pas-validation-boundary.md) |
| G5 · Release | Verified clean reproduction, scoped security results, synthetic-only preview assets, license notices, local hosting emulation with reviewed headers, archive fallback and $0 spend. Public-account terms, deployment rollback and live verification remain at their separate publication gates. Local release review · [Security](security.md) · Costs · Local fallback |
