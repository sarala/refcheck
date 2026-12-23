"""Worker service: the HTTP target of the Cloud Tasks queues.

Deployed without public access; Cloud Run checks the caller's identity token. An answer
outside 2xx makes Cloud Tasks try again with backoff.
"""

from typing import Annotated

from fastapi import FastAPI, Header, Response, status
from pydantic import BaseModel

from refcheck.config import get_settings
from refcheck.db.models import CheckStatus
from refcheck.observability import flush_traces, setup_logging, setup_tracing
from refcheck.service_config import load_service_config
from refcheck.worker.tasks import deliver_webhook, process_check


class Task(BaseModel):
    check_id: str


RetryCount = Annotated[int, Header(alias="X-CloudTasks-TaskRetryCount")]


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings)
    setup_tracing(settings)
    attempts = load_service_config(settings.config_dir).tasks
    app = FastAPI(title="RefCheck worker", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/tasks/run-check")
    def run_check_task(task: Task, retry_count: RetryCount = 0) -> Response:
        try:
            final = retry_count + 1 >= attempts.check_attempts
            result = process_check(task.check_id, final_attempt=final)
        finally:
            flush_traces()
        return _answer(result != CheckStatus.QUEUED)

    @app.post("/tasks/deliver-webhook")
    def deliver_webhook_task(task: Task, retry_count: RetryCount = 0) -> Response:
        try:
            final = retry_count + 1 >= attempts.webhook_attempts
            done = deliver_webhook(task.check_id, final_attempt=final)
        finally:
            flush_traces()
        return _answer(done)

    return app


def _answer(done: bool) -> Response:
    code = status.HTTP_204_NO_CONTENT if done else status.HTTP_503_SERVICE_UNAVAILABLE
    return Response(status_code=code)
