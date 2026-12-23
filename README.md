# RefCheck

Reference integrity checks for scholarly manuscripts. RefCheck parses a manuscript, resolves its references and authors against open scholarly data (Crossref, OpenAlex, Retraction Watch), and reports evidence-backed signals such as retracted or unresolvable references. Design: [docs/SPEC.md](docs/SPEC.md).

> The hosted demo uses free-tier services and is for open access papers only. Do not upload unpublished manuscripts.

## Architecture

![RefCheck architecture: a PDF goes from the website through a queue to a worker, which runs six steps and saves the report](docs/images/architecture.png)

The public API and the worker are separate Cloud Run services built from one image. Rules raise every flag; the LLM only reviews them. Not shown: secrets, logs and traces, and the spend cap. Details are in [ADR 7](docs/decisions/0007-production-service.md) and [ADR 8](docs/decisions/0008-deployment.md).

## Status

**M0 skeleton:** FastAPI app, Alembic migrations, health checks, and `POST /v1/checks` that stores a PDF and runs a no-op job inline. CI runs lint, types, unit tests, and an end-to-end test on Postgres and Redis.

**M1 reference resolution:** each parsed reference is linked to Crossref and OpenAlex through verified identifiers or scored candidate search (a DOI in neither is looked up at doi.org), and stored with a status (`matched`, `ambiguous`, `unresolved`), a confidence and an explanation. See [ADR 3](docs/decisions/0003-reference-resolution.md) and [ADR 9](docs/decisions/0009-doi-org.md).

**M2 evaluation:** `refs-oa-200`, 200 open access papers with the publisher's reference list as gold, and `make eval` / `make eval-compare` for precision, recall, calibration, latency and cost before and after a change. See [ADR 4](docs/decisions/0004-eval-harness.md) and [eval/](eval/).

**M3 integrity checks:** retraction status from Crossref, Retraction Watch and OpenAlex; checks C1 (retracted, concern, corrected references), C2 (unresolvable references and wrong DOIs), C3 (self-citation), C4 (journal, author and author-group concentration) and C5 (author retraction history), each flag with severity, confidence, explanation and evidence links; report as JSON or HTML. Recall per check is measured on the `synthetic-injection` set. See [ADR 5](docs/decisions/0005-integrity-checks.md).

**M4 LLM review:** DSPy modules on Gemini read the passages that cite a retracted work, rate the relevance of concentrated references, and settle ambiguous reference matches. Every call is cached, throttled and recorded with tokens, cost and latency. Without a key the report is rule-based only. See [ADR 6](docs/decisions/0006-llm-review.md).

**M5 production:** public demo page, API keys, a private worker behind Cloud Tasks, PDFs in Cloud Storage, signed webhooks, usage caps, 7-day retention, structured logs and traces. It runs on Google Cloud, where the deployment test checked a published paper in 78 seconds and flagged its retracted reference. See [ADR 7](docs/decisions/0007-production-service.md), [ADR 8](docs/decisions/0008-deployment.md) and the [runbook](docs/runbook.md).

## API

`/v1` endpoints need `Authorization: Bearer <key>`; a client sees only its own checks. The demo page is at `/`.

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | The process is up |
| GET | `/ready` | The database, and Redis and GROBID if configured, answer |
| POST | `/v1/checks` | Upload a PDF (`file`, optional `external_id` and `callback_url`, optional `Idempotency-Key` header). Returns `202` with the check |
| GET | `/v1/checks/{id}` | Status of a check and its pipeline stages |
| GET | `/v1/checks/{id}/report` | Flags, references and summary as JSON; `?format=html` for the HTML report |
| GET | `/v1/checks/{id}/references` | Resolved references with candidates and decision paths |
| DELETE | `/v1/checks/{id}` | Delete the manuscript and all derived data |
| GET | `/v1/webhook-secret` | Secret that signs this client's webhooks |

## Development

```
uv sync
make check              # ruff, mypy --strict, unit tests (SQLite, no Docker)
make test-integration   # needs DATABASE_URL (Postgres) and REDIS_URL; runs in CI
make eval SPLIT=dev     # resolution on the dev split from publisher reference lists
make eval SET=synthetic-injection SPLIT=dev   # recall per check (C1 to C5)
make eval-compare BASE=eval/runs/<base> HEAD=eval/runs/<head>
make eval SET=relevance-pairs SPLIT=dev LLM=gemini-3.5-flash-lite   # an LLM module, needs GEMINI_API_KEY
make load-retractions   # load the Retraction Watch CSV into DATABASE_URL
```

Full runs with GROBID and LLM runs use the `eval` workflow (Actions, manual trigger).

## Deployment

`deploy/gcp-setup.sh` prepares a Google Cloud project once, from Cloud Shell. After that the `deploy` workflow builds the image, migrates the database and updates the Cloud Run services on every merge to `main`. The public site is closed by default; the `demo` workflow opens it for a few hours or closes it. Free-tier use is tracked in [docs/costs.md](docs/costs.md).

See [SECURITY.md](SECURITY.md) for secret handling and [docs/decisions/](docs/decisions/) for design decisions.

## License

The code is released under the [MIT License](LICENSE). Article text and metadata in `eval/datasets/` and `tests/fixtures/` come from open access papers and open scholarly data and keep their original terms; see the datasheets in `eval/datasets/`.
