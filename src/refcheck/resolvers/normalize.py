"""Text normalization and field similarity used by candidate scoring."""

import re
import unicodedata

from rapidfuzz import fuzz

_STOPWORDS = frozenset({"the", "of", "and", "for", "in", "on", "a", "an", "to", "de", "der"})
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
# Status labels some publishers prepend to the title of the article itself.
_STATUS_PREFIX = re.compile(r"^\s*(retracted( article)?|withdrawn)\s*[:.\-]\s*", re.IGNORECASE)
_DOI_PREFIX = re.compile(r"^(https?://(dx\.)?doi\.org/|doi:)", re.IGNORECASE)


def fold(text: str) -> str:
    """Lowercase, strip diacritics and markup, and collapse punctuation to spaces."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("&", " and ").replace(".", "")
    return _NON_ALNUM.sub(" ", text).strip()


def tokens(text: str, drop_stopwords: bool = False) -> list[str]:
    words = fold(text).split()
    return [w for w in words if w not in _STOPWORDS] if drop_stopwords else words


def _join_initialisms(words: list[str]) -> list[str]:
    """Collapse runs of single letters: ["u", "s", "a"] -> ["usa"]."""
    out: list[str] = []
    in_run = False
    for word in words:
        single = len(word) == 1
        if single and in_run:
            out[-1] += word
        else:
            out.append(word)
        in_run = single
    return out


def clean_doi(value: str | None) -> str | None:
    if not value:
        return None
    return _DOI_PREFIX.sub("", value.strip()).lower() or None


def strip_openalex_id(value: str | None) -> str | None:
    return value.rsplit("/", 1)[-1] if value else None


def title_similarity(reference_title: str, candidate_title: str) -> float:
    """Blend of token-set (tolerates a missing subtitle) and token-sort (penalizes subsets)."""
    a, b = fold(reference_title), fold(_STATUS_PREFIX.sub("", candidate_title))
    if not a or not b:
        return 0.0
    if min(len(a.split()), len(b.split())) < 3:
        # A one- or two-word title is a subset of too many others for token-set to be safe.
        return fuzz.token_sort_ratio(a, b) / 100
    return (0.6 * fuzz.token_set_ratio(a, b) + 0.4 * fuzz.token_sort_ratio(a, b)) / 100


def title_in_raw_text(raw_text: str, candidate_title: str) -> float:
    """How fully the candidate title appears in an unparsed reference string."""
    a, b = fold(raw_text), fold(candidate_title)
    if not a or not b:
        return 0.0
    # Very short titles ("Nature") would otherwise match almost any string.
    length_factor = min(1.0, len(b.split()) / 4)
    return fuzz.token_set_ratio(a, b) / 100 * length_factor


def _is_abbreviation(short: str, word: str) -> bool:
    """True if `short` abbreviates `word`: same first letter, letters in order (natl, national)."""
    if not short or not word or short[0] != word[0] or len(short) > len(word):
        return False
    pos = 0
    for ch in short:
        pos = word.find(ch, pos)
        if pos < 0:
            return False
        pos += 1
    return True


def _abbreviation_score(ref: list[str], cand: list[str]) -> float:
    matched, j = 0, 0
    for word in ref:
        while j < len(cand) and not _is_abbreviation(word, cand[j]):
            j += 1
        if j == len(cand):
            break
        matched += 1
        j += 1
    return matched / max(len(ref), len(cand))


def venue_similarity(reference_venue: str, candidate_venues: list[str]) -> float:
    """Best match against any candidate venue name, allowing NLM-style abbreviations."""
    ref = _join_initialisms(tokens(reference_venue, drop_stopwords=True))
    if not ref:
        return 0.0
    best = 0.0
    for venue in candidate_venues:
        cand = _join_initialisms(tokens(venue, drop_stopwords=True))
        if not cand:
            continue
        sort_ratio = fuzz.token_sort_ratio(" ".join(ref), " ".join(cand)) / 100
        best = max(best, sort_ratio, _abbreviation_score(ref, cand))
    return best


def surname_similarity(a: str, b: str) -> float:
    fa, fb = fold(a).replace(" ", ""), fold(b).replace(" ", "")
    if not fa or not fb:
        return 0.0
    if fa == fb:
        return 1.0
    # Particles ("van der Berg" vs "Berg") and small spelling variants.
    if min(len(fa), len(fb)) >= 3 and (fa.endswith(fb) or fb.endswith(fa)):
        return 0.9
    return 0.9 if fuzz.ratio(fa, fb) >= 90 else 0.0


def normalize_page(value: str | None) -> str | None:
    if not value:
        return None
    return fold(value).replace(" ", "").lstrip("0") or None
