# AML investigations: common tasks. `make help` lists them.
SHELL := /bin/bash
.DEFAULT_GOAL := help
UV := uv run --frozen
WEB := pnpm --dir frontend
FN := pnpm --dir foundry/functions-typescript

.PHONY: help
help: ## List targets
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[1m%-17s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# --- setup -----------------------------------------------------------------------------------------
.PHONY: install
install: ## Install Python (uv workspace) and Node dependencies
	uv sync --all-packages --frozen
	$(WEB) install --frozen-lockfile
	$(FN) install --frozen-lockfile

# --- run -------------------------------------------------------------------------------------------
.PHONY: up down reset logs
up: ## Build and start the whole stack (db, pipeline job, api, web) with Docker Compose
	docker compose up --build -d
	@echo "web http://localhost:3102   api http://localhost:8102/docs"
down: ## Stop the stack (keeps volumes)
	docker compose down
reset: ## Rebuild the demo from scratch: new datasets, empty database, no Action edits
	docker compose down -v
	docker compose up --build -d
logs: ## Follow logs from the running stack
	docker compose logs -f api web

.PHONY: db data seed apply-decisions dev-api dev-web
db: ## Start only Postgres (for local development and integration tests)
	docker compose up -d db
data: ## Generate synthetic extracts and run the Foundry pipeline locally (fresh build)
	rm -rf data/raw data/foundry
	$(UV) aml-pipeline
seed: ## Index the pipeline's Ontology datasets into Postgres and seed the demo (drops Action edits)
	$(UV) aml-seed --reset
apply-decisions: ## Writeback: export entity-resolution decisions made in the app, rebuild, re-index
	$(UV) aml-pipeline --apply-review-decisions
	$(UV) aml-seed
dev-api: ## Run the API with reload on :8102
	$(UV) uvicorn app.main:app --app-dir backend --reload --port 8102
dev-web: ## Run the web app with hot reload on :3102
	$(WEB) dev

# --- quality ---------------------------------------------------------------------------------------
.PHONY: lint typecheck test test-unit test-integration test-web e2e check
lint: ## Ruff and Biome
	$(UV) ruff check .
	$(UV) ruff format --check .
	$(WEB) lint
typecheck: ## mypy (strict) and TypeScript
	$(UV) mypy
	$(WEB) typecheck
	$(FN) typecheck
test-unit: ## Python unit tests and Foundry transform tests (no database)
	$(UV) pytest -q backend/tests/unit foundry
test-integration: db ## API, Actions, writeback and eval-harness tests against Postgres
	$(UV) pytest -q backend/tests/integration
test-web: ## Frontend and TypeScript Functions unit tests
	$(WEB) test
	$(FN) test
test: test-unit test-integration test-web ## All unit and integration tests
e2e: ## Playwright smoke tests against a running stack (make up first)
	$(WEB) e2e
check: lint typecheck test ## Everything CI runs before building images

# --- measurements ----------------------------------------------------------------------------------
.PHONY: secrets
secrets: ## Scan the working tree for committed secrets (gitleaks)
	gitleaks dir . --redact

.PHONY: eval eval-record bench
eval: ## SAR drafting eval in replay mode (no network, no cost)
	LLM_MODE=replay $(UV) aml-eval --out docs/eval/sar-latest.json
eval-record: ## Record SAR drafts with the live API (costs money; needs `ant auth login` or a key)
	@read -p "This calls the Claude API once per eval case and demo case (about 35 calls) and is billed to your account. Continue? [y/N] " ok; \
	[ "$$ok" = "y" ] && LLM_MODE=record $(UV) aml-eval --out docs/eval/sar-latest.json
bench: ## Pipeline, entity resolution, alert model, screening and API benchmarks into docs/benchmarks.md
	$(UV) aml-bench --out docs/benchmarks.md

# --- infrastructure --------------------------------------------------------------------------------
.PHONY: tf-validate
tf-validate: ## terraform fmt and validate (no cloud credentials needed)
	terraform -chdir=infra/terraform fmt -check -recursive
	terraform -chdir=infra/terraform init -backend=false -input=false >/dev/null
	terraform -chdir=infra/terraform validate

.PHONY: clean
clean: ## Remove generated data, caches and build output
	rm -rf data/raw data/foundry frontend/.next frontend/test-results .pytest_cache .mypy_cache .ruff_cache
