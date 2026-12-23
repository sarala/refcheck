"""Maintenance commands, run as Cloud Run jobs.

    python -m refcheck.jobs purge
    python -m refcheck.jobs load-retractions
    python -m refcheck.jobs add-client --name NAME --key-sha256 HASH [--no-llm]
    python -m refcheck.jobs revoke-client --name NAME

`add-client` takes the hash, so the key itself never reaches job logs.
"""

import argparse
import logging
import re

from sqlalchemy import select

from refcheck.config import get_settings
from refcheck.db.models import ApiClient, utcnow
from refcheck.db.session import get_sessionmaker
from refcheck.observability import setup_logging
from refcheck.retention import purge
from refcheck.service_config import load_service_config
from refcheck.storage import make_storage

log = logging.getLogger(__name__)


def _add_client(name: str, key_sha256: str, llm_allowed: bool) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", key_sha256):
        raise SystemExit("--key-sha256 must be a lowercase SHA-256 hex digest")
    with get_sessionmaker()() as session:
        session.add(ApiClient(name=name, key_hash=key_sha256, llm_allowed=llm_allowed))
        session.commit()
    log.info("client added")


def _revoke_client(name: str) -> None:
    with get_sessionmaker()() as session:
        client = session.scalar(select(ApiClient).where(ApiClient.name == name))
        if client is None:
            raise SystemExit("no such client")
        client.revoked_at = utcnow()
        session.commit()
    log.info("client revoked")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="refcheck.jobs")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("purge")
    commands.add_parser("load-retractions")
    add = commands.add_parser("add-client")
    add.add_argument("--name", required=True)
    add.add_argument("--key-sha256", required=True)
    add.add_argument("--no-llm", action="store_true")
    revoke = commands.add_parser("revoke-client")
    revoke.add_argument("--name", required=True)
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    setup_logging(settings)
    if args.command == "purge":
        with get_sessionmaker()() as session:
            purge(
                session,
                make_storage(settings),
                load_service_config(settings.config_dir).retention,
            )
    elif args.command == "load-retractions":
        from refcheck.resolvers.retraction_watch import refresh

        refresh()
    elif args.command == "add-client":
        _add_client(args.name, args.key_sha256, not args.no_llm)
    else:
        _revoke_client(args.name)


if __name__ == "__main__":
    main()
