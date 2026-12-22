"""C1: references to retracted works, or works with an expression of concern or correction."""

from datetime import date

from refcheck.checks.models import (
    CheckInput,
    Evidence,
    Flag,
    Severity,
    crossref_url,
    doi_url,
    work_evidence,
)
from refcheck.checks.settings import C1Config
from refcheck.enrichment.models import Notice, NoticeSource, NoticeType, WorkRecord

_AUTHORITY = {
    NoticeSource.CROSSREF_PUBLISHER: "publisher (Crossref)",
    NoticeSource.CROSSREF_RETRACTION_WATCH: "Retraction Watch",
    NoticeSource.RETRACTION_WATCH: "Retraction Watch",
}
_LABEL = {
    NoticeType.RETRACTION: "Retraction",
    NoticeType.EXPRESSION_OF_CONCERN: "Expression of concern",
    NoticeType.CORRECTION: "Correction",
}


def _notice_evidence(notices: list[Notice]) -> list[Evidence]:
    out: list[Evidence] = []
    seen: set[str] = set()
    reasons_by_record = {n.record_id: n.reasons for n in notices if n.record_id and n.reasons}
    for n in sorted(notices, key=lambda n: (n.date is None, n.date)):
        label = _LABEL.get(n.type)
        if label is None:
            continue
        when = f", {n.date.isoformat()}" if n.date else ""
        if n.notice_doi and n.notice_doi not in seen:
            seen.add(n.notice_doi)
            out.append(
                Evidence(
                    label=f"{label} notice{when}: doi:{n.notice_doi}", url=doi_url(n.notice_doi)
                )
            )
        if n.record_id and f"rw:{n.record_id}" not in seen:
            seen.add(f"rw:{n.record_id}")
            found = reasons_by_record.get(n.record_id, [])
            reasons = f": {'; '.join(found[:3])}" if found else ""
            out.append(Evidence(label=f"Retraction Watch record {n.record_id}{reasons}"))
    return out


def _flag_for(
    work: WorkRecord, confidence: float, ms_date: date | None, cfg: C1Config
) -> Flag | None:
    by_type: dict[NoticeType, list[Notice]] = {}
    for n in work.notices:
        by_type.setdefault(n.type, []).append(n)
    retractions = by_type.get(NoticeType.RETRACTION, [])
    concerns = by_type.get(NoticeType.EXPRESSION_OF_CONCERN, [])
    corrections = by_type.get(NoticeType.CORRECTION, [])

    if retractions or work.openalex_is_retracted:
        code, notices = "retracted_reference", retractions
        authorities = {_AUTHORITY[n.source] for n in retractions if n.source in _AUTHORITY}
        if work.openalex_is_retracted:
            authorities.add("OpenAlex")
    elif concerns:
        code, notices = "expression_of_concern", concerns
        authorities = {_AUTHORITY[n.source] for n in concerns if n.source in _AUTHORITY}
    elif corrections:
        code, notices = "corrected_reference", corrections
        authorities = {_AUTHORITY[n.source] for n in corrections if n.source in _AUTHORITY}
    else:
        return None

    dates = sorted(n.date for n in notices if n.date)
    first = dates[0] if dates else None
    reinstated = NoticeType.REINSTATEMENT in by_type
    after_manuscript = bool(first and ms_date and first > ms_date)

    if code == "retracted_reference":
        severity = Severity.REVIEW if after_manuscript or reinstated else Severity.HIGH
        what = "a retracted work"
    elif code == "expression_of_concern":
        severity = Severity.REVIEW
        what = "a work with an expression of concern"
    else:
        severity = Severity.INFO
        what = "a work that has a published correction"

    if authorities == {"OpenAlex"}:
        factor = cfg.openalex_only_factor
    elif len(authorities) == 1:
        factor = cfg.single_source_factor
    else:
        factor = 1.0

    when = (
        f" ({_LABEL.get(notices[0].type, 'notice').lower()} dated {first.isoformat()})"
        if first and notices
        else ""
    )
    parts = [f"Reported by: {', '.join(sorted(authorities))}."]
    if first:
        parts.append(f"Earliest notice {first.isoformat()}.")
    if ms_date:
        parts.append(
            f"Manuscript published {ms_date}; the notice came "
            + ("after it." if after_manuscript else "before it.")
        )
    else:
        parts.append("Manuscript date unknown, so the notice is assumed to predate it.")
    if reinstated:
        parts.append("Retraction Watch also lists a reinstatement.")
    parts.append(f"Reference resolution confidence {confidence:.2f}.")

    evidence = work_evidence(work.doi, work.openalex_id)
    evidence += _notice_evidence(notices)
    if work.doi and any(n.source != NoticeSource.RETRACTION_WATCH for n in notices):
        evidence.append(Evidence(label="Crossref record (updated-by)", url=crossref_url(work.doi)))

    return Flag(
        check_id="C1",
        code=code,
        severity=severity,
        confidence=round(confidence * factor, 3),
        summary=f"Reference {work.ref_idx + 1} cites {what}{when}.",
        explanation=" ".join(parts),
        evidence=evidence,
        reference_idx=work.ref_idx,
        details={
            "sources": sorted(authorities),
            "first_notice_date": first.isoformat() if first else None,
            "after_manuscript": after_manuscript,
            "reasons": sorted({r for n in notices for r in n.reasons}),
        },
    )


def check_retractions(inp: CheckInput, cfg: C1Config) -> list[Flag]:
    confidence = {r.idx: r.confidence for r in inp.resolved}
    ms_date = inp.enrichment.manuscript.publication_date
    flags = []
    for work in inp.enrichment.works:
        flag = _flag_for(work, confidence.get(work.ref_idx, 0.0), ms_date, cfg)
        if flag:
            flags.append(flag)
    return flags
