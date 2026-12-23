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
        ("10.1016/S0140-6736%2897%2911096-0", "10.1016/s0140-6736(97)11096-0"),
        ("https://doi.org/10.1162/qss%5Fa%5F00021", "10.1162/qss_a_00021"),
        ("10.1234/abc%2812%29.", "10.1234/abc(12)"),
        ("10.1234/abc%20Available", "10.1234/abc"),
        (None, None),
    ],
)
def test_normalize_doi(raw: str | None, expected: str | None) -> None:
    assert normalize_doi(raw) == expected


# Real GROBID 0.9.1 output for the open access papers in tests/fixtures/papers.toml
# (author emails redacted). Floors guard against parser regressions.
REAL = {
    # slug: (doi, authors, min references, min with DOI, min citation contexts)
    "pone.0217918": ("10.1371/journal.pone.0217918", 4, 40, 35, 25),
    "pone.0285383": ("10.1371/journal.pone.0285383", 2, 25, 15, 25),
    "pone.0270872": ("10.1371/journal.pone.0270872", 2, 35, 25, 30),
    "pbio.3002999": ("10.1371/journal.pbio.3002999", 5, 25, 15, 20),
}


@pytest.mark.parametrize("slug", sorted(REAL))
def test_real_grobid_output(slug: str) -> None:
    doi, n_authors, min_refs, min_dois, min_contexts = REAL[slug]
    parsed = parse_tei((FIXTURES / f"{slug}.tei.xml").read_bytes())
    assert parsed.doi == doi
    assert parsed.grobid_version == "0.9.1"
    assert len(parsed.authors) == n_authors
    assert len(parsed.references) >= min_refs
    assert sum(1 for r in parsed.references if r.doi) >= min_dois
    assert len(parsed.citation_contexts) >= min_contexts
    assert all(r.raw_text for r in parsed.references)
    ref_ids = {r.xml_id for r in parsed.references}
    assert all(set(c.reference_ids) <= ref_ids for c in parsed.citation_contexts)


def test_percent_encoded_dois_in_real_grobid_output() -> None:
    parsed = parse_tei((FIXTURES / "pone.0270872.tei.xml").read_bytes())
    dois = {r.doi for r in parsed.references if r.doi}
    assert "10.1016/s0140-6736(97)11096-0" in dois
    assert not any("%" in d for d in dois)


def _numbered(citation: str, links: dict[int, int]) -> bytes:
    """Six references, citations [number] linked to b<index>, then `citation` without a link."""
    linked = "".join(
        f'<s>Text <ref type="bibr" target="#b{index}">[{number}]</ref>.</s>'
        for number, index in links.items()
    )
    refs = "".join(f'<biblStruct xml:id="b{i}"/>' for i in range(6))
    return (
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body><div>'
        f'<p>{linked}<s>Case by <ref type="bibr">{citation}</ref>.</s></p></div></body>'
        f"<back><listBibl>{refs}</listBibl></back></text></TEI>"
    ).encode()


@pytest.mark.parametrize(
    ("citation", "links", "expected"),
    [
        ("Smith et al., 1998 [2]", {1: 0, 3: 2}, ["b1"]),
        ("[2, 3]", {1: 0, 3: 2}, ["b1", "b2"]),
        ("[4]", {1: 0, 3: 3, 5: 5}, ["b4"]),  # GROBID split a reference before [3]
    ],
)
def test_unlinked_numbered_citation_is_linked(
    citation: str, links: dict[int, int], expected: list[str]
) -> None:
    last = parse_tei(_numbered(citation, links)).citation_contexts[-1]
    assert last.reference_ids == expected
    assert last.sentence == f"Case by {citation}."


@pytest.mark.parametrize(
    ("citation", "links"),
    [
        ("[2009,", {1: 0, 3: 2}),
        ("[1998]", {1: 0, 3: 2}),
        ("(2)", {1: 0, 3: 2}),
        ("Smith et al.", {1: 0, 3: 2}),
        ("[4]", {1: 0, 3: 2}),  # no linked number after it
        ("[2]", {1: 0, 3: 3}),  # a reference was split somewhere in between
    ],
)
def test_uncertain_unlinked_citation_is_ignored(citation: str, links: dict[int, int]) -> None:
    assert len(parse_tei(_numbered(citation, links)).citation_contexts) == len(links)


def test_unlinked_citation_in_real_grobid_output() -> None:
    """GROBID extracts "Wakefield et al., published in 1998 [14]" without a link."""
    parsed = parse_tei((FIXTURES / "pone.0270872.tei.xml").read_bytes())
    contexts = [c for c in parsed.citation_contexts if "b13" in c.reference_ids]
    assert len(contexts) == 1
    assert "Wakefield et al., published in 1998 [14]" in contexts[0].sentence
