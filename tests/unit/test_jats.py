from pathlib import Path

from refcheck.parsing.jats import parse_jats

FIXTURES = Path(__file__).parents[1] / "fixtures" / "jats"


def test_standard_jats_markup() -> None:
    parsed = parse_jats((FIXTURES / "element-citation.xml").read_bytes())
    assert parsed.title == "Citing retracted work"
    assert parsed.doi == "10.1234/example.1"
    assert parsed.abstract == "We study citations."
    assert [a.name.surname for a in parsed.authors] == ["Lovelace"]
    assert parsed.authors[0].orcid == "0000-0002-1825-0097"
    assert parsed.authors[0].affiliations[0].raw == "University of Example, UK"

    wakefield, cope, fang = parsed.references
    assert [r.idx for r in parsed.references] == [0, 1, 2]
    assert wakefield.title == "Ileal-lymphoid-nodular hyperplasia"
    assert (wakefield.venue, wakefield.year, wakefield.volume) == ("Lancet", 1998, "351")
    assert (wakefield.first_page, wakefield.last_page) == ("637", "641")
    assert (wakefield.doi, wakefield.pmid) == ("10.1016/s0140-6736(97)11096-0", "9500320")
    assert [a.surname for a in wakefield.authors] == ["Wakefield", "Murch"]
    assert wakefield.authors[0].forenames == ["AJ"]

    assert (cope.title, cope.venue, cope.year) == ("Retraction guidelines", None, 2019)
    assert cope.authors[0].surname == "COPE Council"
    assert cope.raw_text is not None and cope.raw_text.startswith("COPE Council")

    assert fang.authors[0].surname == "Fang"
    assert (fang.first_page, fang.doi) == ("17028", "10.1073/pnas.1212247109")
    # Printed text: name parts spaced, identifier links left out.
    assert fang.raw_text == (
        "Fang FC. Misconduct accounts for the majority of retracted scientific publications. "
        "PNAS. 2012;109:17028."
    )


def test_europe_pmc_rendition() -> None:
    """PLOS ONE 10.1371/journal.pone.0217918 (CC BY 4.0) as served by Europe PMC."""
    parsed = parse_jats((FIXTURES / "PMC6563977.xml").read_bytes())
    assert parsed.doi == "10.1371/journal.pone.0217918"
    assert len(parsed.authors) == 4
    assert len(parsed.references) == 43
    assert sum(1 for r in parsed.references if r.doi) == 41

    first = parsed.references[0]
    assert first.title is not None and first.title.startswith("Review and Analysis")
    assert (first.venue, first.year, first.volume, first.first_page) == (
        "PLoS One",
        2017,
        "12",
        "e0170056",
    )
    assert (first.doi, first.pmid, first.pmcid) == (
        "10.1371/journal.pone.0170056",
        "28107475",
        "PMC5249065",
    )
    assert first.authors[0].surname == "Ivanov"
    assert first.raw_text is not None and "PLoS One. 2017" in first.raw_text
