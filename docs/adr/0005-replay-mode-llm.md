# 0005. Replay recorded model responses by default

- Status: accepted
- Date: 2026-12-19

## Context

CI, the public demo and reviewers' laptops should exercise the real drafting code path without an
API key, network access or cost, and give the same result every time.

## Decision

`LLM_MODE` selects the client:

| Mode | Behavior |
|---|---|
| `replay` (default) | Serves recorded responses from `backend/fixtures/llm`, keyed by the prompt version and the normalised user message (the case's evidence pack). |
| `record` | Calls the API and writes fixtures. |
| `live` | Calls the API only. |

The prompt version is a hash of the system prompt and output schema, so any prompt change
invalidates old fixtures instead of silently mixing them. A replay miss falls back to the template
draft and the UI says that it did.

## Consequences

- The eval gate in CI is free and deterministic. Until fixtures exist it grades the template path,
  which must be 100% valid.
- A fixture is tied to its evidence pack: adding evidence to a case means a new recording.
- Recording costs money and needs the owner's credentials. `make eval-record` states the number of
  calls and asks first.
