from datetime import date
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from refcheck.db.models import Base
from refcheck.resolvers.retraction_watch import (
    MemoryRetractionIndex,
    SqlRetractionIndex,
    load_into_db,
    parse_csv,
)

SAMPLE = Path(__file__).parents[2] / "fixtures" / "retraction_watch_sample.csv"
WAKEFIELD = "10.1016/s0140-6736(97)11096-0"


def _records() -> list:
    with SAMPLE.open(encoding="utf-8", newline="") as f:
        return list(parse_csv(f))


def test_parse_csv_normalizes_fields() -> None:
    records = {r.record_id: r for r in _records()}
    wakefield = records["4036"]
    assert wakefield.original_doi == WAKEFIELD
    assert wakefield.retraction_doi == "10.1016/s0140-6736(10)60175-4"
    assert wakefield.retraction_date == date(2010, 2, 6)
    assert wakefield.nature == "Retraction"
    assert "Falsification/Fabrication of Data" in wakefield.reasons
    assert wakefield.authors[0] == "Andrew J Wakefield"
    # "0" means no PubMed id; DOIs are lowercased.
    assert records["76052"].original_doi == "10.3389/fenvs.2022.933162"


def test_memory_index_by_doi_and_author() -> None:
    index = MemoryRetractionIndex(_records())
    found = index.by_dois([WAKEFIELD, "10.1000/none"])
    assert sorted(r.record_id for r in found[WAKEFIELD]) == ["17269", "4036"]
    assert "10.1000/none" not in found
    by_name = index.by_author_keys(["andrew wakefield", "simon murch", "a anthony"])
    assert len(by_name["andrew wakefield"]) == 2
    assert "simon murch" in by_name
    # Initials-only names are not indexed: too ambiguous.
    assert "a anthony" not in by_name


def test_sql_index_matches_memory_index() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        assert load_into_db(session, _records() + _records()) == 4  # duplicates skipped
        index = SqlRetractionIndex(session)
        found = index.by_dois([WAKEFIELD])
        assert sorted(r.record_id for r in found[WAKEFIELD]) == ["17269", "4036"]
        assert found[WAKEFIELD][0].retraction_date is not None
        assert len(index.by_author_keys(["andrew wakefield"])["andrew wakefield"]) == 2
        # Reloading replaces the table.
        assert load_into_db(session, _records()[:1]) == 1
        assert index.by_dois([WAKEFIELD]) == {}
