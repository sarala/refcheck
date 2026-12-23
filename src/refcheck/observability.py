"""Structured logs and traces.

Nothing here may carry manuscript text, query strings or keys: exceptions are reduced to
their type and code locations, and spans hold only names, statuses and counts.
"""

import json
import logging
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from refcheck.config import Settings

_check_id: ContextVar[str | None] = ContextVar("check_id", default=None)
_STANDARD = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "color_message"}
_tracer = trace.get_tracer("refcheck")


@contextmanager
def check_scope(check_id: str) -> Iterator[None]:
    """Put the check id on every log line and root span inside the block."""
    token = _check_id.set(check_id)
    try:
        yield
    finally:
        _check_id.reset(token)


@contextmanager
def span(name: str, **attributes: str | int | float | bool) -> Iterator[Span]:
    if check_id := _check_id.get():
        attributes["refcheck.check_id"] = check_id
    # Exception messages can quote manuscript text, so only the type is recorded.
    with _tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as current:
        try:
            yield current
        except Exception as exc:
            current.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


class JsonFormatter(logging.Formatter):
    """One JSON object per line, in the fields Cloud Logging understands."""

    def __init__(self, project: str | None = None) -> None:
        super().__init__()
        self._project = project

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
        }
        entry |= {k: v for k, v in vars(record).items() if k not in _STANDARD and v is not None}
        if check_id := _check_id.get():
            entry["check_id"] = check_id
        context = trace.get_current_span().get_span_context()
        if self._project and context.is_valid:
            trace_id = f"projects/{self._project}/traces/{context.trace_id:032x}"
            entry["logging.googleapis.com/trace"] = trace_id
        if record.exc_info and record.exc_info[0] is not None:
            entry["error"] = record.exc_info[0].__name__
            frames = traceback.extract_tb(record.exc_info[2])
            entry["stack"] = [f"{f.filename}:{f.lineno} {f.name}" for f in frames]
        return json.dumps(entry, default=str)


def setup_logging(settings: Settings) -> None:
    # httpx logs full request URLs at INFO: query text, API keys and the contact email.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    if not settings.json_logs:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(settings.google_cloud_project))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers, logger.propagate = [], True
    logging.getLogger("uvicorn.access").disabled = True  # Cloud Run logs requests


def setup_tracing(settings: Settings) -> None:
    if not settings.trace_enabled:
        return
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(
        BatchSpanProcessor(CloudTraceSpanExporter(project_id=settings.google_cloud_project))
    )
    trace.set_tracer_provider(provider)


def flush_traces() -> None:
    """Export pending spans. Cloud Run stops the CPU once a request is answered."""
    provider = trace.get_tracer_provider()
    flush = getattr(provider, "force_flush", None)
    if flush is not None:
        flush(5000)
