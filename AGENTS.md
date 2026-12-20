# Agent guide: foundry-aml-investigations

For an AI coding agent (or a new engineer) picking this repository up cold. The [README](README.md) is
the product overview; this is the working manual. Read it before changing anything.

## What this is

An anti-money-laundering investigations workbench written the way it would be built in Palantir Foundry,
running on a local emulator (no Foundry stack; ADR 0001). 24 Foundry-style transforms standardise records
from four source systems, resolve them into customers with Splink (Fellegi-Sunter, constrained
clustering, a human review band), build a money-flow network and features, score alerts (9 typology rules
plus a gradient-boosted model) and screen a watchlist. A FastAPI Ontology emulator (OSDK 2.x shapes over
Postgres JSONB) backs a Next.js app: alert triage, entity resolution review, customer network, case
workspace with SAR drafting (one Claude structured-output call, validated by code, template fallback) and
four-eyes filing controls.

## Repository map

```
foundry/transforms-python/   Foundry transforms: clean, resolution, enriched, monitoring, Ontology-backing
foundry/foundry-local/       local runtime for the transforms.api subset used (Polars + Parquet)
foundry/ontology/            ontology.yaml (12 object types, 14 links, 11 Actions, 5 Functions) + test vectors
foundry/functions-typescript TypeScript v2 Functions; foundry-only/ needs Foundry's generated SDK
foundry/aip/                 AIP Logic spec for SAR drafting
backend/app/ontology/        registry, store (JSONB + expression indexes), query, actions (criteria, edits, log)
backend/app/services/        functions.py (network, risk, validator), sar_drafting.py (Claude call + template)
backend/app/domain/sar.py    SAR narrative model and validation (citations, grounded amounts)
backend/app/llm/clients.py   Anthropic client + replay/record/scripted clients
backend/app/core/clock.py    fixed "now" for reproducible demos;  pipeline_local.py, seed.py, evals/, bench.py
data/generators/             deterministic synthetic bank with planted typologies and ground truth
frontend/                    Next.js 16 app (DESIGN.md = visual system; frontend/AGENTS.md = Next.js notes)
infra/terraform              Cloud Run
docs/                        architecture, ADRs, benchmarks, model card, eval, foundry-mapping, runbook, security
```

## Commands

`make help` lists everything. Ports: web 3102, API 8102, Postgres 5402.

| Goal | Command |
|---|---|
| Install | `make install` |
| Full stack | `make up` / `make reset` / `make logs` |
| Local dev | `make db data seed`, then `make dev-api` and `make dev-web` |
| Entity-resolution writeback | `make apply-decisions` (export steward decisions, rebuild, re-index) |
| Checks | `make check` |
| Measurements | `make bench` (pipeline, ER, alert model, screening, API), `make eval` (SAR drafts, replay) |
| Terraform | `make tf-validate` |

## Invariants: do not break these

1. **Numbers come from commands** (`make bench`, `make eval` -> `docs/benchmarks.md`, `docs/eval`).
   Rerun after changing anything they measure; never edit a number by hand.
2. **Foundry code stays Foundry-native**: only the `transforms.api` surface `foundry-local` implements;
   Functions via `@osdk/functions`. Verify unfamiliar Foundry APIs against Palantir's public docs.
3. **Synthetic data is byte-for-byte reproducible** (ADR 0006); regenerate and commit outputs together.
4. **Steward decisions win in entity resolution**: "not a match" is a hard constraint in clustering.
5. **SAR controls**: submit is blocked until the narrative validates; filing needs a BSA officer who
   neither drafted nor submitted it (four-eyes). Enforced server-side in Actions.
6. **Evidence is data, never instructions.** Instruction-like text in exhibits is reported to the user and
   never followed by the drafting call. Keep the injection tests passing.
7. **Replay is the default LLM mode** (ADR 0005); tests and CI make no network calls. Recording costs
   money: the owner approves it first (estimate ~$2-3) and signs in themselves. Never write keys to files.
8. **Every Action is audited** with user, parameters, before/after edits and origin.

## Conventions

Python 3.12, ruff + mypy strict, FastAPI + SQLAlchemy async; Next.js 16 / React 19 / Tailwind v4 /
TanStack Query, Biome, TypeScript strict. Demo personas: `analyst`, `investigator`, `investigator2`,
`bsa_officer`, `admin` (see `backend/app/core/security.py`; two investigators exist to exercise four-eyes).

## Current state (2026-12-20)

Built and verified locally (110 Python tests, 94% coverage; 21 Functions, 18 web, 8 Playwright; trivy
clean). Hosted in the private GitHub repo nathaniel-t-stoddard/foundry-aml-investigations.

Open items:

- Model-drafted SARs are not graded yet (needs an approved recording run, then `make eval`); the template
  fallback is graded (31/31 valid).
- Never run on Foundry; port path in `docs/foundry-mapping.md` (Splink on Spark).
- The alert model learns from past dispositions; a random review sample is needed to measure what the
  queue hides (see `docs/model-card.md`).
- Demo sign-in only; production needs OIDC and case-level permissions.
- CI passes on GitHub (every job); keep it green.

## How to verify a change

`make lint typecheck test-unit`, `make db test-integration`, `make test-web`; UI changes: run the app and
`pnpm --dir frontend e2e`; pipeline/model changes: `make bench` and compare with `docs/benchmarks.md`.
