# 0003. Resolve customers with Splink, under steward constraints

- Status: accepted
- Date: 2026-12-19

## Context

The same person or business appears in four systems (core banking, digital onboarding, the card
platform and treasury) with typos, nicknames, swapped fields, moved addresses and missing values.
Core banking keeps only the last four digits of an SSN, so the legacy rule (same SSN last four or
EIN) both merges strangers and misses real duplicates. Alerts, screening and SAR narratives are all
per customer, so a wrong merge or a missed one changes what an investigator sees.

## Options

1. Deterministic rules (exact keys, then name plus date of birth). Explainable, but precision and
   recall can't both be high on this data.
2. A supervised classifier on labelled pairs. Needs labels the bank doesn't have.
3. **Fellegi-Sunter probabilistic matching** with Splink: blocking rules, per-field comparison
   levels, m and u probabilities estimated by expectation maximisation without labels.

## Decision

Option 3, with the DuckDB backend locally (Spark in Foundry). People and businesses are separate
models with their own comparisons (nickname-canonical first name, Jaro-Winkler on names, date-of-
birth typo levels, address, phone, email, EIN).

Clustering applies human decisions as constraints, not suggestions:

- steward and app `MATCH` decisions are applied first;
- model links are then added from the most to the least likely;
- a `NO_MATCH` decision is a cannot-link constraint. A merge that would put the pair in one
  customer is skipped, even through a chain of other records. Plain connected components can
  rejoin such a pair through a third record; that happened to four records in the demo data
  before this rule existed.

Pairs between 20% and 95% probability become `MatchCandidate` objects for a data steward.

## Consequences

- Pairwise F1 against the generator's ground truth is reported next to both legacy rules in
  `docs/benchmarks.md`.
- The model's weights are visible in the app (Models page), so a reviewer can see why two records
  were or weren't merged.
- Contradictory steward decisions are flagged (`conflicting_decision`) for a person to settle.
