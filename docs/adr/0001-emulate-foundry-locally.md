# 0001. Emulate Foundry locally

- Status: accepted
- Date: 2026-12-19

## Context

The project has to show Foundry engineering (transforms, Ontology, Functions, Actions, writeback,
AIP Logic, OSDK) to people who judge it from a GitHub repository. There is no personal Foundry
stack, and reviewers can't run code that only works inside one.

## Decision

Write the Foundry-facing code in Foundry's own shapes and run it on a small local emulator:

- transforms use `transforms.api` and run on `foundry-local`, a runtime for the subset of that API
  they use (snapshot and incremental outputs, data checks, transactions);
- `ontology.yaml` drives a generic Ontology API whose request and response shapes follow the OSDK
  2.x REST API: search, aggregate, links, Functions, Actions with submission criteria, action log;
- TypeScript Functions use `@osdk/functions` and share test vectors with the Python implementation
  the API runs, so the two can't drift;
- the web app talks to the Ontology through an `OntologyClient` interface with a local client and
  an OSDK client;
- the SAR drafter is specified as an AIP Logic function (`foundry/aip/sar-drafting.md`) and runs
  locally as one Messages API call.

Every README states: Foundry-native code plus a local emulator, not deployed to a Foundry stack.

## Consequences

- Anyone can run and test the whole system with `make up`, and CI exercises it end to end.
- The emulator covers only the API surface this project uses. Foundry behavior outside it is not
  claimed. `docs/foundry-mapping.md` lists what is verified and what isn't.
- Files under `functions-typescript/src/foundry-only/` depend on code Foundry generates and can't
  be compiled here.
