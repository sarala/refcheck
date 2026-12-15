import pytest

from refcheck.resolvers.normalize import (
    clean_doi,
    fold,
    normalize_page,
    surname_similarity,
    title_in_raw_text,
    title_similarity,
    venue_similarity,
)


def test_fold_strips_diacritics_markup_and_punctuation() -> None:
    assert fold("Gödel's <i>Theorem</i>: São Paulo & U.S.A.") == "godel s theorem sao paulo and usa"


def test_clean_doi() -> None:
    assert clean_doi("https://doi.org/10.1038/ABC") == "10.1038/abc"
    assert clean_doi("doi:10.1038/abc") == "10.1038/abc"
    assert clean_doi("") is None


@pytest.mark.parametrize(
    ("reference", "venues"),
    [
        ("J Med Ethics", ["Journal of Medical Ethics"]),
        ("Proc Natl Acad Sci U S A", ["Proceedings of the National Academy of Sciences"]),
        ("Lancet", ["The Lancet"]),
        ("PLoS One", ["PLOS ONE"]),
        ("AJR Am J Roentgenol", ["American Journal of Roentgenology", "AJR Am J Roentgenol"]),
    ],
)
def test_venue_abbreviations_match(reference: str, venues: list[str]) -> None:
    assert venue_similarity(reference, venues) >= 0.8


def test_venue_subset_is_not_a_full_match() -> None:
    assert venue_similarity("Nature", ["Nature Communications"]) <= 0.6


def test_title_similarity_tolerates_missing_subtitle_but_not_a_one_word_subset() -> None:
    full = "Why and how do journals retract articles? An analysis of Medline retractions"
    assert title_similarity("Why and how do journals retract articles", full) > 0.75
    assert title_similarity("Retractions", full) < 0.7
    assert title_similarity("Same Title", "same title.") == 1.0


def test_title_in_raw_text_discounts_short_titles() -> None:
    raw = "Campanario JM. Fraud: retracted articles are still being cited. Nature. 2000;408:288."
    assert title_in_raw_text(raw, "Fraud: retracted articles are still being cited") == 1.0
    assert title_in_raw_text(raw, "Nature") <= 0.25


def test_surname_similarity() -> None:
    assert surname_similarity("Müller", "Muller") == 1.0
    assert surname_similarity("van der Berg", "Berg") == 0.9
    assert surname_similarity("Smith", "Jones") == 0.0


def test_normalize_page() -> None:
    assert normalize_page("e0170056") == "e0170056"
    assert normalize_page("0288") == "288"
    assert normalize_page(None) is None
