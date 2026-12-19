# 0007. Review decisions flow back through a writeback dataset

- Status: accepted
- Date: 2026-12-19

## Context

Data stewards decide `MatchCandidate` pairs in the app (`reviewMatchCandidate`). Those decisions
must change who the customers are, which means re-running entity resolution, which happens in the
pipeline, not in the API.

## Options

1. Merge or split entities directly in the object store. Fast feedback, but the pipeline would
   overwrite the change on the next build, and backing datasets would disagree with the objects.
2. **Foundry's writeback pattern**: export the decisions to a writeback dataset that the pipeline
   reads as an input, then rebuild.

## Decision

Option 2. `aml-pipeline --apply-review-decisions` (also `make apply-decisions`) exports every
reviewed candidate (`version > 1` or `source = action`, with `reviewedAt` set) as a full snapshot
to `/AmlInvestigations/writeback/er_review_decisions`, then rebuilds. `combine_decisions` lets the
newest app decision on a pair override legacy steward decisions, and clustering treats them as
constraints (ADR 0003).

## Consequences

- One source of truth: the next build reflects every decision, and lineage shows the writeback
  dataset feeding `resolve_entities`.
- Decisions take effect at the next build, not instantly. The app says so on the Record matching
  page.
- Re-exporting is idempotent because the writeback dataset is a snapshot, not an append log.
