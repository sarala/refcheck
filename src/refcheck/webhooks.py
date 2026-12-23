"""Webhooks: a signed summary is sent to the client's callback URL when a check finishes.

Callback URLs come from clients, so requests only go to public addresses: the host is
resolved once, every address is checked, and the connection is made to the checked address
(no second DNS lookup, no redirects).
"""

import hashlib
import hmac
import ipaddress
import json
import socket
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from refcheck.config import Settings
from refcheck.db.models import Check, StageResult

SIGNATURE_HEADER = "RefCheck-Signature"
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class WebhookError(RuntimeError):
    """Delivery failed. The message never contains the URL or the payload."""


def validate_callback_url(url: str) -> tuple[str, str]:
    """Return host and request target, or raise ValueError. Does not resolve the host."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("callback_url must be an https URL")
    if parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("callback_url must not contain credentials or a port")
    target = parts.path or "/"
    return parts.hostname, f"{target}?{parts.query}" if parts.query else target


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64 or ip.sixtofour is not None or ip.teredo is not None:
            return False
    return ip.is_global and not ip.is_multicast


def resolve_public(host: str) -> str:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise WebhookError("host does not resolve") from exc
    addresses = [str(info[4][0]) for info in infos]
    if not addresses or not all(_is_public(a) for a in addresses):
        raise WebhookError("host is not a public address")
    return addresses[0]


def webhook_secret(signing_secret: str, client_id: str) -> str:
    """Per-client secret, derived so that nothing extra has to be stored."""
    return hmac.new(
        signing_secret.encode(), f"webhook:{client_id}".encode(), hashlib.sha256
    ).hexdigest()


def sign(secret: str, body: bytes, timestamp: int) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"t={timestamp},v1={digest.hexdigest()}"


def _payload(session: Session, check: Check, settings: Settings) -> dict[str, Any]:
    path = f"/v1/checks/{check.id}"
    base = settings.public_base_url or ""
    payload: dict[str, Any] = {
        "event": f"check.{check.status}",
        "id": check.id,
        "external_id": check.external_id,
        "status": check.status,
        "completed_at": check.completed_at.isoformat() if check.completed_at else None,
        "check_url": f"{base}{path}",
    }
    report = session.get(StageResult, (check.id, "report"))
    if report is not None and report.output is not None:
        payload["report_url"] = f"{base}{path}/report"
        payload["summary"] = report.output["summary"]
    return payload


def deliver(session: Session, check: Check, settings: Settings, timeout_seconds: float) -> None:
    if check.callback_url is None or check.client_id is None or settings.signing_secret is None:
        raise WebhookError("webhooks are not configured")
    host, target = validate_callback_url(check.callback_url)
    address = resolve_public(host)
    body = json.dumps(_payload(session, check, settings)).encode()
    session.commit()  # release the connection during the request
    secret = webhook_secret(settings.signing_secret.get_secret_value(), check.client_id)
    netloc = f"[{address}]" if ":" in address else address
    try:
        with (
            httpx.Client(timeout=timeout_seconds, follow_redirects=False, trust_env=False) as http,
            http.stream(
                "POST",
                f"https://{netloc}{target}",
                content=body,
                headers={
                    "Host": host,
                    "Content-Type": "application/json",
                    "User-Agent": "refcheck/0.1 (+https://github.com/sarala/refcheck)",
                    SIGNATURE_HEADER: sign(secret, body, int(time.time())),
                },
                extensions={"sni_hostname": host},
            ) as response,
        ):
            code = response.status_code
    except httpx.HTTPError as exc:
        raise WebhookError(type(exc).__name__) from exc
    if not 200 <= code < 300:
        raise WebhookError(f"HTTP {code}")
