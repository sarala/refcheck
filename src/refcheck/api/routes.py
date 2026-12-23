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

from refcheck.api.auth import require_client
from refcheck.api.intake import accept, read_pdf
from refcheck.api.schemas import CheckOut, StageOut
from refcheck.cache import make_cache
from refcheck.config import Settings, get_settings
from refcheck.db.models import (
    ApiClient,
    Check,
    CheckSource,
    CheckStatus,
    Reference,
    StageResult,
)
from refcheck.db.session import get_session
from refcheck.parsing.grobid import GrobidClient
from refcheck.report.build import Report
from refcheck.report.html import render_html
from refcheck.retention import delete_check
from refcheck.storage import make_storage
from refcheck.webhooks import validate_callback_url, webhook_secret

router = APIRouter()
SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ClientDep = Annotated[ApiClient, Depends(require_client)]


# Cloud Run's front end keeps some paths ending in "z" for itself, hence the second names.
@router.get("/health")
@router.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    """Liveness: the process is up."""
    return {"status": "ok"}


@router.get("/ready")
@router.get("/readyz", include_in_schema=False)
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
        webhook_status=check.webhook_status,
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
def create_check(
    file: UploadFile,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
    response: Response,
    external_id: Annotated[str | None, Form(max_length=200)] = None,
    callback_url: Annotated[str | None, Form(max_length=2000)] = None,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> CheckOut:
    if idempotency_key:
        existing = session.scalar(
            select(Check).where(
                Check.client_id == client.id, Check.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return _to_out(session, existing)
    if callback_url is not None:
        if settings.signing_secret is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Webhooks are not configured"
            )
        try:
            validate_callback_url(callback_url)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    check = accept(
        session,
        settings,
        background,
        read_pdf(file, settings),
        CheckSource.API,
        client_id=client.id,
        external_id=external_id,
        idempotency_key=idempotency_key,
        callback_url=callback_url,
    )
    return _to_out(session, check)


@router.get("/v1/webhook-secret")
def get_webhook_secret(settings: SettingsDep, client: ClientDep) -> dict[str, str]:
    """The secret that signs this client's webhooks (HMAC-SHA256 of `<t>.<body>`)."""
    if settings.signing_secret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Webhooks are not configured")
    return {"secret": webhook_secret(settings.signing_secret.get_secret_value(), client.id)}


def _owned(session: Session, check_id: str, client: ApiClient) -> Check:
    check = session.get(Check, check_id)
    if check is None or check.client_id != client.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Check not found")
    return check


@router.get("/v1/checks/{check_id}", response_model=CheckOut)
def get_check(check_id: str, session: SessionDep, client: ClientDep) -> CheckOut:
    return _to_out(session, _owned(session, check_id, client))


@router.delete("/v1/checks/{check_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_check(
    check_id: str, session: SessionDep, settings: SettingsDep, client: ClientDep
) -> None:
    """Delete the manuscript and all derived data."""
    check = _owned(session, check_id, client)
    if check.status == CheckStatus.RUNNING:
        raise HTTPException(status.HTTP_409_CONFLICT, "Check is running")
    delete_check(session, make_storage(settings), check_id)


def _completed(session: Session, check_id: str, client: ApiClient) -> Check:
    check = _owned(session, check_id, client)
    if check.status != CheckStatus.COMPLETED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Check is {check.status}")
    return check


def load_report(session: Session, check_id: str) -> Report:
    stage = session.get(StageResult, (check_id, "report"))
    if stage is None or stage.output is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return Report.model_validate(stage.output)


@router.get("/v1/checks/{check_id}/report", response_model=None)
def get_report(
    check_id: str,
    session: SessionDep,
    client: ClientDep,
    format: Annotated[Literal["json", "html"], Query()] = "json",
) -> Report | HTMLResponse:
    _completed(session, check_id, client)
    report = load_report(session, check_id)
    if format == "html":
        return HTMLResponse(render_html(report))
    return report


@router.get("/v1/checks/{check_id}/references")
def get_references(check_id: str, session: SessionDep, client: ClientDep) -> list[dict[str, Any]]:
    """Resolved references with candidates and decision paths, for debugging and the UI."""
    _completed(session, check_id, client)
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
