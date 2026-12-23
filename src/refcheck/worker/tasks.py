"""The two jobs of the worker: run a check, deliver a webhook."""

import logging

from refcheck.config import Settings, get_settings
from refcheck.db.models import ApiClient, Check, CheckStatus
from refcheck.db.session import get_sessionmaker
from refcheck.observability import check_scope, span
from refcheck.pipeline.context import build_context
from refcheck.pipeline.runner import run_check
from refcheck.service_config import load_service_config
from refcheck.webhooks import WebhookError, deliver
from refcheck.worker.dispatch import dispatch_webhook

log = logging.getLogger(__name__)


def process_check(check_id: str, final_attempt: bool = True) -> CheckStatus | None:
    """Run a check and, once it is finished, send or queue its webhook."""
    settings = get_settings()
    with check_scope(check_id), span("check"), get_sessionmaker()() as session:
        check = session.get(Check, check_id)
        if check is None:
            return None
        client = session.get(ApiClient, check.client_id) if check.client_id else None
        if client is not None and not client.llm_allowed:
            settings = settings.model_copy(update={"llm_enabled": False})
        status = run_check(session, check_id, build_context(settings), final_attempt)
        finished = status in (CheckStatus.COMPLETED, CheckStatus.FAILED)
        if finished and check.webhook_status == "pending":
            _hand_over_webhook(settings, check_id)
        return status


def _hand_over_webhook(settings: Settings, check_id: str) -> None:
    if settings.dev_inline:
        deliver_webhook(check_id)
    else:
        dispatch_webhook(settings, check_id)


def deliver_webhook(check_id: str, final_attempt: bool = True) -> bool:
    """Send the webhook once. False asks for another attempt."""
    settings = get_settings()
    config = load_service_config(settings.config_dir).webhook
    with check_scope(check_id), get_sessionmaker()() as session:
        check = session.get(Check, check_id)
        if check is None or check.webhook_status != "pending":
            return True
        try:
            with span("webhook"):
                deliver(session, check, settings, config.timeout_seconds)
        except WebhookError as exc:
            log.warning("webhook failed", extra={"reason": str(exc), "final": final_attempt})
            if final_attempt:
                check.webhook_status = "failed"
                session.commit()
            return final_attempt
        check.webhook_status = "delivered"
        session.commit()
        log.info("webhook delivered")
        return True


def run_inline(check_id: str) -> None:
    process_check(check_id)
