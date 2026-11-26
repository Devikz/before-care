# Local FHIR R4 export and verification

The workbench labels the download **FHIR R4-based, PAS-inspired prototype**. The authenticated case export uses the saved draft digest as the request identifier and includes the same durable mock payer receipt when available. The collection contains a preauthorization Claim, optional ClaimResponse, and referenced Patient, Coverage, Organizations and Location. Identifiers, service codes and payer outcomes are synthetic. The API applies the assigned-case read permission before generating the collection. A timeout response leaves the existing receipt available through the workbench recovery action.

A response processing outcome of `complete` covers both an approval and a processed administrative denial. The disposition and the presence of an authorization reference distinguish the two. A pend maps to `queued` with the fictional response deadline in the disposition. The invalid request simulation maps to `error`. The underlying authorization and receipt remain the authoritative simulation records.

The scope of this check is base FHIR R4 4.0.1 with local reference resolution and remote terminology disabled. The PAS STU 2.0.1 and US Core 6.1.0 profile and Inferno investigation is a separate Advanced task. See the [FHIR R4 Claim](https://hl7.org/fhir/R4/claim.html), [FHIR R4 ClaimResponse](https://hl7.org/fhir/R4/claimresponse.html) and [FHIR R4 validation](https://hl7.org/fhir/R4/validation.html) specifications.

## Reproduce locally

Use Java 17, the pinned [FHIR validator 7.0.6](https://github.com/hapifhir/org.hl7.fhir.core/releases/tag/7.0.6), and the seven package versions listed in [the verification script](../scripts/verify_fhir_r4.py). The [source register](source-register/manifest.json) supplies the release and package URLs and archive SHA-256 values. Keep the verified JAR at `.local/fhir/validator_cli.jar`. Extract each verified package to `.local/fhir/home/.fhir/packages/<package-id>#<version>/` so the directory contains `package/package.json`.

Build the workbench with `make build-local`. Initialize a fresh workspace with `make local-init LOCAL_WORKSPACE=.local/workbench-fhir-replay`, then serve it on port 4311 with `PYTHONPATH=src uv run --locked python -m before_care.api.local serve --directory .local/workbench-fhir-replay --port 4311`. Set `BEFORE_CARE_WORKSPACE=.local/workbench-fhir-replay` and run `node scripts/verify_local_workflow.mjs`. Set `BEFORE_CARE_BROWSER` to the absolute Chrome executable path when using installed Chrome. This mutates the disposable workspace and produces four actual downloads under `artifacts/fhir/browser`.

Run `make fhir-check FHIR_RESULTS=<new-directory>` with the 400-case cohort described in the [generator card](generator-card.md). The process verifies references, checks the local package versions, runs the validator, and requires a missing `Claim.use` control to fail. The output directory retains the raw outcome, machine summary and validator log. Existing validation evidence is protected from replacement. Set `FHIR_COHORT` and `FHIR_EXPORTS` when running with other local fixture paths.

## Recorded run

Validated 404 synthetic bundles with zero base R4 errors. The deliberately incomplete Claim was rejected. The report included 5,608 warnings and 401 informational messages including the control. The warnings concerned absent recommended narratives, unresolved local synthetic code definitions, and missing recommended Observation performer and effective time. The informational messages included offline media-type validation and the control's profile-match details. Raw report SHA-256 `d19d634af2b93d355d24d078cd52e75a67799feaafc54c200318a7e34104f5ad`.

See the [pinned PAS study](pas-study.md) for profile validation, remaining coding errors, and the base R4 post-adjudication export.

The [focused R18 assessment](r18-interoperability.md) identifies the fresh 405-bundle base regression, the exact supported export scope, and what remains for PAS and DTR.
