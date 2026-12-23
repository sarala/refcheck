"""Hands work to the worker: Cloud Tasks in production, in-process with DEV_INLINE=1."""

import json
from functools import lru_cache
from typing import Any

from fastapi import BackgroundTasks

from refcheck.config import Settings

# Longest a task may run before Cloud Tasks gives up on the attempt. Matches the worker's
# request timeout in deploy/cloudrun/worker.yaml.
DISPATCH_DEADLINE_SECONDS = 900


@lru_cache
def _client() -> Any:
    from google.cloud import tasks_v2

    return tasks_v2.CloudTasksClient()


def enqueue(settings: Settings, queue: str, path: str, check_id: str) -> None:
    """Create an HTTP task that calls the private worker service with an identity token."""
    from google.cloud import tasks_v2
    from google.protobuf import duration_pb2

    client = _client()
    task = tasks_v2.Task(
        http_request=tasks_v2.HttpRequest(
            http_method=tasks_v2.HttpMethod.POST,
            url=f"{settings.worker_url}{path}",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"check_id": check_id}).encode(),
            oidc_token=tasks_v2.OidcToken(
                service_account_email=settings.tasks_service_account,
                audience=settings.worker_url,
            ),
        ),
        dispatch_deadline=duration_pb2.Duration(seconds=DISPATCH_DEADLINE_SECONDS),
    )
    parent = client.queue_path(settings.google_cloud_project, settings.google_cloud_region, queue)
    client.create_task(parent=parent, task=task, timeout=10)


def dispatch_check(settings: Settings, check_id: str, background: BackgroundTasks) -> None:
    if settings.dev_inline:
        # Imported here: the pipeline pulls in DSPy, which would slow the API's cold start.
        from refcheck.worker.tasks import run_inline

        background.add_task(run_inline, check_id)
    else:
        enqueue(settings, settings.checks_queue, "/tasks/run-check", check_id)


def dispatch_webhook(settings: Settings, check_id: str) -> None:
    enqueue(settings, settings.webhooks_queue, "/tasks/deliver-webhook", check_id)
