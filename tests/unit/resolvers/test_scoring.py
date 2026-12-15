from refcheck.parsing.models import PersonName, RawReference
from refcheck.resolvers.models import Candidate, Features, Source
from refcheck.resolvers.scoring import compute_features, score
from refcheck.resolvers.settings import ScoringConfig, load_resolution_config

CFG: ScoringConfig = load_resolution_config("config").scoring

REF = RawReference(
    idx=0,
    title="Misconduct accounts for the majority of retracted scientific publications",
    venue="Proc Natl Acad Sci U S A",
    authors=[PersonName(forenames=["F"], surname="Fang")],
    year=2012,
    volume="109",
    first_page="17028",
)


def _cand(**kw: object) -> Candidate:
    base: dict[str, object] = {
        "sources": [Source.CROSSREF],
        "doi": "10.1073/pnas.1212247109",
        "title": "Misconduct accounts for the majority of retracted scientific publications",
        "author_surnames": ["Fang", "Steen", "Casadevall"],
        "year": 2012,
        "venues": ["Proceedings of the National Academy of Sciences"],
        "volume": "109",
        "first_page": "17028",
    }
    return Candidate.model_validate(base | kw)


def test_exact_record_scores_near_one() -> None:
    f = compute_features(REF, _cand(), CFG)
    assert f.title == 1.0 and f.first_author == 1.0 and f.year == 1.0
    assert score(f, CFG) > 0.95


def test_year_off_by_one_is_partial_credit() -> None:
    assert compute_features(REF, _cand(year=2013), CFG).year == CFG.year_scores[1]
    assert compute_features(REF, _cand(year=2020), CFG).year == 0.0


def test_author_in_later_position_gets_half_credit() -> None:
    f = compute_features(REF, _cand(author_surnames=["Steen", "Fang"]), CFG)
    assert f.first_author == 0.5


def test_notice_titles_are_penalized() -> None:
    title = "Correction for Fang et al., " + str(REF.title)
    f = compute_features(REF, _cand(title=title, author_surnames=[]), CFG)
    assert f.title is not None and f.title < 0.75


def test_missing_features_are_left_out_not_counted_as_zero() -> None:
    f = Features(title=1.0, year=1.0)
    assert score(f, CFG) == 1.0


def test_no_title_feature_means_no_match() -> None:
    assert score(Features(first_author=1.0, year=1.0), CFG) == 0.0


def test_raw_text_only_reference_uses_raw_string_for_author_and_year() -> None:
    ref = RawReference(
        idx=0,
        raw_text="Fang FC, Steen RG. Misconduct accounts for the majority of retracted "
        "scientific publications. PNAS. 2012;109:17028.",
    )
    f = compute_features(ref, _cand(), CFG)
    assert f.title == 1.0 and f.first_author == 1.0 and f.year == 1.0
    assert compute_features(ref, _cand(year=2015), CFG).year == 0.0
    assert (
        compute_features(ref.model_copy(update={"raw_text": "no year"}), _cand(), CFG).year is None
    )
