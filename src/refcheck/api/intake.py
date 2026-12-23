"""Accepting a manuscript: validation, usage caps, storage and hand-over to the worker.

Shared by the API and the demo page.
"""

import hashlib
import io
import logging
from datetime import timedelta

from fastapi import BackgroundTasks, HTTPException, UploadFile, status
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from refcheck.config import Settings
from refcheck.db.models import (
    Check,
    CheckSource,
    CheckStatus,
    DailyUsage,
    Manuscript,
    utcnow,
)
from refcheck.service_config import LimitsConfig, load_service_config
from refcheck.storage import make_storage
from refcheck.worker.dispatch import dispatch_check

log = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"


def read_pdf(file: UploadFile, settings: Settings) -> bytes:
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        limit = settings.max_upload_bytes // (1024 * 1024)
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"File too large (limit {limit} MB)")
    if not data.startswith(PDF_MAGIC):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File is not a PDF")
    max_pages = load_service_config(settings.config_dir).limits.max_pages
    pages = _page_count(data)
    if pages is not None and pages > max_pages:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"Too many pages ({pages}, limit {max_pages})"
        )
    return data


def _page_count(data: bytes) -> int | None:
    """None if pypdf cannot tell. GROBID, which has its own timeout, then decides."""
    try:
        return PdfReader(io.BytesIO(data)).get_num_pages()
    except Exception:
        return None


def _claim(session: Session, limits: LimitsConfig, ip_hash: str | None) -> None:
    """Count one check against the caps, or raise 429. Holds today's row until commit, so
    concurrent uploads are counted one after the other."""
    today = utcnow().date()
    dialect = session.get_bind().dialect.name
    insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
    session.execute(insert(DailyUsage).values(day=today, checks=0).on_conflict_do_nothing())
    usage = session.get_one(DailyUsage, today, with_for_update=True)

    month = session.scalar(
        select(func.coalesce(func.sum(DailyUsage.checks), 0)).where(
            DailyUsage.day >= today.replace(day=1)
        )
    )
    reason = None
    if usage.checks >= limits.checks_per_day:
        reason = "The daily limit of checks is reached. Try again tomorrow."
    elif (month or 0) >= limits.checks_per_month:
        reason = "The monthly limit of checks is reached. Try again next month."
    elif ip_hash is not None:
        recent = session.scalar(
            select(func.count())
            .select_from(Check)
            .where(Check.ip_hash == ip_hash, Check.created_at > utcnow() - timedelta(days=1))
        )
        if (recent or 0) >= limits.demo_per_ip_per_day:
            reason = (
                f"The demo allows {limits.demo_per_ip_per_day} papers a day per visitor. "
                "Try again tomorrow."
            )
    if reason:
        session.rollback()
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, reason)
    usage.checks += 1


def accept(
    session: Session,
    settings: Settings,
    background: BackgroundTasks,
    data: bytes,
    source: CheckSource,
    client_id: str | None = None,
    external_id: str | None = None,
    idempotency_key: str | None = None,
    callback_url: str | None = None,
    ip_hash: str | None = None,
) -> Check:
    config = load_service_config(settings.config_dir)
    _claim(session, config.limits, ip_hash)
    check = Check(
        source=source,
        client_id=client_id,
        external_id=external_id,
        idempotency_key=idempotency_key,
        callback_url=callback_url,
        webhook_status="pending" if callback_url else None,
        ip_hash=ip_hash,
    )
    session.add(check)
    session.flush()
    session.add(
        Manuscript(
            check_id=check.id,
            storage_uri=make_storage(settings).save(f"{check.id}.pdf", data),
            sha256=hashlib.sha256(data).hexdigest(),
            expires_at=utcnow() + timedelta(days=config.retention.days),
        )
    )
    session.commit()

    try:
        dispatch_check(settings, check.id, background)
    except Exception as exc:
        log.error("enqueue failed", extra={"check_id": check.id, "error": type(exc).__name__})
        check.status, check.completed_at = CheckStatus.FAILED, utcnow()
        session.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Could not queue the check. Try again later."
        ) from exc
    return check
