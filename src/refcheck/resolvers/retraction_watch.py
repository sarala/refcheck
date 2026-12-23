"""Retraction Watch dataset: CSV parsing, a lookup index and the database loader.

The CSV is published by Crossref at gitlab.com/crossref/retraction-watch-data and
updated each working day. Load it with:

    uv run python -m refcheck.resolvers.retraction_watch [--csv PATH | --url URL]
"""

import argparse
import csv
import io
import logging
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from refcheck.db.models import RetractionWatchAuthor, RetractionWatchRecord
from refcheck.enrichment.names import full_name_key, split_display_name
from refcheck.resolvers.normalize import clean_doi

log = logging.getLogger(__name__)

CSV_URL = "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv"
_MISSING = {"", "unavailable", "0"}


class RetractionRecord(BaseModel):
    record_id: str
    original_doi: str | None = None
    title: str | None = None
    journal: str | None = None
    authors: list[str] = Field(default_factory=list)
    nature: str
    retraction_date: date | None = None
    retraction_doi: str | None = None
    original_date: date | None = None
    reasons: list[str] = Field(default_factory=list)


def _date(value: str) -> date | None:
    try:
        return datetime.strptime(value.split(" ")[0], "%m/%d/%Y").date()
    except ValueError:
        return None


def _doi(value: str) -> str | None:
    return None if value.strip().lower() in _MISSING else clean_doi(value)


def _split(value: str) -> list[str]:
    return [v.strip() for v in value.split(";") if v.strip()]


def parse_csv(lines: Iterable[str]) -> Iterator[RetractionRecord]:
    for row in csv.DictReader(lines):
        yield RetractionRecord(
            record_id=row["Record ID"],
            original_doi=_doi(row["OriginalPaperDOI"]),
            title=row["Title"].strip() or None,
            journal=row["Journal"].strip() or None,
            authors=_split(row["Author"]),
            nature=row["RetractionNature"].strip(),
            retraction_date=_date(row["RetractionDate"]),
            retraction_doi=_doi(row["RetractionDOI"]),
            original_date=_date(row["OriginalPaperDate"]),
            reasons=[r.lstrip("+") for r in _split(row["Reason"])],
        )


def author_keys(record: RetractionRecord) -> set[str]:
    keys = set()
    for name in record.authors:
        forename, surname = split_display_name(name)
        key = full_name_key(forename, surname)
        if key:
            keys.add(key)
    return keys


class RetractionIndex(Protocol):
    def by_dois(self, dois: Iterable[str]) -> dict[str, list[RetractionRecord]]: ...
    def by_author_keys(self, keys: Iterable[str]) -> dict[str, list[RetractionRecord]]: ...


class MemoryRetractionIndex:
    """In-memory index, for tests and eval runs (load the CSV once per run)."""

    def __init__(self, records: Iterable[RetractionRecord]) -> None:
        self._by_doi: dict[str, list[RetractionRecord]] = defaultdict(list)
        self._by_author: dict[str, list[RetractionRecord]] = defaultdict(list)
        for record in records:
            if record.original_doi:
                self._by_doi[record.original_doi].append(record)
            for key in author_keys(record):
                self._by_author[key].append(record)

    @classmethod
    def from_csv(cls, path: Path) -> "MemoryRetractionIndex":
        with path.open(encoding="utf-8", errors="replace", newline="") as f:
            return cls(parse_csv(f))

    def by_dois(self, dois: Iterable[str]) -> dict[str, list[RetractionRecord]]:
        return {d: self._by_doi[d] for d in dois if d in self._by_doi}

    def by_author_keys(self, keys: Iterable[str]) -> dict[str, list[RetractionRecord]]:
        return {k: self._by_author[k] for k in keys if k in self._by_author}


class EmptyRetractionIndex:
    def by_dois(self, dois: Iterable[str]) -> dict[str, list[RetractionRecord]]:
        return {}

    def by_author_keys(self, keys: Iterable[str]) -> dict[str, list[RetractionRecord]]:
        return {}


def _from_row(row: RetractionWatchRecord) -> RetractionRecord:
    return RetractionRecord(
        record_id=row.record_id,
        original_doi=row.original_doi,
        title=row.title,
        journal=row.journal,
        authors=row.authors,
        nature=row.nature,
        retraction_date=row.retraction_date,
        retraction_doi=row.retraction_doi,
        original_date=row.original_date,
        reasons=row.reasons,
    )


class SqlRetractionIndex:
    """Index over the `retraction_watch` tables (Postgres in production)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def by_dois(self, dois: Iterable[str]) -> dict[str, list[RetractionRecord]]:
        wanted = sorted(set(dois))
        out: dict[str, list[RetractionRecord]] = defaultdict(list)
        for i in range(0, len(wanted), 500):
            rows = self._session.scalars(
                select(RetractionWatchRecord).where(
                    RetractionWatchRecord.original_doi.in_(wanted[i : i + 500])
                )
            )
            for row in rows:
                out[row.original_doi or ""].append(_from_row(row))
        return dict(out)

    def by_author_keys(self, keys: Iterable[str]) -> dict[str, list[RetractionRecord]]:
        wanted = sorted(set(keys))
        if not wanted:
            return {}
        rows = self._session.execute(
            select(RetractionWatchAuthor.name_key, RetractionWatchRecord)
            .join(
                RetractionWatchRecord,
                RetractionWatchRecord.record_id == RetractionWatchAuthor.record_id,
            )
            .where(RetractionWatchAuthor.name_key.in_(wanted))
        )
        out: dict[str, list[RetractionRecord]] = defaultdict(list)
        for key, row in rows:
            out[key].append(_from_row(row))
        return dict(out)


def load_into_db(session: Session, records: Iterable[RetractionRecord], batch: int = 2000) -> int:
    """Replace the Retraction Watch tables with `records` in one transaction."""
    session.execute(delete(RetractionWatchAuthor))
    session.execute(delete(RetractionWatchRecord))
    seen: set[str] = set()
    rows: list[dict[str, object]] = []
    author_rows: list[dict[str, str]] = []
    count = 0

    def flush() -> None:
        if rows:
            session.execute(insert(RetractionWatchRecord), rows)
        if author_rows:
            session.execute(insert(RetractionWatchAuthor), author_rows)
        rows.clear()
        author_rows.clear()

    for record in records:
        if record.record_id in seen:
            continue
        seen.add(record.record_id)
        rows.append(record.model_dump())
        author_rows += [{"record_id": record.record_id, "name_key": k} for k in author_keys(record)]
        count += 1
        if len(rows) >= batch:
            flush()
    flush()
    session.commit()
    return count


def _download(url: str) -> str:
    with httpx.stream("GET", url, follow_redirects=True, timeout=300) as response:
        response.raise_for_status()
        return "".join(response.iter_text())


def refresh(csv_path: Path | None = None, url: str = CSV_URL) -> int:
    """Download the current dataset (or read `csv_path`) and replace the tables."""
    from refcheck.db.session import get_sessionmaker

    if csv_path:
        with csv_path.open(encoding="utf-8", errors="replace", newline="") as f:
            records = list(parse_csv(f))
    else:
        records = list(parse_csv(io.StringIO(_download(url))))
    if not records:
        raise ValueError("the Retraction Watch CSV has no records")
    with get_sessionmaker()() as session:
        count = load_into_db(session, records)
    log.info("loaded %s Retraction Watch records", count)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="local CSV instead of downloading")
    parser.add_argument("--url", default=CSV_URL)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    refresh(args.csv, args.url)


if __name__ == "__main__":
    main()
