"""Database engine and sessions."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from refcheck.config import get_settings


def make_engine(url: str) -> Engine:
    # Neon and most hosts hand out postgresql:// URLs; SQLAlchemy needs the driver named.
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            url = "postgresql+psycopg://" + url.removeprefix(scheme)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    # hide_parameters: errors must not carry manuscript text into logs.
    return create_engine(url, pool_pre_ping=True, hide_parameters=True, connect_args=connect_args)


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings().database_url.get_secret_value())


def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session
