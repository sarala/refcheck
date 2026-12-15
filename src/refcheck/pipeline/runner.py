"""Runs the pipeline for one check.

In M0 the pipeline has a single no-op stage. Later milestones add parse,
resolve, enrich, checks, llm_review and report, each saved to stage_results so
a failed job can resume from the last good stage.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from refcheck.db.models import Check, CheckStatus, StageResult, utcnow

Stage = Callable[[Session, Check], dict[str, Any]]


def noop_stage(session: Session, check: Check) -> dict[str, Any]:
    return {"message": "no-op stage ran"}


STAGES: list[tuple[str, Stage]] = [("noop", noop_stage)]


def run_check(session: Session, check_id: str) -> None:
    check = session.get(Check, check_id)
    if check is None or check.status == CheckStatus.COMPLETED:
        return
    check.status = CheckStatus.RUNNING
    session.commit()

    for name, stage in STAGES:
        result = StageResult(check_id=check_id, stage=name, status="running", started_at=utcnow())
        session.merge(result)
        session.commit()
        try:
            output = stage(session, check)
        except Exception as exc:
            result.status, result.error, result.finished_at = "failed", type(exc).__name__, utcnow()
            session.merge(result)
            check.status = CheckStatus.FAILED
            session.commit()
            return
        result.status, result.output, result.finished_at = "completed", output, utcnow()
        session.merge(result)
        session.commit()

    check.status = CheckStatus.COMPLETED
    check.completed_at = utcnow()
    session.commit()
