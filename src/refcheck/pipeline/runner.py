"""Runs the pipeline for one check, saving each stage's result to stage_results.

A failed job can be retried: stages that already completed are skipped.
"""

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session

from refcheck.db.models import Check, CheckStatus, LLMCallRecord, StageResult, utcnow
from refcheck.observability import span
from refcheck.parsing.grobid import GrobidError
from refcheck.pipeline.context import PipelineContext
from refcheck.pipeline.integrity import checks_stage, enrich_stage, llm_review_stage, report_stage
from refcheck.pipeline.parse import StageError, parse_stage
from refcheck.pipeline.resolve import resolve_references_stage

log = logging.getLogger(__name__)

Stage = Callable[[Session, Check, PipelineContext], dict[str, Any]]

STAGES: list[tuple[str, Stage]] = [
    ("parse", parse_stage),
    ("resolve_references", resolve_references_stage),
    ("enrich", enrich_stage),
    ("checks", checks_stage),
    ("llm_review", llm_review_stage),
    ("report", report_stage),
]


def _save_llm_calls(session: Session, check_id: str, ctx: PipelineContext) -> None:
    if ctx.llm is None:
        return
    for call in ctx.llm.drain_calls():
        session.add(LLMCallRecord(check_id=check_id, **call.model_dump()))


def is_transient(exc: Exception) -> bool:
    """Whether running the stage again could succeed: network, database or busy-server errors."""
    if isinstance(exc, GrobidError):
        return exc.transient
    return isinstance(exc, httpx.TransportError | OperationalError | InterfaceError)


def run_check(
    session: Session, check_id: str, ctx: PipelineContext, final_attempt: bool = True
) -> CheckStatus | None:
    """Run the remaining stages and return the check's status, None if it no longer exists.

    After a transient error on an attempt that is not the last one, the check goes back to
    `queued` and the caller is expected to run it again.
    """
    check = session.get(Check, check_id)
    if check is None:
        return None
    if check.status == CheckStatus.COMPLETED:
        return CheckStatus.COMPLETED
    check.status = CheckStatus.RUNNING
    session.commit()

    for name, stage in STAGES:
        result = session.get(StageResult, (check_id, name))
        if result is not None and result.status == "completed":
            continue
        result = session.merge(
            StageResult(check_id=check_id, stage=name, status="running", started_at=utcnow())
        )
        session.commit()
        start = time.monotonic()
        try:
            with span(f"stage.{name}"):
                output = stage(session, check, ctx)
        except Exception as exc:
            session.rollback()
            # Only our own messages are stored; others may echo manuscript content.
            own = isinstance(exc, StageError | GrobidError)
            result.error = str(exc) if own else type(exc).__name__
            result.status, result.finished_at = "failed", utcnow()
            _save_llm_calls(session, check_id, ctx)
            retry = is_transient(exc) and not final_attempt
            check.status = CheckStatus.QUEUED if retry else CheckStatus.FAILED
            if not retry:
                check.completed_at = utcnow()
            session.commit()
            _log_stage(name, "retry" if retry else "failed", start, exc)
            return CheckStatus(check.status)
        result.status, result.output, result.finished_at = "completed", output, utcnow()
        _save_llm_calls(session, check_id, ctx)
        session.commit()
        _log_stage(name, "completed", start)

    check.status = CheckStatus.COMPLETED
    check.completed_at = utcnow()
    session.commit()
    return CheckStatus.COMPLETED


def _log_stage(stage: str, status: str, start: float, exc: Exception | None = None) -> None:
    latency_ms = round((time.monotonic() - start) * 1000)
    extra = {"stage": stage, "status": status, "latency_ms": latency_ms}
    # The formatter reduces the exception to its type and code locations.
    level = logging.INFO if exc is None else logging.WARNING
    log.log(level, "stage finished", extra=extra, exc_info=exc)
