# 7. Production service

Date: 2026-12-23. Status: accepted.

## Decisions

- **Two services, one image.** The public API stores the PDF and creates a Cloud Tasks task. A private worker service receives the task and runs the pipeline, so a check does not depend on the upload request. The API does not import the pipeline, which keeps its cold start short. With `DEV_INLINE=1` the same code runs in-process.
- **Service-to-service calls use Google identity tokens.** Cloud Tasks calls the worker, and the worker calls GROBID, with an OIDC token that Cloud Run checks. Neither service accepts public traffic.
- **Retries resume.** Network, database and busy-server errors put a check back to `queued` and answer 503, so Cloud Tasks runs it once more, skipping completed stages. Other errors fail the check at once: a damaged PDF does not improve on a second try.
- **Caps are counted in the database.** `daily_usage` counts accepted checks under a row lock and outlives the purge, so the daily and monthly caps in `config/service.toml` hold across restarts. The monthly cap is set so that a month in which every check runs into its timeouts still fits the free Cloud Run allowance.
- **The demo stores a keyed hash of the visitor's address**, never the address, and only for the per-visitor limit. It uses the last `X-Forwarded-For` entry, the one Cloud Run adds; earlier entries can be forged.
- **API keys** are random 256-bit values stored as SHA-256. A client sees only its own checks. `llm_allowed = false` keeps a client's manuscripts away from LLM providers.
- **Webhooks** carry `RefCheck-Signature: t=<unix time>,v1=<HMAC-SHA256 of "<t>.<body>">`. Each client's secret is derived from one signing secret and the client id, and read from `GET /v1/webhook-secret`. Callback hosts are resolved once, every address must be public, and the connection goes to the checked address, so DNS changes and redirects cannot reach internal services.
- **Retention.** Manuscripts and all derived data, including cached GROBID output, are deleted after 7 days by a daily job or by `DELETE /v1/checks/{id}`. The bucket's lifecycle rule is a backstop.
- **Logs and traces carry no manuscript text.** Exceptions are logged as type and code location. httpx request logging is off because Crossref query strings contain reference text.
- **Redis is optional at run time.** Redis errors count as cache misses, so using up the free quota slows checks but does not fail them.

New dependencies: `google-cloud-tasks`, `google-cloud-storage`, `google-auth`, `opentelemetry-sdk`, `opentelemetry-exporter-gcp-trace`, `pypdf` (page limit).

## Limits

The API service itself is public, so sustained traffic to it uses the free allowance even when uploads are refused. It runs at most one instance.
