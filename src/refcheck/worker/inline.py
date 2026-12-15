"""Inline worker: runs a check in the API process (DEV_INLINE=1, tests).

In production the API enqueues a Cloud Tasks task instead, and the worker
service runs the same run_check function.
"""

from refcheck.config import get_settings
from refcheck.db.session import get_sessionmaker
from refcheck.pipeline.context import build_context
from refcheck.pipeline.runner import run_check


def run_inline(check_id: str) -> None:
    with get_sessionmaker()() as session:
        run_check(session, check_id, build_context(get_settings()))
