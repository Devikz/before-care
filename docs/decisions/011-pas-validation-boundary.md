# ADR-011 · PAS profile boundary for the local candidate

Date: 2026-11-25. Status: **approved R18 scope exception**. The user explicitly approved the bounded interoperability scope on November 25, 2026. R18 is an approved exception in release traceability.

The workbench exports synthetic authorization and posted adjudication from stored drafts and receipts. Keep the product label **FHIR R4-based, PAS-inspired prototype**. The supported export implementation and all earlier build hashes are preserved. PAS conversion remains an isolated payload study with its own validator artifacts. [Supported export and exact outcomes](../r18-interoperability.md).

## Findings after reassessment

The 12 original PAS 2.0.1 diagnostics consist of eight local service-code binding failures and four downstream ClaimResponse target-profile failures. An absolute reference to the exact same target reproduced all 12. The source-faithful converter stopped populating undocumented beneficiary, organization and category values. Recording the genuine lab assembly instant removed eight timestamp errors. The corrected conversion retained 84 diagnostics, including the original classes of errors and gaps in supplying correctly coded, source-bound PAS content. Direct insurer and requester profile controls confirmed that an organization active indicator is required. No terminology was guessed or substituted.

The exact archived DTR 2.0.0 package was recovered and corroborated against the official HL7 release tag. Offline dependency resolution still requires floating CRD `current`. Preloading the prescribed published CRD 2.0.1 did not satisfy that declared dependency. DTR 2.0.1 and PAS 2.2.1 were compared separately. The master prompt and all required pins remain unchanged.

The exact Inferno PAS v0.16.0 source was obtained. Compose and native Bundler preflight showed a stopped Docker daemon, unavailable locked native dependencies, a Ruby version below the minimum, and an image footprint beyond the working disk budget. Some product-independent input checks exist, but transport suites need provider or payer PAS operations. The mock application exposes neither role over PAS. No suite result was produced. The preserved base validator and profile lab provide current evidence without remote exchange or external charges.

## Approved boundary

Retain all verified, authenticated base FHIR R4 authorization and adjudication exports, including the stored draft and mock payer receipt, submitted Claim, ExplanationOfBenefit and AuditEvent. Preserve original and subsequent validator reports, diagnostics, negative controls, manifests and sealed evidence. The research copy and its study labels stay separate from the supported export.

PAS profile conformance, PAS transport, executable DTR integration and Inferno suite testing are deferred future enhancements. Zero Inferno suite tests ran. The evidence supports an educational, synthetic, local use case. Release materials must avoid PAS conformance, successful Inferno testing, production interoperability and regulatory certification claims.

The final browser workflow and base-R4 regression verified the retained downloads, approval binding, reconciliation and access scope. The exact local release record documents those checks and the retained evidence.

The approval applies solely to the bounded exception. Final interface and release-candidate approval, GitHub publication and Cloudflare deployment are separate pending decisions. External service spend remains $0.
