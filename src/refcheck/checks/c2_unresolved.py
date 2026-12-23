"""C2: references with no confident match, or with a DOI that points to a different work."""

from urllib.parse import unquote

from refcheck.checks.models import (
    CheckInput,
    Evidence,
    Flag,
    Severity,
    clean_title,
    doi_url,
    work_evidence,
)
from refcheck.checks.settings import C2Config
from refcheck.parsing.models import RawReference
from refcheck.resolvers.models import MatchStatus, Method, ResolvedReference, ScoredCandidate
from refcheck.resolvers.normalize import clean_doi

MAX_CANDIDATES = 3


def _candidates(candidates: list[ScoredCandidate]) -> list[Evidence]:
    out = []
    for sc in candidates[:MAX_CANDIDATES]:
        c = sc.candidate
        title = clean_title(c.title)
        label = f"Closest candidate (score {sc.score:.2f}): {title}"
        label += f", {c.year}" if c.year else ""
        url = doi_url(c.doi) if c.doi else None
        out.append(Evidence(label=label, url=url))
    return out


def _other_fields_agree(sc: ScoredCandidate) -> bool:
    """At least two of first author, year, venue and volume/pages agree with the DOI record."""
    f = sc.features
    agree = [
        f.first_author is not None and f.first_author >= 0.8,
        f.year is not None and f.year >= 1.0,
        f.venue is not None and f.venue >= 0.8,
        f.volume_pages is not None and f.volume_pages >= 0.8,
    ]
    return sum(agree) >= 2


def _looks_like_article(ref: RawReference) -> bool:
    return bool(ref.title and ref.venue and ref.year)


def _doi_flag(ref: RawReference, res: ResolvedReference, cited: str, encoded: bool) -> Flag | None:
    """Flags a cited DOI that does not lead to the cited work. None when it does."""
    if res.status == MatchStatus.MATCHED and (res.doi == cited or res.method == Method.DOI):
        # A DOI verified by its own lookup may redirect (e.g. a Zenodo concept DOI).
        return None
    n = ref.idx + 1
    via_doi = next((sc for sc in res.candidates if sc.via == Method.DOI), None)
    matched = res.status == MatchStatus.MATCHED
    cited_ev = Evidence(label=f"Cited DOI: {cited}", url=doi_url(cited))

    if via_doi is None:
        if res.doi_registered and not encoded:
            # Registered with an agency the indexes do not cover fully (DataCite, mEDRA, ...).
            code, severity, confidence = "unindexed_doi", Severity.INFO, 0.4
            summary = (
                f"Reference {n} gives DOI {cited}, which exists, but it is not in Crossref or "
                "OpenAlex, so RefCheck could not check that it is the right work."
            )
        elif encoded or res.doi_registered is None:
            # Percent-escapes from PDF extraction, or an API error: the DOI was not checked.
            if matched and (encoded or "doi: lookup failed" in res.decision_path):
                return None
            code, severity, confidence = "unverified_doi", Severity.INFO, 0.4
            summary = f"Reference {n} gives DOI {cited}, which could not be checked."
        elif matched:
            code, severity, confidence = "doi_not_registered", Severity.REVIEW, res.confidence
            summary = f"Reference {n} gives DOI {cited}, which is not registered at doi.org."
        else:
            code, severity, confidence = "fabricated_doi", Severity.HIGH, 0.9
            summary = (
                f"Reference {n} gives DOI {cited}, which is not registered at doi.org, "
                "and no matching work was found."
            )
    else:
        title = via_doi.features.title
        found = clean_title(via_doi.candidate.title)
        if title is None or not ref.title or _other_fields_agree(via_doi):
            # No usable title (a garbled, split or title-less reference), or the title is the
            # only disagreement: the DOI cannot be confirmed, but nothing contradicts it.
            if matched:
                return None
            code, severity, confidence = "incomplete_reference", Severity.INFO, 0.4
            summary = (
                f'Reference {n} could not be confirmed: its DOI points to "{found[:100]}", '
                "but the reference has no matching title."
            )
        elif matched:
            code, severity, confidence = "doi_mismatch", Severity.REVIEW, res.confidence
            summary = f"Reference {n} gives DOI {cited}, which points to a different work."
        else:
            code, severity = "doi_mismatch", Severity.HIGH if title < 0.5 else Severity.REVIEW
            confidence = round(1 - via_doi.score, 3)
            summary = (
                f"Reference {n} gives DOI {cited}, which points to a different work, "
                "and no matching work was found."
            )
    evidence = [cited_ev]
    if via_doi is not None:
        evidence += work_evidence(
            via_doi.candidate.doi, via_doi.candidate.openalex_id, "DOI record"
        )
    if matched:
        evidence += work_evidence(res.doi, res.openalex_id, "Matched by search")
    else:
        evidence += _candidates([sc for sc in res.candidates if sc is not via_doi])
    explanation = "; ".join(res.decision_path) + "."
    return Flag(
        check_id="C2",
        code=code,
        severity=severity,
        confidence=round(confidence, 3),
        summary=summary,
        explanation=f"Decision path: {explanation}",
        evidence=evidence,
        reference_idx=ref.idx,
    )


def _flag(ref: RawReference, res: ResolvedReference, cfg: C2Config) -> Flag | None:
    if not (ref.title or ref.raw_text):
        return None
    raw_doi = clean_doi(ref.doi)
    if raw_doi:
        cited = unquote(raw_doi)
        return _doi_flag(ref, res, cited, encoded=cited != raw_doi)
    if res.status == MatchStatus.MATCHED:
        return None

    n = ref.idx + 1
    top = res.candidates[0].score if res.candidates else 0.0
    if res.status == MatchStatus.AMBIGUOUS:
        if not cfg.flag_ambiguous:
            return None
        return Flag(
            check_id="C2",
            code="ambiguous_reference",
            severity=Severity.INFO,
            confidence=0.5,
            summary=f"Reference {n} could not be matched to a single work.",
            explanation=f"{res.decision_path[-1] if res.decision_path else 'Ambiguous match'}.",
            evidence=_candidates(res.candidates),
            reference_idx=ref.idx,
        )

    if any("failed" in s for s in res.decision_path):
        return Flag(
            check_id="C2",
            code="unverified_reference",
            severity=Severity.INFO,
            confidence=0.3,
            summary=f"Reference {n} could not be verified because a lookup failed.",
            explanation="Crossref or OpenAlex returned an error for this reference; retry later.",
            evidence=_candidates(res.candidates),
            reference_idx=ref.idx,
        )

    article = _looks_like_article(ref)
    return Flag(
        check_id="C2",
        code="unresolved_reference",
        severity=Severity.REVIEW if article else Severity.INFO,
        confidence=max(0.3, round(1 - top, 3)) if article else 0.3,
        summary=f"Reference {n} was not found in Crossref or OpenAlex.",
        explanation=(
            f"No candidate reached the match floor (best score {top:.2f}). The reference may be "
            "fabricated, garbled, or a source these indexes do not cover (report, web page, book)."
        ),
        evidence=_candidates(res.candidates),
        reference_idx=ref.idx,
    )


def check_unresolved(inp: CheckInput, cfg: C2Config) -> list[Flag]:
    refs = {r.idx: r for r in inp.references}
    flags = []
    for res in inp.resolved:
        ref = refs.get(res.idx)
        flag = _flag(ref, res, cfg) if ref else None
        if flag:
            flags.append(flag)
    return flags
