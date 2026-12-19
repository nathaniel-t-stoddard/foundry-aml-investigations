# 0006. Synthetic data must be byte-for-byte reproducible

- Status: accepted
- Date: 2026-12-19

## Context

Every figure in the README comes from `make bench` and `make eval` on generated data. If the data
changes between runs, so do the figures, and nobody can reproduce them. The sister project
(`foundry-fleet-readiness`) found this the hard way: a loop over a Python `set` consumed random
draws in a different order per process, because string hashing is randomised.

## Decision

- The generator uses a fixed business date (2026-12-19) and a seeded RNG, and never iterates over
  sets or other unordered collections without sorting.
- Transforms that deduplicate use stable sorts (`maintain_order=True`), so a tie can't change
  which record wins; clustering orders links by probability, then record ids.
- `test_generator_is_reproducible_across_processes` generates the same world under two different
  `PYTHONHASHSEED` values and requires identical bytes.
- Refactors of the generator are checked by diffing its full output before and after.

## Consequences

- Planted typologies, watchlist matches and ground-truth record links stay fixed, so ER, alert
  and screening metrics are comparable between runs.
- Cases opened by Actions get a random id suffix (`CASE-261219-40A79`), as they would in
  production, so tests and the screenshot script find cases by status, never by id.
