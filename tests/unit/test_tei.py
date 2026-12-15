from pathlib import Path

import pytest

from refcheck.parsing.tei import normalize_doi, parse_tei

FIXTURES = Path(__file__).parents[1] / "fixtures" / "tei"


@pytest.fixture(scope="module")
def minimal():
    return parse_tei((FIXTURES / "minimal.tei.xml").read_bytes())


def test_header(minimal) -> None:
    assert minimal.title == "Citing retracted work in biomedicine"
    assert minimal.doi == "10.1234/example.5678"
    assert minimal.abstract == "We study citations."
    assert minimal.grobid_version == "0.9.1"


def test_authors(minimal) -> None:
    ada, alan = minimal.authors
    assert ada.name.forenames == ["Ada", "M"]
    assert ada.name.surname == "Lovelace"
    assert ada.orcid == "0000-0002-1825-0097"
    assert ada.email_present
    assert ada.affiliations[0].institution == "University of Example"
    assert ada.affiliations[0].country == "UK"
    assert alan.name.display == "Alan Turing"
    assert alan.affiliations == []


def test_journal_reference(minimal) -> None:
    ref = minimal.references[0]
    assert ref.idx == 0
    assert ref.xml_id == "b0"
    assert ref.title == "Ileal-lymphoid-nodular hyperplasia"
    assert ref.venue == "The Lancet"
    assert [a.surname for a in ref.authors] == ["Wakefield", "Murch"]
    assert (ref.year, ref.volume, ref.issue) == (1998, "351", "9103")
    assert (ref.first_page, ref.last_page) == ("637", "641")
    assert ref.doi == "10.1016/s0140-6736(97)11096-0"
    assert ref.raw_text is not None
    assert ref.raw_text.startswith("Wakefield AJ")


def test_monograph_reference(minimal) -> None:
    ref = minimal.references[1]
    assert ref.title == "Retraction Watch Database"
    assert ref.venue is None
    assert ref.year == 2023
    assert ref.pmid == "12345678"
    assert ref.doi is None


def test_citation_contexts(minimal) -> None:
    contexts = minimal.citation_contexts
    assert len(contexts) == 2
    assert contexts[0].reference_ids == ["b0"]
    assert contexts[0].section == "Introduction"
    assert contexts[0].sentence == "Retracted papers keep being cited [1]."
    assert contexts[1].reference_ids == ["b0", "b1"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("10.1000/ABC", "10.1000/abc"),
        ("https://doi.org/10.1000/xyz.", "10.1000/xyz"),
        ("doi:10.1000/x)", "10.1000/x"),
        ("not a doi", None),
        (None, None),
    ],
)
def test_normalize_doi(raw: str | None, expected: str | None) -> None:
    assert normalize_doi(raw) == expected
