.PHONY: check lint typecheck test test-integration migrate run eval eval-compare load-retractions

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

SET ?= refs-oa-200
SPLIT ?= dev
PARSER ?= jats
LLM ?=

eval:
	uv run python -m refcheck.eval.run --set $(SET) --split $(SPLIT) --parser $(PARSER) $(if $(LLM),--llm $(LLM))

eval-compare:
	uv run python -m refcheck.eval.compare $(BASE) $(HEAD)

load-retractions:
	uv run python -m refcheck.resolvers.retraction_watch
