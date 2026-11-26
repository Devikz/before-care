# Release scope and verification

The static release includes 16 synthetic replays, the public-safe CMS outpatient aggregate, source and evaluation summaries, calculator assumptions, and bundled dependency notices. The browser has no live payer, clinical system, or authenticated API connection. Its role controls are a simulation.

The source snapshot includes the workbench implementation and its generated synthetic bootstrap. The full four-source local atlas requires the separately retained KFF numeric fixtures, which are withheld under the project's source register. When working from the source snapshot, use the replay for the CMS statistics and the workbench for the authorization-to-claim workflow. The four-source Insights view and checks that load its fixtures require the original local data. The full local candidate retains those files and the verified functionality.

Model weight files, sealed inputs and labels, case-level diagnostic traces, private workspaces, and raw source downloads are retained separately. Research reports preserve the study results, limitations, and hashes where reported. References to retained local reports identify verification evidence from the original workspace.

To check the source snapshot, initialize the pinned toolchains and run:

```sh
uv sync --locked --group research --group release
npm ci --ignore-scripts
make lint typecheck frontend-test validate benchmark-check
make build build-local
make preview-package PREVIEW_OUTPUT=artifacts/preview/verification
```

Tests requiring local research outputs, profiled FHIR packages, or the four-source atlas require those original local fixtures. See the [requirements matrix](requirements.md) and [research index](research.md).

Base FHIR R4 validation covers synthetic authorization and adjudication exports. The approved R18 scope exception defers PAS profile conformance and transport, executable DTR, and Inferno testing. Clinical confirmation, exact-draft approval, and independent testing are separate from interoperability certification.
