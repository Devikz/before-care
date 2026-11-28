# Before Care

Before Care demonstrates how a hospital team can review prior authorization evidence, track simulated payer decisions, reconcile claims, and explore cash and patient access scenarios. It uses synthetic lumbar facet cases and attributed public aggregate statistics.

**[Open the live Before Care demo](https://before-care.pages.dev/)**

![Authorization work queue in Before Care](docs/images/enterprise-work-queue.png)

## Try the replay

Use the versions pinned in [`.nvmrc`](.nvmrc), [`.python-version`](.python-version), and [`package.json`](package.json).

```sh
npm ci --ignore-scripts
make build
make preview
```

Open the [local replay](http://127.0.0.1:4173/), choose a demo workspace, and open **BC-1024**. The 16 precomputed cases cover evidence review, approval, payer responses, and claim reconciliation. Role permissions are simulated in the browser. The replay runs without signing in, calling a backend, or downloading a model. Use `make export-demo PREVIEW_OUTPUT=artifacts/preview/my-preview` to create an offline ZIP in a fresh directory.

## Run the authenticated workbench

```sh
uv sync --locked
make build-local
make local-init
make local-workbench
```

Open the [local workbench](http://127.0.0.1:4310/local). Initialization creates synthetic cases and stores generated demo credentials in the local workspace. An assigned clinician confirms source meaning, a specialist prepares the draft, and a separate reviewer approves the exact version and hash. Billing reconciles performed and billed service. The workbench also exports scoped base FHIR R4 bundles and verifies its local audit chain. [Walkthrough](docs/demo-guide.md) · [Permissions](docs/permissions.md) · [Source snapshot limits](docs/release-scope.md)

## Architecture

```mermaid
flowchart LR
  Replay["Browser replay"] --> Fixtures["Synthetic cases and scenario calculator"]
  Workbench["Authenticated workbench"] --> API["Loopback FastAPI"]
  API --> Domain["Evidence, policy, workflow and claims"]
  Domain --> Data["SQLite and signed policy"]
```

The workbench uses fixed retrieval, contextual verification, and explicit human review. Model experiments run separately. [Architecture](docs/architecture.md) · [Research](docs/research.md)

## Measured results

| Study | Synthetic result |
| --- | --- |
| Authorization ML | Logistic regression improved average precision over the checklist by 0.205 with strong simulated interactions and by 0.010 with no modeled interaction. [Study](evaluation/authorization-report.md) |
| Evidence extraction | On 30 held-out targets, contextual rules reached 0.143 status macro-F1 and contextual Phi plus rules reached 0.125. The paired difference was −0.018, with a 95% interval of −0.096 to +0.062. Retrieval located all 28 gold spans by rank two. [Evaluation](evaluation/extraction-report.md) |
| Cash and access | Across 2,000 paired forecasts, the documentation scenario added $13.10 in modeled receipts per episode and 1.49 percentage points served in the independent-rate arm. [Forecast assumptions and intervals](evaluation/finance-report.md) |

## Scope and licensing

For education and demonstration. The interoperability scope is synthetic base FHIR R4 authorization and adjudication exports. PAS profile conformance and transport, executable DTR, and Inferno testing are deferred under the approved scope exception. [Interoperability decision](docs/decisions/011-pas-validation-boundary.md)

Code uses [Apache 2.0](LICENSE). The [data license](DATA_LICENSE) covers designated project-authored synthetic datasets. [Third-party notices](frontend/public/THIRD_PARTY_NOTICES.txt) and the [source register](docs/source-register/manifest.json) document separate terms.
