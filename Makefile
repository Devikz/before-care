.PHONY: smoke lint typecheck unit frontend-test integration build artifact-scan preview

PYTHON ?= python3.12
UV ?= uv
NPM ?= npm

smoke:
	$(PYTHON) scripts/verify_repository.py
	UV_PYTHON_DOWNLOADS=never $(UV) lock --check
	$(NPM) exec --offline -- tsc --version

lint:
	$(UV) run --locked ruff check .

typecheck:
	$(UV) run --locked mypy scripts
	@if test -d src/before_care; then $(UV) run --locked mypy src; fi
	@if test -f frontend/tsconfig.json; then $(NPM) exec --offline -- tsc -p frontend/tsconfig.json --noEmit; fi

unit:
	@test -d tests/unit || { echo "NOT RUN — unit suite is pending"; exit 2; }
	$(UV) run --locked pytest tests/unit

frontend-test:
	@test -f frontend/package.json || { echo "NOT RUN — frontend test suite is pending"; exit 2; }
	$(NPM) --prefix frontend test

integration:
	@test -d tests/integration || { echo "NOT RUN — integration suite is pending"; exit 2; }
	$(UV) run --locked pytest tests/integration

build:
	@test -f frontend/package.json || { echo "NOT RUN — frontend build is pending"; exit 2; }
	$(NPM) --prefix frontend run build

artifact-scan:
	$(PYTHON) scripts/verify_repository.py --artifact "$(ARTIFACT_DIR)" --manifest "$(ARTIFACT_MANIFEST)" $(if $(ARTIFACT_ARCHIVE),--archive "$(ARTIFACT_ARCHIVE)")

preview:
	@test -f frontend/dist/index.html || { echo "NOT RUN — locally built frontend is required"; exit 2; }
	$(PYTHON) -m http.server --bind 127.0.0.1 --directory frontend/dist 4173

.PHONY: contracts contracts-check

contracts:
	PYTHONPATH=src $(UV) run --locked python scripts/export_contracts.py
	node scripts/generate-contract-types.mjs

contracts-check:
	PYTHONPATH=src $(UV) run --locked python scripts/export_contracts.py --check
	node scripts/generate-contract-types.mjs --check
	node scripts/verify-contract-fixture.mjs

.PHONY: benchmark-check

benchmark-check:
	PYTHONPATH=src $(UV) run --locked python scripts/verify_benchmark.py

.PHONY: property finance-example

property:
	$(UV) run --locked pytest tests/property --hypothesis-show-statistics

finance-example:
	PYTHONPATH=src $(UV) run --locked python -m before_care.cli finance --assumptions assumptions/facet-reference-v1.json --plan BC-DEMO-MA-A

.PHONY: atlas

atlas:
	PYTHONPATH=src $(UV) run --locked python -m before_care.cli atlas

.PHONY: replay-check preview-package

replay-check:
	PYTHONPATH=src $(UV) run --locked python scripts/export_preview.py --check
	PYTHONPATH=src $(UV) run --locked python scripts/export_finance_parity.py --check

PREVIEW_OUTPUT ?= artifacts/preview

preview-package:
	$(PYTHON) scripts/package_preview.py --output "$(PREVIEW_OUTPUT)"
	$(MAKE) artifact-scan ARTIFACT_DIR=frontend/dist ARTIFACT_MANIFEST="$(PREVIEW_OUTPUT)/manifest.json" ARTIFACT_ARCHIVE="$(PREVIEW_OUTPUT)/before-care-preview.zip"

.PHONY: cohort atlas-all

cohort:
	PYTHONPATH=src $(UV) run --locked python -m before_care.cli generate --output data/local/generator $(COHORT_ARGS)

atlas-all:
	PYTHONPATH=src $(UV) run --locked python -m before_care.cli atlas --dataset all

.PHONY: build-local local-init local-workbench local-audit

LOCAL_WORKSPACE ?= .local/workbench-enterprise-v1

build-local:
	$(NPM) --prefix frontend run build:local

local-init:
	PYTHONPATH=src $(UV) run --locked python -m before_care.api.local init --directory "$(LOCAL_WORKSPACE)"

local-workbench:
	PYTHONPATH=src $(UV) run --locked python -m before_care.api.local serve --directory "$(LOCAL_WORKSPACE)"

local-audit:
	PYTHONPATH=src $(UV) run --locked python -m before_care.api.local verify-audit --directory "$(LOCAL_WORKSPACE)"

.PHONY: local-api-contracts local-api-contracts-check

local-api-contracts:
	PYTHONPATH=src $(UV) run --locked python scripts/export_openapi.py
	$(NPM) exec --offline -- openapi-typescript data/schemas/local-api.openapi.json -o frontend/src/domain/local-api.generated.ts

local-api-contracts-check:
	PYTHONPATH=src $(UV) run --locked python scripts/export_openapi.py --check
	PYTHONPATH=src $(UV) run --locked python scripts/export_permission_matrix.py --check
	$(NPM) exec --offline -- openapi-typescript data/schemas/local-api.openapi.json -o frontend/src/domain/local-api.generated.ts --check

.PHONY: fhir-check

FHIR_COHORT ?= data/local/generator/run-942dee760931e922/fhir/bundles.jsonl
FHIR_EXPORTS ?= artifacts/fhir/browser
FHIR_RESULTS ?= artifacts/fhir/new-run

fhir-check:
	PYTHONPATH=src $(UV) run --locked python scripts/verify_fhir_r4.py --cohort "$(FHIR_COHORT)" --exports "$(FHIR_EXPORTS)" $(if $(FHIR_ADJUDICATION_EXPORTS),--exports "$(FHIR_ADJUDICATION_EXPORTS)") --output "$(FHIR_RESULTS)"

.PHONY: authorization-study

STUDY_OUT ?= artifacts/research/h5-primary
STUDY_JOBS ?= 5

authorization-study:
	OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 $(UV) run --locked --group research python evaluation/authorization_study.py --jobs "$(STUDY_JOBS)" --output "$(STUDY_OUT)"

.PHONY: finance-study

FINANCE_STUDY_OUT ?= artifacts/research/finance-primary

finance-study:
	OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 PYTHONPATH=src $(UV) run --locked --group research python evaluation/finance_monte_carlo.py --output "$(FINANCE_STUDY_OUT)"

.PHONY: pas-check

PAS_RESULTS ?= artifacts/fhir/pas/new-run

pas-check:
	PYTHONPATH=src $(UV) run --locked python evaluation/prepare_pas_cases.py --exports "$(FHIR_EXPORTS)" --output "$(PAS_RESULTS)"
	$(UV) run --locked python evaluation/validate_pas_profiles.py --results "$(PAS_RESULTS)"

.PHONY: evidence-study

EVIDENCE_STUDY_OUT ?= artifacts/research/h4-primary

evidence-study:
	OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONPATH=src $(UV) run --locked --group research python evaluation/run_evidence_agent.py --output "$(EVIDENCE_STUDY_OUT)"

.PHONY: queue-study

QUEUE_STUDY_OUT ?= artifacts/research/queue-primary

queue-study:
	OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 $(UV) run --locked --group research python evaluation/queue_study.py --output "$(QUEUE_STUDY_OUT)"

.PHONY: monitoring-study

MONITORING_STUDY_OUT ?= artifacts/research/monitoring-primary

monitoring-study:
	OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 $(UV) run --locked --group research python evaluation/monitoring_study.py --output "$(MONITORING_STUDY_OUT)"

.PHONY: ingest generate validate extract evaluate simulate export-demo verify-manifest verify-audit reset-demo

ingest: atlas-all

generate: cohort

validate: contracts-check local-api-contracts-check replay-check

EXTRACTION_OUT ?= artifacts/evaluation/local-baseline.json
COHORT_RUN ?= data/local/generator/run-942dee760931e922

extract:
	PYTHONPATH=src $(UV) run --locked python scripts/compare_extraction.py --split development --output "$(EXTRACTION_OUT)"

evaluate: benchmark-check
	PYTHONPATH=src $(UV) run --locked python scripts/compare_extraction.py --split validation --output "$(EXTRACTION_OUT)"

simulate: finance-example

export-demo: build
	$(MAKE) preview-package

verify-manifest:
	PYTHONPATH=src $(UV) run --locked python -m before_care.cli verify-run "$(COHORT_RUN)"

verify-audit: local-audit

reset-demo:
	@test -n "$(RESET_WORKSPACE)" || { echo "Set RESET_WORKSPACE to an unused local directory."; exit 2; }
	$(MAKE) local-init LOCAL_WORKSPACE="$(RESET_WORKSPACE)"
