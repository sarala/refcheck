"""Alembic environment. The database URL comes from settings, never from alembic.ini."""

from alembic import context

from refcheck.config import get_settings
from refcheck.db.models import Base
from refcheck.db.session import make_engine

target_metadata = Base.metadata


def run_migrations() -> None:
    url = get_settings().database_url.get_secret_value()
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = make_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
