"""Database tables (SPEC section 9)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class CheckStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Check(Base):
    __tablename__ = "checks"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_checks_idempotency_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    external_id: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=CheckStatus.QUEUED)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_version: Mapped[str] = mapped_column(String(50), default="m0")


class Manuscript(Base):
    __tablename__ = "manuscripts"

    check_id: Mapped[str] = mapped_column(ForeignKey("checks.id"), primary_key=True)
    storage_uri: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: utcnow() + timedelta(days=7)
    )


class StageResult(Base):
    __tablename__ = "stage_results"

    check_id: Mapped[str] = mapped_column(ForeignKey("checks.id"), primary_key=True)
    stage: Mapped[str] = mapped_column(String(50), primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    output: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


class GrobidCache(Base):
    """GROBID output keyed by PDF hash, so each PDF is parsed once."""

    __tablename__ = "grobid_cache"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    tei_xml: Mapped[bytes] = mapped_column(LargeBinary)
    grobid_version: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Reference(Base):
    """One resolved reference per row (SPEC section 9). Full stage output is in stage_results."""

    __tablename__ = "references"

    check_id: Mapped[str] = mapped_column(ForeignKey("checks.id"), primary_key=True)
    idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    raw_text: Mapped[str | None] = mapped_column(Text)
    parsed: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))
    doi: Mapped[str | None] = mapped_column(String(255), index=True)
    openalex_id: Mapped[str | None] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(20))
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    decision_path: Mapped[list[str]] = mapped_column(JSON)


class Flag(Base):
    """One integrity flag raised by a check (SPEC section 5)."""

    __tablename__ = "flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    check_id: Mapped[str] = mapped_column(ForeignKey("checks.id"), index=True)
    check_code: Mapped[str] = mapped_column(String(8))
    code: Mapped[str] = mapped_column(String(50))
    severity: Mapped[str] = mapped_column(String(10))
    confidence: Mapped[float] = mapped_column(Float)
    summary: Mapped[str] = mapped_column(Text)
    reference_idx: Mapped[int | None] = mapped_column(Integer)
    author_idx: Mapped[int | None] = mapped_column(Integer)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON)


class LLMCallRecord(Base):
    """One LLM request: tokens, cost at the paid price and latency. No prompt or output text."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    check_id: Mapped[str] = mapped_column(ForeignKey("checks.id"), index=True)
    module: Mapped[str] = mapped_column(String(50))
    module_version: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float] = mapped_column(Float)
    latency_ms: Mapped[int] = mapped_column(Integer)
    cache_hit: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(String(100))


class RetractionWatchRecord(Base):
    """One row of the Retraction Watch dataset (retractions, concerns and corrections)."""

    __tablename__ = "retraction_watch"

    record_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    original_doi: Mapped[str | None] = mapped_column(String(255), index=True)
    title: Mapped[str | None] = mapped_column(Text)
    journal: Mapped[str | None] = mapped_column(Text)
    authors: Mapped[list[str]] = mapped_column(JSON)
    nature: Mapped[str] = mapped_column(String(40))
    retraction_date: Mapped[date | None] = mapped_column(Date)
    retraction_doi: Mapped[str | None] = mapped_column(String(255))
    original_date: Mapped[date | None] = mapped_column(Date)
    reasons: Mapped[list[str]] = mapped_column(JSON)


class RetractionWatchAuthor(Base):
    """Folded `forename surname` keys of Retraction Watch author names, for name lookups."""

    __tablename__ = "retraction_watch_authors"

    record_id: Mapped[str] = mapped_column(
        ForeignKey("retraction_watch.record_id", ondelete="CASCADE"), primary_key=True
    )
    name_key: Mapped[str] = mapped_column(String(200), primary_key=True, index=True)
