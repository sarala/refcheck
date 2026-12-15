# 1. M0 skeleton choices

Date: 2026-12-15. Status: accepted.

## Context

M0 needs an API that accepts a PDF, stores it, and runs a job to completion, with tests that need no Docker and an integration test on real Postgres and Redis.

## Decisions

- **Synchronous SQLAlchemy 2 with psycopg 3**, not async. The API is small, FastAPI runs sync routes in a thread pool, and sync code is easier to test and reason about. HTTP clients to Crossref and OpenAlex (M1) will still be async with httpx, where concurrency matters most.
- **SQLite for unit tests, Postgres for integration tests.** Unit tests run the real Alembic migration on a throwaway SQLite file, so they need no Docker. The integration job in CI runs the same migration against Postgres 16 and Redis 7 service containers. Columns avoid Postgres-only types for now; `jsonb` can come later if needed.
- **Inline jobs via FastAPI background tasks** when `DEV_INLINE=1`. The API answers `202 Accepted` straight away, then runs the job. In M5 this becomes a Cloud Tasks HTTP push to the worker service, calling the same `run_check` function.
- **Local disk storage** behind a small `Storage` interface. A Cloud Storage backend with a 7-day lifecycle rule replaces it in M5.
- **Idempotency** through an optional `Idempotency-Key` header with a unique constraint.
- **Upload checks:** size limit from settings and a `%PDF-` magic-byte check, rather than trusting the client's content type.

## Consequences

Switching to async database access later would touch the session layer and routes, but not the pipeline stage interface.
