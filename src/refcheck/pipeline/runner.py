"""Runs the pipeline for one check, saving each stage's result to stage_results.

A failed job can be retried: stages that already completed are skipped.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from refcheck.db.models import Check, CheckStatus, LLMCallRecord, StageResult, utcnow
from refcheck.pipeline.context import PipelineContext
from refcheck.pipeline.integrity import checks_stage, enrich_stage, llm_review_stage, report_stage
from refcheck.pipeline.parse import StageError, parse_stage
from refcheck.pipeline.resolve import resolve_references_stage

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


def run_check(session: Session, check_id: str, ctx: PipelineContext) -> None:
    check = session.get(Check, check_id)
    if check is None or check.status == CheckStatus.COMPLETED:
        return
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
        try:
            output = stage(session, check, ctx)
        except Exception as exc:
            session.rollback()
            # Only our own StageError messages are stored; others may echo manuscript content.
            result.error = str(exc) if isinstance(exc, StageError) else type(exc).__name__
            result.status, result.finished_at = "failed", utcnow()
            _save_llm_calls(session, check_id, ctx)
            check.status = CheckStatus.FAILED
            session.commit()
            return
        result.status, result.output, result.finished_at = "completed", output, utcnow()
        _save_llm_calls(session, check_id, ctx)
        session.commit()

    check.status = CheckStatus.COMPLETED
    check.completed_at = utcnow()
    session.commit()
