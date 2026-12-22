import hashlib
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import HTMLResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from refcheck.api.schemas import CheckOut, StageOut
from refcheck.cache import make_cache
from refcheck.config import Settings, get_settings
from refcheck.db.models import Check, CheckStatus, Manuscript, Reference, StageResult
from refcheck.db.session import get_session
from refcheck.parsing.grobid import GrobidClient
from refcheck.report.build import Report
from refcheck.report.html import render_html
from refcheck.storage import LocalStorage
from refcheck.worker.inline import run_inline

router = APIRouter()
SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

PDF_MAGIC = b"%PDF-"


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(session: SessionDep, settings: SettingsDep, response: Response) -> dict[str, str]:
    """Readiness: the database, and Redis and GROBID if configured, answer."""
    result = {"database": "ok", "cache": "memory"}
    try:
        session.execute(text("SELECT 1"))
    except Exception:
        result["database"] = "error"
    if settings.redis_url is not None:
        try:
            make_cache(settings.redis_url.get_secret_value()).ping()
            result["cache"] = "ok"
        except Exception:
            result["cache"] = "error"
    if settings.grobid_url is not None:
        alive = GrobidClient(settings.grobid_url).is_alive()
        result["grobid"] = "ok" if alive else "error"
    if "error" in result.values():
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


def _to_out(session: Session, check: Check) -> CheckOut:
    stages = session.scalars(
        select(StageResult).where(StageResult.check_id == check.id).order_by(StageResult.started_at)
    ).all()
    return CheckOut(
        id=check.id,
        status=check.status,
        external_id=check.external_id,
        created_at=check.created_at,
        completed_at=check.completed_at,
        stages=[
            StageOut(
                stage=s.stage,
                status=s.status,
                started_at=s.started_at,
                finished_at=s.finished_at,
                error=s.error,
            )
            for s in stages
        ],
    )


@router.post("/v1/checks", status_code=status.HTTP_202_ACCEPTED, response_model=CheckOut)
async def create_check(
    file: UploadFile,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
    external_id: Annotated[str | None, Form(max_length=200)] = None,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> CheckOut:
    if idempotency_key:
        existing = session.scalar(select(Check).where(Check.idempotency_key == idempotency_key))
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return _to_out(session, existing)

    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File too large")
    if not data.startswith(PDF_MAGIC):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File is not a PDF")

    check = Check(external_id=external_id, idempotency_key=idempotency_key)
    session.add(check)
    session.flush()
    digest = hashlib.sha256(data).hexdigest()
    uri = LocalStorage(settings.storage_dir).save(f"{check.id}.pdf", data)
    session.add(Manuscript(check_id=check.id, storage_uri=uri, sha256=digest))
    session.commit()

    if settings.dev_inline:
        background.add_task(run_inline, check.id)
    return _to_out(session, check)


@router.get("/v1/checks/{check_id}", response_model=CheckOut)
def get_check(check_id: str, session: SessionDep) -> CheckOut:
    check = session.get(Check, check_id)
    if check is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Check not found")
    return _to_out(session, check)


def _completed(session: Session, check_id: str) -> Check:
    check = session.get(Check, check_id)
    if check is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Check not found")
    if check.status != CheckStatus.COMPLETED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Check is {check.status}")
    return check


@router.get("/v1/checks/{check_id}/report", response_model=None)
def get_report(
    check_id: str,
    session: SessionDep,
    format: Annotated[Literal["json", "html"], Query()] = "json",
) -> Report | HTMLResponse:
    _completed(session, check_id)
    stage = session.get(StageResult, (check_id, "report"))
    if stage is None or stage.output is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    report = Report.model_validate(stage.output)
    if format == "html":
        return HTMLResponse(render_html(report))
    return report


@router.get("/v1/checks/{check_id}/references")
def get_references(check_id: str, session: SessionDep) -> list[dict[str, Any]]:
    """Resolved references with candidates and decision paths, for debugging and the UI."""
    _completed(session, check_id)
    rows = session.scalars(
        select(Reference).where(Reference.check_id == check_id).order_by(Reference.idx)
    ).all()
    return [
        {
            "idx": r.idx,
            "raw_text": r.raw_text,
            "status": r.status,
            "method": r.method,
            "doi": r.doi,
            "openalex_id": r.openalex_id,
            "confidence": r.confidence,
            "candidates": r.candidates,
            "decision_path": r.decision_path,
        }
        for r in rows
    ]
