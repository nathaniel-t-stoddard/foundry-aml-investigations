# 0002. Store Ontology objects as JSONB rows in Postgres

- Status: accepted
- Date: 2026-12-19

## Context

The emulator serves twelve object types defined in YAML, the largest being 144k transactions and
19k money flows. They need filtered search, aggregation, link traversal and transactional edits
from Actions, and the schema changes as the Ontology does.

## Options

1. One table per object type, generated from the YAML. Fast and typed, but every Ontology change
   needs a migration, and the query layer has to know every table.
2. A graph database. Natural for the money-flow network, but a second datastore to run, and
   aggregation is weaker.
3. **One `ontology_objects` table**: `(object_type, primary_key)` key, `properties` JSONB, a
   `source` column (dataset or action), plus an append-only action log.

## Decision

Option 3. The where-filter compiler (`ontology/query.py`) turns OSDK-style filters into JSONB
expressions, casting by the property types in the YAML. Links resolve through foreign-key
properties declared in the YAML. Properties listed under `indexedProperties` get expression
indexes when the indexer runs, so foreign keys and status filters stay fast at 144k objects.
Action edits and their log entry commit in one transaction.

The two-step money-flow network (`entityNetwork`) is a Function over `MoneyFlow` objects rather
than graph storage: two indexed lookups cover the neighbourhood an investigator reads.

## Consequences

- Adding an object type or property needs no migration: change the YAML and reseed.
- Search, aggregation, traversal and the network Function answer in single-digit milliseconds at
  p50 on the demo world (`docs/benchmarks.md`).
- Objects edited by Actions are marked `source = action`, so reindexing the datasets keeps them.
  This mirrors how Foundry keeps user edits separate from backing datasets.
