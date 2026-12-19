# Foundry mapping

This repository is **Foundry-native code plus a local emulator. It has not been deployed to a
Foundry stack.** Each Foundry concept below has a local stand-in, so the whole system runs and is
tested on a laptop. The tables say which Foundry pieces were verified and how.

## Component map

| Foundry | In this repository | Local stand-in |
|---|---|---|
| Python transforms repository (`transforms.api`) | `foundry/transforms-python/` (24 transforms: clean, resolution, enriched, monitoring, Ontology-backing) | `foundry/foundry-local/`: a runtime for the subset of `transforms.api` this code uses (`@transform.using`, `@incremental`, `Input`/`Output`, lightweight Polars inputs and outputs, `Check` expectations) over Parquet files with transactions |
| Datasets and transactions (SNAPSHOT, APPEND) | dataset paths in `aml_investigations/paths.py` | `foundry_local.store.DatasetStore`: Parquet files with a transaction log per dataset |
| Incremental transform | `clean_core_transaction_log` (`@incremental`), appending the core ledger's second sync batch | the same decorator, run by the local runner |
| Data expectations and build checks | `Check(...)` on outputs, `FAIL` or `WARN` | evaluated by the local runner; `FAIL` fails the build, results shown on the Pipeline page |
| Data lineage | inputs and outputs declared on each transform | `_lineage.json`, written by the runner and drawn on the Pipeline page |
| Entity resolution at scale | Splink in `resolve_entities` (DuckDB backend here) | the same transform; in Foundry it would use Splink's Spark backend on a Spark transform |
| Model training inside a transform | the alert scorer and its backtest report in `datasets/monitoring.py` | the same transform. A Foundry deployment would likely move training to a model asset with `palantir_models` and keep scoring in the transform |
| Ontology (object types, links, Action types) | `foundry/ontology/ontology.yaml` (12 object types, 14 links, 11 Actions, 5 Functions) | `backend/app/ontology/`: the registry loads the YAML, objects are indexed into Postgres JSONB, Actions run with submission criteria |
| Ontology object indexing (Funnel) | the `ontology_*` transforms produce one backing dataset per object type | `aml-seed`: indexes the backing datasets, creates expression indexes for `indexedProperties`, keeps objects edited by Actions |
| Writeback dataset | `/AmlInvestigations/writeback/er_review_decisions`, read by `resolve_entities` | `aml-pipeline --apply-review-decisions` exports `reviewMatchCandidate` edits and rebuilds |
| Functions on Objects (TypeScript v2) | `foundry/functions-typescript/src/functions/` (`validateSarNarrative`, `sarDeadline`) | shared logic in `src/sar.ts`, tested against `foundry/ontology/test-vectors/sar.json`; the emulator runs the Python twin in `backend/app/domain/sar.py` against the same vectors |
| Functions that read the Ontology | `foundry/functions-typescript/src/foundry-only/entityNetwork.ts` | `backend/app/services/functions.py` (same traversal over `MoneyFlow`) |
| OSDK 2.x (TypeScript) | `frontend/lib/ontology/osdk.ts` | `frontend/lib/ontology/local.ts`. Both implement one `OntologyClient` interface; the OSDK client is used when `NEXT_PUBLIC_FOUNDRY_URL` is set |
| AIP Logic function | `foundry/aip/sar-drafting.md` (`draftSarNarrative`) | `backend/app/services/sar_drafting.py` (one Messages API call with a JSON schema) |
| Workshop / Slate application | `frontend/` (Next.js) | the same app, served locally |

## Verification status

| Piece | Verified how | Not verified |
|---|---|---|
| Transforms | Run end to end under `foundry_local` and checked against the generator's ground truth: entity-resolution F1, typology coverage, planted watchlist matches, masking, links (`foundry/transforms-python/tests`). | Running inside a Foundry Code Repository. `conda_recipe/meta.yaml` is a template. |
| Incremental transform | The second sync batch is appended only, with a test (`test_builds_succeed_and_ledger_is_incremental`). | Foundry's incremental semantics beyond APPEND inputs (for example, snapshot fallbacks after a schema change). |
| Splink | Trained and scored locally on DuckDB; results in `docs/benchmarks.md`. | The Spark backend inside Foundry. |
| Ontology spec | The registry validates the YAML (keys, links, Action parameters). API and Action tests run against it. | The YAML is not a Foundry import format; you recreate it in Ontology Manager. |
| TypeScript Functions in `src/functions/` | Type-checked against `@osdk/functions` and unit-tested with the shared test vectors (`pnpm test`). | Publishing and running in Foundry. |
| `src/foundry-only/*.ts` | Written against the OSDK 2.x client API. | Not compiled here: it imports the repository's generated `@ontology/sdk`, which only exists in Foundry. |
| Web OSDK client | Compiles against `@osdk/client` 2.107 (`pnpm typecheck`). | Never run against a live stack (OAuth flow, link traversal, aggregation result shapes). |
| SAR drafter as AIP Logic | Spec only. The emulator version is covered by unit and integration tests and the eval. | Building it in AIP Logic. |
| Writeback | Exported, rebuilt and re-clustered locally, with tests for decision precedence and constraints. | Foundry's Action-backed writeback datasets and their permissions. |

## Moving to a Foundry stack

1. Create a Python transforms repository and copy in `aml_investigations/`. Point the raw paths at
   your synced source datasets (core banking, onboarding, card, treasury, legacy dispositions,
   watchlist). Switch Splink to its Spark backend for production volumes.
2. Create the object types, links and Actions in Ontology Manager from `ontology.yaml`, backed by
   the `ontology_*` datasets. Configure `reviewMatchCandidate` to write to the writeback dataset.
3. Create a TypeScript v2 Functions repository. Copy `src/` (including `foundry-only/`) and the
   test vectors, and back `submitSarForApproval` with `validateSarNarrative`.
4. Build `draftSarNarrative` in AIP Logic from `foundry/aip/sar-drafting.md`.
5. Build the web app with `NEXT_PUBLIC_FOUNDRY_URL`, `NEXT_PUBLIC_FOUNDRY_CLIENT_ID` and
   `NEXT_PUBLIC_FOUNDRY_ONTOLOGY_RID` set, so it talks to the Ontology through OSDK instead of the
   emulator.
