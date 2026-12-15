"""Hand-weighted candidate scoring (SPEC section 6, step 4)."""

import re

from refcheck.parsing.models import RawReference
from refcheck.resolvers.models import Candidate, Features
from refcheck.resolvers.normalize import (
    fold,
    normalize_page,
    surname_similarity,
    title_in_raw_text,
    title_similarity,
    venue_similarity,
)
from refcheck.resolvers.settings import ScoringConfig

_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")


def _first_author(ref: RawReference, cand: Candidate) -> float | None:
    surname = next((a.surname for a in ref.authors if a.surname), None)
    if not cand.author_surnames:
        return None
    if not surname:
        # Unparsed reference: look for the candidate's first author in the raw string.
        if not ref.raw_text:
            return None
        first = fold(cand.author_surnames[0])
        return 1.0 if first and f" {first} " in f" {fold(ref.raw_text)} " else 0.0
    if surname_similarity(surname, cand.author_surnames[0]) > 0:
        return surname_similarity(surname, cand.author_surnames[0])
    # Author order is sometimes garbled by the parser; partial credit for a later position.
    later = max((surname_similarity(surname, s) for s in cand.author_surnames[1:4]), default=0.0)
    return 0.5 * later


def _year(ref: RawReference, cand: Candidate, year_scores: list[float]) -> float | None:
    if cand.year is None:
        return None
    if ref.year is not None:
        diff = abs(ref.year - cand.year)
    else:
        # Unparsed reference: compare with the closest year that appears in the raw string.
        years = [int(y) for y in _YEAR.findall(ref.raw_text or "")]
        if not years:
            return None
        diff = min(abs(y - cand.year) for y in years)
    return year_scores[min(diff, len(year_scores) - 1)]


def _volume_pages(ref: RawReference, cand: Candidate) -> float | None:
    checks: list[float] = []
    if ref.volume and cand.volume:
        checks.append(1.0 if ref.volume.strip() == cand.volume.strip() else 0.0)
    ref_page, cand_page = normalize_page(ref.first_page), normalize_page(cand.first_page)
    if ref_page and cand_page:
        checks.append(1.0 if ref_page == cand_page else 0.0)
    return sum(checks) / len(checks) if checks else None


def _is_notice(cand_title: str | None, ref_title: str | None, prefixes: list[str]) -> bool:
    if not cand_title:
        return False

    def starts(text: str) -> bool:
        lowered = text.strip().lower()
        return any(lowered.startswith(p) for p in prefixes)

    return starts(cand_title) and not (ref_title and starts(ref_title))


def compute_features(ref: RawReference, cand: Candidate, config: ScoringConfig) -> Features:
    title: float | None = None
    if cand.title:
        if ref.title:
            title = title_similarity(ref.title, cand.title)
        elif ref.raw_text:
            title = title_in_raw_text(ref.raw_text, cand.title)
    if title is not None and _is_notice(cand.title, ref.title, config.notice_prefixes):
        title *= config.notice_penalty
    venue = venue_similarity(ref.venue, cand.venues) if ref.venue and cand.venues else None
    return Features(
        title=title,
        first_author=_first_author(ref, cand),
        year=_year(ref, cand, config.year_scores),
        venue=venue,
        volume_pages=_volume_pages(ref, cand),
        type_prior=config.type_priors.get(cand.work_type or "", 1.0),
    )


def score(features: Features, config: ScoringConfig) -> float:
    """Weighted mean over the features present, times the record-type prior.

    Without a title score there is no match.
    """
    if features.title is None:
        return 0.0
    weights: dict[str, float] = config.weights.model_dump()
    values: dict[str, float | None] = features.model_dump()
    present = {k: (w, v) for k, w in weights.items() if (v := values[k]) is not None}
    total = sum(w for w, _ in present.values())
    weighted = sum(w * v for w, v in present.values()) / total
    return round(weighted * features.type_prior, 4)
