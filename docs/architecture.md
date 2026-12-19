# Architecture

The system has two halves. A **data side** turns extracts from four banking systems into resolved
customers, a money-flow network, scored alerts and screening hits, published as an Ontology. An
**investigation side** lets people work that Ontology: triage alerts, open cases, collect
evidence, draft and validate a SAR narrative, and file it under four-eyes review, with every change
made through an Action. The diagrams use C4 levels (context, containers, components) drawn as
Mermaid flowcharts so GitHub renders them.

## Level 1: system context

```mermaid
flowchart LR
  analyst["Alert analyst<br/>(triages, escalates, closes alerts)"]
  investigator["Senior investigator<br/>(works cases, drafts SARs)"]
  officer["BSA officer<br/>(approves and files SARs)"]
  steward["Data steward<br/>(decides record matches)"]
  sources[("Source systems<br/>core banking, digital onboarding,<br/>card platform, treasury;<br/>legacy dispositions, watchlist<br/>(synthetic extracts here)")]
  claude["Claude API<br/>(live or record mode only)"]
  system["AML investigations"]

  analyst --> system
  investigator --> system
  officer --> system
  steward --> system
  sources -- "daily extracts, two core-ledger sync batches" --> system
  system -. "one structured-output call per draft" .-> claude
```

## Level 2: containers

```mermaid
flowchart TB
  subgraph browser["Browser"]
    web["Web app<br/>Next.js 16, React 19, TanStack Query<br/>OntologyClient: local REST or OSDK"]
  end
  subgraph runtime["Runtime (Compose or Cloud Run)"]
    api["API<br/>FastAPI: Ontology emulator, Actions,<br/>Functions, SAR drafting, pipeline views"]
    db[("Postgres 16<br/>objects (JSONB, expression indexes),<br/>action log")]
    ds[("Dataset store<br/>Parquet + transaction log<br/>(foundry-local)")]
    job["Pipeline and seed job<br/>generator, 24 transforms, indexer"]
  end
  fixtures[("Replay fixtures<br/>backend/fixtures/llm")]
  claude["Claude API"]

  web -- "JSON over HTTPS, bearer token" --> api
  job -- "writes datasets" --> ds
  job -- "indexes objects" --> db
  api -- "objects, edits, log" --> db
  api -- "builds, lineage, model reports (read only)" --> ds
  api -- "replay mode (default)" --> fixtures
  api -. "live / record mode" .-> claude
```

| Container | Responsibility | Scales by |
|---|---|---|
| Web | Queue and detail screens, the case workspace with live validation, forms built from Action metadata. No server-side data access. | Stateless replicas. |
| API | Ontology reads, Action validation and execution, Functions, SAR drafting, auth, rate limiting, metrics. | Stateless replicas. |
| Postgres | System of record for objects and the action log. | Managed Postgres in production (Cloud SQL, Neon). |
| Pipeline and seed job | Builds the datasets and indexes them; keeps objects edited by Actions unless reset. | Runs once per data refresh (Compose service, Cloud Run Job). |

## Level 3: API components

```mermaid
flowchart LR
  routes["api/routes.py<br/>REST: objects, links, aggregate,<br/>functions, actions, SAR, pipeline"]
  security["core/security.py<br/>demo token, groups"]
  registry["ontology/registry.py<br/>ontology.yaml: types, links,<br/>actions, functions"]
  query["ontology/query.py<br/>where-filter to JSONB SQL"]
  store["ontology/store.py<br/>search, aggregate, links,<br/>edits + log in one transaction"]
  actions["ontology/actions.py<br/>criteria and side effects<br/>(four-eyes, case numbering)"]
  functions["services/functions.py<br/>network, risk summary,<br/>timeline, deadline"]
  sar["domain/sar.py<br/>validator, citations, deadlines"]
  drafter["services/sar_drafting.py<br/>prompt, schema, template fallback"]
  llm["llm/clients.py<br/>live, record, replay"]

  routes --> security
  routes --> store
  routes --> actions
  routes --> functions
  routes --> drafter
  store --> query
  store --> registry
  actions --> store
  actions --> sar
  functions --> store
  drafter --> sar
  drafter --> llm
```

`domain/sar.py` has no I/O. It is the same logic as the TypeScript Function in
`foundry/functions-typescript/src/sar.ts`, and both are tested against
`foundry/ontology/test-vectors/sar.json`.

## Data pipeline

```mermaid
flowchart LR
  subgraph raw["raw + reference + writeback"]
    core["core banking"]
    dig["digital onboarding"]
    card["card platform"]
    trs["treasury"]
    ledger["core ledger log<br/>(incremental)"]
    disp["legacy dispositions"]
    wl["watchlist"]
    wb["ER review decisions<br/>(writeback)"]
  end
  subgraph clean["clean"]
    recs["source records<br/>(names, addresses, phones,<br/>dates standardised)"]
    txns["transactions"]
  end
  subgraph resolution["resolution"]
    er["resolve_entities<br/>Splink + constrained clustering"]
  end
  subgraph enriched["enriched"]
    ent["entities"]
    net["network edges"]
    feat["customer-period features"]
    scr["watchlist screening"]
  end
  subgraph monitoring["monitoring"]
    alerts["alerts: 9 rules +<br/>gradient-boosted scorer"]
    report["model report"]
  end
  ont["ontology datasets<br/>(12, one per object type)"]

  core & dig & card & trs --> recs --> er
  wb --> er
  ledger --> txns
  er --> ent --> feat
  txns --> net & feat
  wl --> scr
  ent --> scr
  feat --> alerts
  disp --> alerts
  alerts --> report
  ent & net & alerts & scr --> ont
```

Each transform declares its inputs, outputs and data checks in `transforms.api` form. A failing
check with `on_error=FAIL` fails the build; `WARN` checks are reported on the Pipeline page. The
pipeline runs twice in `make data`: once on the first extract and again after the core ledger's
second sync batch, so the incremental path is exercised on every build.

## Ontology

```mermaid
erDiagram
  Entity ||--o{ SourceRecord : "resolved from"
  Entity ||--o{ Account : owns
  Account ||--o{ Transaction : posts
  Transaction }o--o| Counterparty : "with"
  Entity ||--o{ Alert : "alerted on"
  Alert }o--o| Case : "escalated to"
  Case ||--o{ Evidence : "exhibits"
  Entity ||--o{ ScreeningHit : "screened"
  Counterparty ||--o{ ScreeningHit : "screened"
  WatchlistEntry ||--o{ ScreeningHit : "listed as"
  SourceRecord ||--o{ MatchCandidate : "left / right"
```

`MoneyFlow` objects (entity or counterparty to entity or counterparty, with totals by channel)
back the network graph and are read by the `entityNetwork` Function rather than through links.

Actions and who can submit them:

| Action | Who | Key criteria |
|---|---|---|
| `escalateAlert`, `dismissAlert` | analyst, senior investigator | alert still open |
| `assignCase` | senior investigator, BSA officer | case active; assignee is an investigator |
| `addCaseEvidence` | analyst, senior investigator | case active; transaction not already an exhibit |
| `resolveScreeningHit` | senior investigator, BSA officer | hit unresolved |
| `reviewMatchCandidate` | senior investigator, admin | pair not yet decided |
| `saveSarDraft` | senior investigator | case accepts a narrative at this stage |
| `submitSarForApproval` | senior investigator | saved narrative passes `validateSarNarrative` |
| `returnSarForRework`, `fileSar` | BSA officer | SAR awaiting approval; four-eyes rule |
| `closeCaseNoSar` | senior investigator, BSA officer | case active |

The platform admin persona passes every group check, for operating the demo.

## SAR drafting: from evidence to a filed report

```mermaid
sequenceDiagram
  actor Inv as Investigator
  participant Web
  participant API
  participant Drafter as SAR drafter
  participant Claude
  actor BSA as BSA officer

  Inv->>Web: Draft from exhibits
  Web->>API: POST /api/sar/cases/{id}/draft
  API->>Drafter: evidence pack (E1..En, escaped)
  alt recorded or live
    Drafter->>Claude: one call, JSON schema, adaptive thinking
    Claude-->>Drafter: paragraphs with citations, typologies,<br/>instruction-like evidence
  else replay miss
    Drafter->>Drafter: template from the same evidence
  end
  Drafter->>API: draft + validateSarNarrative
  API-->>Web: draft and validation (nothing saved)
  Inv->>Web: edits; each edit is re-validated
  Inv->>API: saveSarDraft, then submitSarForApproval
  Note over API: blocked unless every paragraph cites<br/>evidence and every amount matches it
  BSA->>API: fileSar
  Note over API: refused if BSA drafted or submitted it
```

## Deployment views

- **Compose** (`make up`): Postgres, the pipeline-and-seed job, API and web, each with a health
  check; the web image is a Next.js standalone build.
- **Cloud Run** (`infra/terraform`): the API as a Cloud Run service, the pipeline and seed as a
  Cloud Run Job, Artifact Registry, and Secret Manager for the database URL, JWT secret and API
  key. Postgres is external (Neon or Cloud SQL); the web app deploys to Vercel. Validated in CI
  with `terraform validate`; not applied from CI.
