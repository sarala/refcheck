"""Public demo: upload an open access PDF, watch its progress, read the report.

Plain HTML without scripts. A check is reachable by its random id only, and is deleted
after the retention period.
"""

import hashlib
import hmac
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from refcheck.api.intake import accept, read_pdf
from refcheck.api.routes import SessionDep, SettingsDep, load_report
from refcheck.config import Settings
from refcheck.db.models import Check, CheckSource, CheckStatus, StageResult
from refcheck.report.html import render_html
from refcheck.service_config import load_service_config

router = APIRouter(include_in_schema=False)

STAGES = [
    ("parse", "Read the PDF"),
    ("resolve_references", "Look up each reference in Crossref and OpenAlex"),
    ("enrich", "Look up retractions, authors and journals"),
    ("checks", "Run the integrity checks"),
    ("llm_review", "Review flagged citations with a language model"),
    ("report", "Write the report"),
]
# Used to hash addresses when no signing secret is set (development).
_FALLBACK_SECRET = secrets.token_hex()


@lru_cache
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(default=True, default_for_string=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _page(template: str, code: int = 200, **values: Any) -> HTMLResponse:
    html = _env().get_template(template).render(**values)
    return HTMLResponse(html, code, headers={"X-Robots-Tag": "noindex"} if code != 200 else None)


def _form(settings: Settings, code: int = 200, error: str | None = None) -> HTMLResponse:
    config = load_service_config(settings.config_dir)
    return _page(
        "demo.html.j2",
        code,
        error=error,
        limits=config.limits,
        max_mb=settings.max_upload_bytes // (1024 * 1024),
        retention_days=config.retention.days,
    )


def client_ip(request: Request) -> str:
    """The address Cloud Run saw: it appends it to X-Forwarded-For, after anything the
    caller put there."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def _ip_hash(request: Request, settings: Settings) -> str:
    secret = settings.signing_secret
    key = secret.get_secret_value() if secret else _FALLBACK_SECRET
    return hmac.new(key.encode(), f"ip:{client_ip(request)}".encode(), hashlib.sha256).hexdigest()


@router.get("/")
def home(settings: SettingsDep) -> HTMLResponse:
    return _form(settings)


@router.post("/demo/checks")
def upload(
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
    file: UploadFile | None = None,
    open_access: Annotated[bool, Form()] = False,
) -> Response:
    if file is None or not file.filename:
        return _form(settings, status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a PDF first.")
    if not open_access:
        error = "Please confirm that the paper is published open access."
        return _form(settings, status.HTTP_422_UNPROCESSABLE_CONTENT, error)
    try:
        data = read_pdf(file, settings)
        check = accept(
            session,
            settings,
            background,
            data,
            CheckSource.DEMO,
            ip_hash=_ip_hash(request, settings),
        )
    except HTTPException as exc:
        return _form(settings, exc.status_code, str(exc.detail))
    return RedirectResponse(f"/demo/checks/{check.id}", status.HTTP_303_SEE_OTHER)


def _demo_check(session: Session, check_id: str) -> Check | None:
    check = session.get(Check, check_id)
    return check if check is not None and check.source == CheckSource.DEMO else None


def _missing() -> HTMLResponse:
    return _page("missing.html.j2", status.HTTP_404_NOT_FOUND)


@router.get("/demo/checks/{check_id}")
def progress(check_id: str, session: SessionDep) -> Response:
    check = _demo_check(session, check_id)
    if check is None:
        return _missing()
    if check.status == CheckStatus.COMPLETED:
        return RedirectResponse(f"/demo/checks/{check_id}/report", status.HTTP_303_SEE_OTHER)
    # Columns only: stage outputs are large and this page reloads every few seconds.
    rows = session.execute(
        select(StageResult.stage, StageResult.status, StageResult.error).where(
            StageResult.check_id == check_id
        )
    ).all()
    done = {row.stage: row.status for row in rows}
    ahead = 0
    if check.status == CheckStatus.QUEUED:
        ahead = (
            session.scalar(
                select(func.count())
                .select_from(Check)
                .where(
                    Check.status.in_([CheckStatus.QUEUED, CheckStatus.RUNNING]),
                    Check.created_at < check.created_at,
                )
            )
            or 0
        )
    response = _page(
        "progress.html.j2",
        failed=check.status == CheckStatus.FAILED,
        error=next((row.error for row in rows if row.status == "failed"), None),
        ahead=ahead,
        stages=[(label, done.get(name, "waiting")) for name, label in STAGES],
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex"
    return response


@router.get("/demo/checks/{check_id}/report")
def report(check_id: str, session: SessionDep) -> Response:
    check = _demo_check(session, check_id)
    if check is None:
        return _missing()
    if check.status != CheckStatus.COMPLETED:
        return RedirectResponse(f"/demo/checks/{check_id}", status.HTTP_303_SEE_OTHER)
    html = render_html(load_report(session, check_id))
    return HTMLResponse(html, headers={"X-Robots-Tag": "noindex"})
