# 0004. SAR drafting: one grounded model call, a code validator, humans file

- Status: accepted
- Date: 2026-12-19

## Context

Investigators write the narrative section of a Suspicious Activity Report from evidence they have
already collected. A model can draft it quickly, but a SAR goes to a regulator: every claim has to
trace to evidence, amounts must be exact, and filing is a legal act with four-eyes review. Case
data also contains text written by outsiders (transaction memos, customer notes), which can carry
instructions aimed at an AI.

## Options

1. An agent with tools that gathers evidence and writes the report. Flexible, but evidence
   gathering is already done by people and Actions, and an agent widens what injected text can
   influence.
2. **A single structured-output call** over the case's Evidence objects, followed by a
   deterministic validator.
3. Templates only. Safe, but leaves the investigator rewriting everything.

## Decision

Option 2, with the template kept as the fallback:

- The drafter sends the evidence pack (labelled `E1`, `E2`, … from `Evidence.seq`, escaped, inside
  an `<evidence>` block) and asks for paragraphs with citations, typologies, open questions and any
  instruction-like evidence it noticed, as JSON against a schema. Adaptive thinking, effort
  `medium` by default.
- `validateSarNarrative` checks every draft and every edit, in code: the subject is named, every
  paragraph cites evidence, citations resolve, every dollar figure (including "$1.2 million" and
  "$45k") matches the cited evidence, and no instruction text is carried over. Dates outside the
  evidence are warnings. A line that carries an amount or citation is never treated as a heading,
  so short lines can't slip past.
- Drafting saves nothing. The investigator saves with `saveSarDraft`; `submitSarForApproval` is
  blocked until validation passes; only the BSA officer can `fileSar`, and not on a SAR they
  drafted or submitted.
- With no recorded response (replay mode), the drafter returns a template built from the same
  evidence and says so in the UI.

Managed Agents and a tool loop were considered and rejected for this step: there is nothing for an
agent to decide that the case doesn't already hold.

## Consequences

- The validator is the safety property, not the prompt. It runs identically in Python (API) and
  TypeScript (Foundry Function) against shared test vectors.
- The eval (`docs/eval/README.md`) grades drafts with the same validator, with no model judge.
- The template fallback keeps CI and the public demo free and deterministic.
