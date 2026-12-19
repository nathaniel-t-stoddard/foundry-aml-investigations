# Security

A STRIDE-lite threat model for the AML investigations stack, the controls in place, and what a
production deployment would still need. The data is synthetic, but the controls are built as if it
were customer financial data subject to SAR confidentiality.

## Trust boundaries

1. Browser to API (public internet).
2. API to Postgres (private network).
3. API to the Claude API (outbound, live and record modes only).
4. Case evidence to the model. Transaction memos, counterparty names and investigator notes are
   written by outsiders or by people, so the model must treat them as untrusted input. The demo
   data plants one memo that tries to instruct an "AI reviewer".

## Demo authentication, stated plainly

`POST /api/auth/token` issues a signed token for any of five personas (analyst, two senior
investigators, BSA officer, admin) **without a password**. This lets reviewers switch roles and
see authorization and the four-eyes rule at work. A real deployment replaces it with the bank's
identity provider (OIDC), or with Foundry's own auth through OSDK. The token format (HS256 JWT with
`sub`, `groups`, `iss`, `exp`) and every authorization check stay the same.

## Threats and controls

| STRIDE | Threat | Control | Evidence |
|---|---|---|---|
| Spoofing | Forged or tampered tokens | HS256 signature, issuer check, expiry. Secret at least 32 characters; the dev secret is refused in production. | `test_auth_required_and_token_tampering_rejected`, `test_short_or_empty_secret_rejected`, `test_dev_secret_rejected_in_production` |
| Spoofing | Anyone mints a privileged persona | Accepted for the demo only (see above). Replace with OIDC before real data. | Documented here |
| Tampering | A user without the role changes objects | Every Action has server-side submission criteria (group, object state), checked on validate and on apply for the signed-in user. The UI disables buttons, but the server decides. | `test_match_review_is_senior_only_and_applies_at_the_next_build`, `test_validate_only_mode_changes_nothing` |
| Tampering | A SAR is filed by the person who wrote it | `fileSar` requires the BSA officer group and a `fourEyes` criterion: refused if the officer drafted or submitted it. | `test_four_eyes_blocks_the_submitter`, `test_sar_lifecycle_with_validation_and_four_eyes` |
| Tampering | An unsupported narrative reaches the regulator | `submitSarForApproval` is blocked unless `validateSarNarrative` passes: every paragraph cites evidence, citations resolve, every amount matches cited evidence. Lines with amounts or citations can't pass as headings. | `test_model_draft_with_invented_amount_fails_validation`, `amount_hidden_in_heading` vector |
| Tampering | Injected instructions in evidence steer the draft | Evidence is escaped and fenced in an `<evidence>` block; the model is told it is data and asked to report instruction-like text, which the UI shows. The validator rejects instruction text carried into the narrative. Drafting has no tools and saves nothing. | `test_model_draft_is_validated_and_reports_injection`, `test_template_draft_is_grounded_and_never_copies_memos`, eval gate on `injectionCarried` |
| Tampering | Filter or query injection | Filters are parsed into an allowlisted operator set and compiled into parameterized SQLAlchemy expressions. Property names are checked against the Ontology. | `test_compile_uses_bound_parameters`, `test_unknown_property_and_operator_rejected` |
| Repudiation | No record of who changed what | Append-only action log: user, parameters, edits (before and after), origin (`ui`, `sar-draft`, `api`, `seed`), timestamp. Shown on the Activity page. | `test_actions.py` |
| Information disclosure | Identifiers exposed to every user | The Ontology publishes a masked tax ID (`•••••4608`) and a device count, never the raw tax ID or device ids. | `test_sensitive_identifiers_are_masked`, `test_ontology_datasets_link_and_mask` |
| Information disclosure | Browser-side data exposure | CORS allowlist (unknown origins get no grant). `nosniff`, `DENY` framing and referrer policy headers on API and web. | `test_unknown_origins_get_no_cors_grant`, `test_security_headers_present`, `next.config.ts` |
| Information disclosure | Secrets in code or images | Secrets only from env or Secret Manager. `.env*` git-ignored. gitleaks in CI over full history. Terraform never takes the Anthropic key as a variable. | `.gitleaks.toml`, `ci.yml`, `infra/terraform/main.tf` |
| Denial of service | Request floods, oversized inputs | Per-client rate limit with `Retry-After` (preflights exempt, 429s keep CORS headers). Page size at most 1,000, at most 3 group-by keys, narratives at most 20,000 characters. | `test_preflights_are_not_rate_limited_and_429_keeps_cors`, `api/schemas.py`, `ontology.yaml` |
| Denial of service | Runaway model cost | Replay mode by default. Live mode needs explicit credentials. One call per draft with a token cap; `make eval-record` states the call count and asks first. | `llm/clients.py`, `Makefile` |
| Elevation of privilege | Vulnerable dependencies or base images | trivy fails CI on fixable HIGH or CRITICAL findings in either image. pip-audit and pnpm audit run on every change. Actions and scanner images are pinned by digest. | `ci.yml` |
| Elevation of privilege | Container breakout | Non-root users (API uid 10001; web on distroless Node, uid 65532, no shell or package manager). | `backend/Dockerfile`, `frontend/Dockerfile` |

## Supply chain

- Lockfiles for Python (`uv.lock`) and Node (`pnpm-lock.yaml`), installed with `--frozen`.
- The web runtime image is distroless. The API image installs Debian security updates at build
  time.
- Both images had zero fixable HIGH or CRITICAL findings when last scanned (trivy 0.77,
  2026-12-19).

## Before real data

- Replace persona tokens with OIDC and map identity-provider groups to the five roles.
- SAR confidentiality: restrict case and narrative visibility to the investigation team (object-
  level permissions in Foundry, row-level security here), and never show SAR status to
  customer-facing staff.
- Terminate TLS at the load balancer and add HSTS.
- Use managed Postgres with encryption at rest, private networking and automated backups.
- Ship the action log to tamper-evident storage with the bank's retention period (five years for
  SAR records in the US), and alert on unusual Action volumes.
- In live mode, confirm the model provider's data-handling terms meet the bank's policy for
  customer data before any real evidence is sent.
