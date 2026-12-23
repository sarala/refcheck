"""API keys: `Authorization: Bearer <key>`, looked up by SHA-256.

Keys are random 256-bit values, so a plain hash is enough. Add one with
`python -m refcheck.jobs add-client`.
"""

import hashlib
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from refcheck.db.models import ApiClient
from refcheck.db.session import get_session

_bearer = HTTPBearer(auto_error=False, description="API key")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def require_client(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_session)],
) -> ApiClient:
    client = None
    if credentials is not None:
        client = session.scalar(
            select(ApiClient).where(
                ApiClient.key_hash == hash_key(credentials.credentials),
                ApiClient.revoked_at.is_(None),
            )
        )
    if client is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Missing or unknown API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return client
