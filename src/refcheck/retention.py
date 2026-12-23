"""Deleting checks and their derived data, on request or after the retention period."""

import logging
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from refcheck.db.models import (
    Check,
    CheckStatus,
    Flag,
    GrobidCache,
    LLMCallRecord,
    Manuscript,
    Reference,
    StageResult,
    utcnow,
)
from refcheck.service_config import RetentionConfig
from refcheck.storage import Storage

log = logging.getLogger(__name__)


def delete_check(session: Session, storage: Storage, check_id: str) -> None:
    """Delete a check, its PDF and everything derived from it, and commit."""
    manuscript = session.get(Manuscript, check_id)
    if manuscript is not None:
        storage.delete(manuscript.storage_uri)
        others = select(Manuscript.check_id).where(
            Manuscript.sha256 == manuscript.sha256, Manuscript.check_id != check_id
        )
        if session.scalar(others.limit(1)) is None:
            session.execute(delete(GrobidCache).where(GrobidCache.sha256 == manuscript.sha256))
    for table in (StageResult, Reference, Flag, LLMCallRecord, Manuscript):
        session.execute(delete(table).where(table.check_id == check_id))
    session.execute(delete(Check).where(Check.id == check_id))
    session.commit()


def purge(session: Session, storage: Storage, config: RetentionConfig) -> tuple[int, int]:
    """Delete expired checks and fail lost ones. Returns both counts."""
    now = utcnow()
    expired = session.scalars(select(Manuscript.check_id).where(Manuscript.expires_at < now)).all()
    for check_id in expired:
        delete_check(session, storage, check_id)
    session.execute(
        delete(GrobidCache).where(GrobidCache.created_at < now - timedelta(days=config.days))
    )
    lost = session.scalars(
        update(Check)
        .where(
            Check.status.in_([CheckStatus.QUEUED, CheckStatus.RUNNING]),
            Check.created_at < now - timedelta(minutes=config.stale_after_minutes),
        )
        .values(status=CheckStatus.FAILED, completed_at=now)
        .returning(Check.id)
        .execution_options(synchronize_session=False)
    ).all()
    session.commit()
    log.info("purge finished", extra={"deleted": len(expired), "lost": len(lost)})
    return len(expired), len(lost)
