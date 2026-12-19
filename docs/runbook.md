# Runbook

Day-to-day operation of the AML investigations stack. Commands assume the repository root.

## Start, stop, reset

| Task | Command |
|---|---|
| Start everything (build images, run pipeline job, API, web) | `make up` |
| Stop (keep data) | `make down` |
| Start over: new datasets, empty database, no Action edits | `make reset` |
| Follow API and web logs | `make logs` |
| Local development with reload | `make db`, then `make dev-api` and `make dev-web` |
| Rebuild datasets and reindex objects without containers | `make data seed` |
| Apply record-matching decisions made in the app | `make apply-decisions` |

Ports: web 3102, API 8102 (OpenAPI docs at `/docs`), Postgres 5402.

The default world is 1,500 people and 200 businesses (`--people`, `--businesses`, `--seed` on
`aml-pipeline`; `AML_PEOPLE`, `AML_BUSINESSES`, `AML_SEED` for the Compose job).

## Health and telemetry

- `GET /health`: 200 `{"status":"ok"}` when the API can reach Postgres; 503
  `{"status":"unavailable","database":"unreachable"}` otherwise.
- `GET /metrics` (Prometheus):
  - `http_requests_total{method,route,status}` and the `http_request_duration_seconds` histogram;
  - `ontology_actions_total{action_type,outcome}`;
  - `sar_drafts_total{source,valid}`: how many drafts came from the model or the template, and
    whether they passed validation;
  - `llm_tokens_total{kind}` for live and record modes.
- Logs are structured JSON (structlog) outside local development. Every response carries
  `x-request-id`, which also appears in the logs.
- Traces: set `OTEL_EXPORTER_OTLP_ENDPOINT` to send OpenTelemetry spans over OTLP/HTTP.

## Common problems

| Symptom | Likely cause | Fix |
|---|---|---|
| API 503 on `/health` | Postgres unreachable or still starting | `docker compose ps db`. The API recovers on its own once the database is up. |
| Empty queues in the web app | The pipeline job hasn't finished | `docker compose logs pipeline`. The API starts only after it succeeds. |
| A draft says "Template draft" | Replay mode and no recorded response for this evidence | Expected for cases without fixtures, or after evidence changes. Run with `LLM_MODE=live` and credentials for model drafts. |
| Submit for approval stays disabled | The saved narrative fails validation | The checks panel lists each problem by paragraph. Fix them, save, then submit. |
| File SAR refused for the BSA officer | Four-eyes rule: the officer drafted or submitted this SAR | Another officer files it, or return it for rework. |
| A record-matching decision has no effect | Decisions are writeback: they apply at the next build | `make apply-decisions`. |
| Browser shows CORS errors | The web origin isn't in `CORS_ORIGINS` | Set `CORS_ORIGINS='["https://your-web-origin"]'` on the API. |
| 429 Too Many Requests | Per-client rate limit (`RATE_LIMIT_PER_MINUTE`, default 600) | Respect `Retry-After`. Raise the limit only for trusted clients. |
| Numbers differ from `docs/benchmarks.md` | Objects edited by Actions, or a different seed or size | `make reset` returns to the seeded world. Benchmarks also measure larger worlds. |
| Action rejected with 422 | Submission criteria failed (group, object state, four-eyes) | The response lists each failed criterion. The web form shows them before you submit. |

## Recording SAR drafts (costs money)

1. Sign in on your own machine: `ant auth login` (or set `ANTHROPIC_API_KEY`).
2. `make reset`, so the demo cases match the seeded world.
3. `make eval-record`. It asks for confirmation, then drafts every eval case and every open demo
   case (about 35 calls) and saves the responses to `backend/fixtures/llm/`.
4. `make eval bench` to grade the recorded drafts and update `docs/benchmarks.md`.
5. Commit the fixtures. CI then grades the model drafts on every change, in replay mode.

Changing the prompt, the schema or the evidence pack format changes the replay key, so every
fixture has to be recorded again.

## Secrets

| Secret | Where it lives | Rotate |
|---|---|---|
| `JWT_SECRET` | Compose env (local default), Secret Manager on Cloud Run | Set a new value and restart the API. Existing sessions get 401 and sign in again. |
| `DATABASE_URL` | Compose env, Secret Manager | Update the secret and roll the API and seed job. |
| `ANTHROPIC_API_KEY` | Only for live mode: Secret Manager | Add a new version; never pass it through Terraform variables or commit it. |

In production the API refuses to start with the development JWT secret or one shorter than 32 characters.

## Deploying

**Google Cloud:**
1. `terraform -chdir=infra/terraform apply -var-file=example.tfvars`, with `TF_VAR_database_url`
   set to an external Postgres (Neon or Cloud SQL).
2. Push the API image to the `image_repository` output.
3. Run the seed job (`gcloud run jobs execute <seed_job> --region <region> --wait`).
4. Deploy the web app to Vercel with `NEXT_PUBLIC_API_URL` set to the `api_url` output, and add the
   Vercel origin to `web_origin`.
