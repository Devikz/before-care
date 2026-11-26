# Pinned PAS profile study

This page records the original fixture-assisted runs. The [focused R18 reassessment](r18-interoperability.md) traces each diagnostic and gives the current scope and evidence.

This local study used four synthetic authorization exchanges captured from the authenticated browser workflow. It transformed copies into four PAS request Bundles and four PAS response Bundles. Every candidate kept its first-resource rule, draft or receipt identifier and resolvable internal references. A separate set of four Patient fixtures used explicit fictional demographics for the US Core 6.1.0 check.

## Verified profile results

| Local check | Pinned profile | Files | Error-free | Errors | Warnings |
| --- | --- | ---: | ---: | ---: | ---: |
| Authorization request and response | Da Vinci PAS 2.0.1 | 8 | 0 | 12 | 88 |
| Standalone Patient | US Core 6.1.0 | 4 | 4 | 0 | 4 |

The first PAS pass produced 36 errors. Adding the required active status to fictional organizations and name, full birth date and administrative gender to the study-only beneficiary fixtures resolved the reference structure failures. The refined candidate retained these errors.

| Candidate files | Field | Errors | Cause |
| --- | --- | ---: | --- |
| Four `*-request.json` and four `*-response.json` files | `Claim.item.productOrService` | 8 | The local synthetic procedure code fails the PAS binding to X12 278 Requested Service Type. |
| Four `*-response.json` files | `ClaimResponse.request` | 4 | The linked Claim fails the referenced PAS profile because of its service coding. |

Warnings in the PAS files include 52 missing recommended narratives, 28 fictional code-system diagnostics and eight unavailable X12 category ValueSet lookups. The 52 PAS informational results cover slice details and linked-Claim profile diagnostics. The four US Core Patient warnings concern recommended narratives. Remote terminology was disabled. The project uses its locally defined procedure code. Distribution rights for third-party terminology are outside the validation scope.

The PAS report SHA-256 is `a90c0b6a36b6a72e7983716ff287c60e178e140ea6249bf4efa18f852dca2d4c`. The separate US Core report SHA-256 is `be6bac336c6a34a5b7e64980827884e55af22e5479b7d9643fc6a3a747ec3896`. Every diagnostic and path is retained in the local `artifacts/fhir/pas/refined/` summaries. The workbench label remains **FHIR R4-based, PAS-inspired prototype**. See the [pinned PAS guide](https://hl7.org/fhir/us/davinci-pas/STU2/) and the [published US Core 6.1.0 guide](https://hl7.org/fhir/us/core/STU6.1/).

## Package pins and Inferno

The base validator runs FHIR 4.0.1. PAS 2.0.1 declares US Core 3.1.1 and CRD 2.0.0 dependencies. The PAS pass used those published dependency versions. The standalone US Core test loaded 6.1.0 separately to avoid version conflicts. The specified CRD 2.0.1 package was independently obtained and recorded. This experiment did not implement CRD hooks or the DTR questionnaire and CQL workflow.

Two official registry URLs originally returned 404 for DTR 2.0.0. The [published DTR package list](https://hl7.org/fhir/us/davinci-dtr/package-list.json) shows the 2.0.1 technical correction at STU 2. The focused reassessment retrieved exact 2.0.0 from Get-IG and corroborated it against HL7's official tag. Offline dependency resolution remains blocked by the package's floating CRD declaration. The master prompt retains its exact bytes.

The pinned Inferno PAS test kit v0.16.0 targets PAS 2.0.1 client and server interactions. The local Docker daemon socket was absent and the workstation had approximately 0.4 GiB free after preparing HL7 packages. Host Ruby was 2.6.10 and the kit specifies 3.3.6 plus separate validator, Redis and proxy services. The project exposes a mock workbench and scoped research downloads. The PAS `$submit` and `$inquire` transports, subscription callbacks, and client/server certification suites were outside this run. No Inferno transport test result was produced. See the [pinned kit instructions](https://github.com/inferno-framework/davinci-pas-test-kit/tree/v0.16.0).

## Reproduction

Prepare HL7 Validator 7.0.6 and the exact package cache using the [source register](source-register/manifest.json). The archive hashes include the pinned PAS, US Core and declared transitive packages. Rehydrate the expanded VSAC, PHIN VADS and R4 examples from their verified archives before a rerun. With the four downloaded synthetic authorization exchanges present, run `make pas-check PAS_RESULTS=<new-directory>`. The current converter creates source-faithful candidates and refuses to overwrite prior runs. The process checks the validator hash and confirms the specified package appears in each run log.

After simulated adjudication the authenticated workbench download also includes the exact submitted Claim, the ExplanationOfBenefit and an AuditEvent. Those artifacts are base R4 resources. They describe the immutable original adjudication receipt and the associated allocation. Verify them with `make fhir-check FHIR_ADJUDICATION_EXPORTS=artifacts/fhir/browser-adjudication FHIR_RESULTS=<new-directory>` after replaying the browser flow.

The combined base pass validated 405 positive bundles with zero errors. Its one negative control failed. Raw SHA-256 `d39d8ea21b1934dd8da1eb556331fadc339a253920a5bcc843ec0b45b0b0729b`. The offline validator initially lacked the ISO currency lookup. The [published R4 CurrencyCode expansion](https://hl7.org/fhir/R4/valueset-currencies.html) supplied the single USD fact used by the test-only fragment.
