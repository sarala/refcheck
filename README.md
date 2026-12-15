# RefCheck

Reference integrity checks for scholarly manuscripts. RefCheck parses a manuscript, resolves its references and authors against open scholarly data (Crossref, OpenAlex, Retraction Watch), and reports evidence-backed signals such as retracted or unresolvable references. Design: [docs/SPEC.md](docs/SPEC.md).

> The hosted demo uses free-tier services and is for open access papers only. Do not upload unpublished manuscripts.

## Status

**M0 skeleton:** FastAPI app, Alembic migrations, health checks, and `POST /v1/checks` that stores a PDF and runs a no-op job inline. CI runs lint, types, unit tests, and an end-to-end test on Postgres and Redis.

**M1 reference resolution:** each parsed reference is linked to Crossref and OpenAlex through verified identifiers or scored candidate search, and stored with a status (`matched`, `ambiguous`, `unresolved`), a confidence and an explanation. See [ADR 3](docs/decisions/0003-reference-resolution.md).

## API (so far)

| Method | Path | What it does |
|---|---|---|
| GET | `/healthz` | The process is up |
| GET | `/readyz` | The database and Redis (if configured) answer |
| POST | `/v1/checks` | Upload a PDF (`file`, optional `external_id`, optional `Idempotency-Key` header). Returns `202` with the check |
| GET | `/v1/checks/{id}` | Status of a check and its pipeline stages |

## Development

```
uv sync
make check              # ruff, mypy --strict, unit tests (SQLite, no Docker)
make test-integration   # needs DATABASE_URL (Postgres) and REDIS_URL; runs in CI
```

See [SECURITY.md](SECURITY.md) for secret handling and [docs/decisions/](docs/decisions/) for design decisions.
