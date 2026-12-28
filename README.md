# AML Investigations

[![ci](https://github.com/nathaniel-t-stoddard/foundry-aml-investigations/actions/workflows/ci.yml/badge.svg)](https://github.com/nathaniel-t-stoddard/foundry-aml-investigations/actions/workflows/ci.yml)

![AML Investigations preview: the app beside its headline result](docs/images/social-preview.png)

[Live demo](https://nathaniel-stoddard.com/aml-investigations) · [Case study](https://nathaniel-stoddard.com/work/foundry-aml-investigations) · [Portfolio](https://nathaniel-stoddard.com)

An Ontology-driven anti-money-laundering workbench for a retail and business bank. It resolves
customer records from four systems into one customer, ranks monitoring alerts so investigators
reach likely SARs first, and takes a case from evidence to a filed SAR. The narrative is drafted
from cited exhibits and checked by code: every paragraph must cite evidence, and every dollar
figure must match it.

> **Foundry-native code plus a local emulator; not deployed to a Foundry stack.** The transforms,
> Ontology, Functions, Actions, AIP Logic spec and OSDK client are written in Foundry's shapes and
> run here on a small emulator, so the whole system can be run and tested on a laptop.
> [docs/foundry-mapping.md](docs/foundry-mapping.md) says exactly what is and isn't verified. All
> data is synthetic.

![Alert queue](docs/images/alert-queue.png)

## The problem

Transaction monitoring at most banks is rules. Rules fire on thresholds, so investigators spend
most of their day closing alerts on ordinary customers while real cases wait in the same queue.
The customer behind an alert is spread across core banking, onboarding, card and treasury systems
that don't share an id, so a mule ring or a funnel account looks like several small customers.
And the SAR narrative, the part a regulator reads, is written by hand from screens of transactions.
Figures get mistyped and claims go unsupported.

## What it does

| | |
|---|---|
| **Pipeline** | 24 Foundry-style transforms standardise names, addresses and phones from four source systems, resolve them into customers, build a money-flow network and customer-period features, score alerts and screen against a watchlist. Data checks fail the build; lineage and runs are visible in the app. |
| **Entity resolution** | Splink (Fellegi-Sunter) with constrained clustering: steward decisions first, then likely links, with "not a match" kept as a hard constraint. Uncertain pairs (20–95%) go to a review queue, and decisions flow back through a writeback dataset. |
| **Alert triage** | 9 typology rules plus a gradient-boosted scorer trained on the legacy system's dispositions. Each alert shows its queue position by model and by rules alone, what the model weighed, and the transactions behind it. |
| **Case workspace** | Exhibits, a timeline and the customer's network beside the narrative. Draft from exhibits with Claude (one structured-output call) or a template; every edit is re-validated, and citation tags highlight the exhibit they cite. |
| **Controls** | Submit is blocked until the narrative validates. Filing needs a BSA officer who neither drafted nor submitted it (four-eyes). Instruction-like text in evidence is reported, never followed. |
| **Ontology** | 12 object types, 14 link types, 11 Actions with server-side submission criteria, 5 Functions. The API follows OSDK 2.x shapes: search, aggregate, links, Functions, Actions, action log. |
| **Audit** | Every Action is logged with user, parameters, before/after edits and origin. |

| Case workspace: citations checked as you type | Customer network |
|---|---|
| ![Case workspace](docs/images/case-workspace.png) | ![Customer network](docs/images/customer-network.png) |

## Results

Measured by `make bench` and `make eval` on an M3 Pro laptop, with Postgres in Docker (4 vCPU,
8 GB). Accuracy is measured against the generator's ground truth, which a real bank does not have.
Full tables, method and hardware are in [docs/benchmarks.md](docs/benchmarks.md); model details and
caveats in [docs/model-card.md](docs/model-card.md).

| Measure | Result |
|---|---|
| Alert triage, rolling backtest (232 alerts, 46 SARs) | Model finds 80% of SARs within **42 reviews; rules alone take 223**. PR-AUC 0.882 vs 0.349 |
| Entity resolution, 2,585 records from 4 systems | Splink F1 **0.934** (precision 0.900, recall 0.970) vs 0.576 for exact name and date of birth, 0.132 for the legacy tax-ID rule |
| Typology coverage | 31 of 31 planted typology instances alerted (structuring, funnel accounts, mule rings, round-tripping, rapid movement, watchlist exposure) |
| Watchlist screening | 83 hits: 72 cleared automatically by date of birth or nationality, all 4 true matches (2 customers, 2 counterparties) kept for review |
| SAR drafting, 31 eval cases | Template fallback: 31 of 31 valid, every amount grounded. Model drafts not recorded yet ([docs/eval](docs/eval/README.md)) |
| Pipeline, 4,000 people and 571 businesses (400k transactions, 24 transforms) | 4.3 s transform time, 11.7 s end to end including data generation |
| Ontology API p95 (search, aggregate, links, network and risk Functions, validator) | 5.0–9.3 ms |
| Tests | 110 Python (94% line coverage on domain, services and Ontology), 21 TypeScript Functions, 18 web unit, 8 Playwright end-to-end |
| Images | 0 fixable HIGH or CRITICAL vulnerabilities in the API and web images (trivy) |

Labels for the alert model are the legacy system's decisions, noisy on purpose (missed SARs,
defensive filings), so the backtest measures agreement with past filings, not ground truth. The
gap over rules on synthetic data will be larger than on a real portfolio.

## Run it

Requires Docker (or Colima) with Compose.

```bash
make up
```

Then open http://localhost:3102. The API is at http://localhost:8102/docs.

`make up` builds the images, runs the pipeline job (generate extracts, build datasets, index
objects), then starts the API and web app. `make reset` returns to the seeded world.

Things to try:

1. On the **Alert queue**, compare an alert's queue position by model and by rules alone, then
   escalate it. The dialog shows each submission check, and the button enables once they pass.
2. Open the case **Awaiting approval** on **Cases**. Focus a citation tag to highlight its exhibit.
   Add a sentence with an amount that isn't in the evidence and watch the checks fail.
3. Switch persona (top right) to Morgan Patel, BSA officer, and file it; the dialog shows the
   four-eyes check. As Platform Admin, who holds every role, submit a SAR and try to file it
   yourself: refused. Every check happens on the server.
4. On **Record matching**, decide a pair, then run `make apply-decisions`: the pipeline rebuilds
   and re-clusters customers with your decision as a constraint.
5. **Draft from exhibits** in replay mode (the default) returns recorded drafts or a labelled
   template. With `LLM_MODE=live` and your own credentials (`ant auth login` or
   `ANTHROPIC_API_KEY`), Claude drafts any case.

For development with hot reload: `make install`, `make db`, `make data seed`, then `make dev-api`
and `make dev-web`. `make help` lists every target.

| Watchlist screening | Models: backtest and matcher weights |
|---|---|
| ![Screening](docs/images/screening.png) | ![Models](docs/images/models.png) |

## Architecture

```mermaid
flowchart LR
  src[("Source extracts<br/>core banking, onboarding, card,<br/>treasury, watchlist (synthetic)")] --> job["Pipeline job<br/>24 transforms + indexer"]
  job --> ds[("Datasets<br/>Parquet + transactions")]
  job --> db[("Postgres<br/>objects, action log")]
  web["Web<br/>Next.js, OntologyClient"] -- "OSDK-style REST" --> api["API<br/>Ontology, Actions,<br/>Functions, SAR drafting"]
  api --> db
  api --> ds
  api -. "live mode" .-> claude["Claude API"]
  api -- "replay mode" --> fx[("Recorded responses")]
  db -. "review decisions (writeback)" .-> job
```

C4 diagrams, the pipeline, the Ontology model and the SAR sequence are in
[docs/architecture.md](docs/architecture.md).

| Layer | Stack |
|---|---|
| Pipeline | Python 3.12, Polars, `transforms.api` (Foundry) on a local runtime, Parquet, Splink on DuckDB, scikit-learn, rapidfuzz |
| API | FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, Postgres 16 (JSONB with expression indexes) |
| AI | Anthropic SDK, `claude-opus-5-5`, adaptive thinking, structured outputs, code-graded eval, replay/record/live clients |
| Web | Next.js 16, React 19, TypeScript (strict), Tailwind v4, TanStack Query, d3-force |
| Foundry | TypeScript v2 Functions (`@osdk/functions`), OSDK 2.x client (`@osdk/client`), AIP Logic spec |
| Operations | Docker (distroless web image), Terraform (Cloud Run, Artifact Registry, Secret Manager), GitHub Actions, Prometheus metrics, OpenTelemetry, structlog |

## Engineering

- **Testing.**
  - Unit and integration tests run against a throwaway Postgres database.
  - Transform tests check results against the generator's ground truth.
  - The SAR validator is written twice, in Python for the API and in TypeScript as a Foundry
    Function, and both run one shared set of test vectors.
  - Playwright tests run against the built containers in CI.
  - A test requires the synthetic data to be byte-identical across processes
    ([ADR 0006](docs/adr/0006-deterministic-synthetic-data.md)).
- **CI** ([ci.yml](.github/workflows/ci.yml)):
  - lint and strict types, tests with an 80% coverage floor;
  - the SAR eval gate in replay mode: the template must always validate, model drafts must reach
    a 90% valid rate once recorded, and no draft may carry injected instructions;
  - dependency audits (pip-audit, pnpm audit);
  - image builds with a trivy gate, then end-to-end tests on the Compose stack;
  - terraform validate and gitleaks over the full history.

  Every job has a time limit, and actions and scanner images are pinned by digest.
- **Security** ([docs/security.md](docs/security.md)): STRIDE threat model; server-side
  authorization and four-eyes on filing; evidence treated as untrusted model input; masked
  identifiers; rate limiting, a CORS allowlist and an append-only audit log. The demo sign-in
  (pick a persona, no password) is called out there as demo-only.
- **Deployment.** Docker Compose locally; Terraform for Cloud Run with Secret Manager and an
  external Postgres. See [docs/runbook.md](docs/runbook.md).

## Decisions

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-emulate-foundry-locally.md) | Write Foundry-native code and run it on a local emulator |
| [0002](docs/adr/0002-postgres-jsonb-object-store.md) | Ontology objects as JSONB rows, indexed properties as expression indexes |
| [0003](docs/adr/0003-entity-resolution-splink.md) | Splink with constrained clustering and a human review band |
| [0004](docs/adr/0004-sar-drafting-workflow.md) | One structured-output call per draft, validated by code, with a template fallback |
| [0005](docs/adr/0005-replay-mode-llm.md) | Replay recorded model responses by default |
| [0006](docs/adr/0006-deterministic-synthetic-data.md) | Byte-for-byte reproducible synthetic data |
| [0007](docs/adr/0007-writeback-of-review-decisions.md) | Review decisions flow back to the pipeline through a writeback dataset |

## Repository layout

```
foundry/
  transforms-python/      Foundry transforms (clean, resolution, enriched, monitoring, Ontology-backing)
  foundry-local/          local runtime for the transforms.api subset used
  ontology/               ontology.yaml (object types, links, Actions, Functions) and test vectors
  functions-typescript/   TypeScript v2 Functions; foundry-only/ needs Foundry's generated SDK
  aip/                    AIP Logic specification for SAR drafting
backend/                  FastAPI Ontology emulator, Actions, Functions, SAR drafting, evals, benchmarks
frontend/                 Next.js app (DESIGN.md explains the visual system)
data/generators/          deterministic synthetic bank with planted typologies and ground truth
infra/terraform           Cloud Run deployment
docs/                     architecture, ADRs, benchmarks, model card, eval, security, runbook, Foundry mapping
```

## Limitations and next steps

- Not run on a Foundry stack. The next step is porting into a Foundry enrollment as described in
  [docs/foundry-mapping.md](docs/foundry-mapping.md), with Splink on Spark.
- Model-drafted SARs will be graded once the eval is recorded against the live API. Readability
  and judgement still need an investigator's review.
- The alert model learns from past dispositions; production use needs a random review sample to
  measure what the queue order hides ([docs/model-card.md](docs/model-card.md)).
- Demo sign-in only; production needs OIDC (or Foundry auth through OSDK) and case-level
  permissions for SAR confidentiality.

## Working on this repo

[AGENTS.md](AGENTS.md) is the hand-off guide for AI coding agents and new engineers: a map of the code, the commands, the invariants that must not break, known gaps and how to verify a change. `CLAUDE.md` points Claude Code at it.

## License

[MIT](LICENSE)
