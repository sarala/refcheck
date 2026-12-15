.PHONY: check lint typecheck test test-integration migrate run

check: lint typecheck test

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

test:
	uv run pytest

test-integration:
	uv run alembic upgrade head
	uv run pytest -m integration -s

migrate:
	uv run alembic upgrade head

run:
	uv run uvicorn refcheck.api.app:app --reload
