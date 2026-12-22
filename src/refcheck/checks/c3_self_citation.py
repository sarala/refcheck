"""C3: share of references with at least one author in common with the manuscript."""

from refcheck.checks.authors import ManuscriptAuthors, ref_authors
from refcheck.checks.models import CheckInput, CheckResult, Evidence, Flag, Severity, doi_url
from refcheck.checks.settings import C3Config


def check_self_citation(inp: CheckInput, cfg: C3Config) -> CheckResult:
    ms = ManuscriptAuthors(inp.enrichment.manuscript)
    works = {w.ref_idx: w for w in inp.enrichment.works}
    considered = 0
    hits: list[tuple[int, str, bool]] = []  # (ref idx, matched name, matched by id)
    for ref in inp.references:
        work = works.get(ref.idx)
        authors = ref_authors(ref, work)
        if not authors:
            continue
        considered += 1
        has_ids = any(a.by_id for a in authors)
        for author in authors:
            idx = ms.match(author, has_ids)
            if idx is not None:
                by_id = author.by_id and author.key.removeprefix("id:") in ms.ids
                hits.append((ref.idx, author.name, by_id))
                break

    share = len(hits) / considered if considered else None
    metrics: dict[str, float | int | None] = {
        "self_citation_refs": len(hits),
        "self_citation_considered": considered,
        "self_citation_share": round(share, 4) if share is not None else None,
    }
    if share is None or considered < cfg.min_references or share < cfg.review_share:
        return CheckResult(flags=[], metrics=metrics)

    severity = Severity.HIGH if share >= cfg.high_share else Severity.REVIEW
    confidence = sum(
        cfg.id_match_confidence if by_id else cfg.name_match_confidence for _, _, by_id in hits
    ) / len(hits)
    n_by_id = sum(1 for _, _, b in hits if b)
    evidence = []
    for idx, name, matched_by_id in hits:
        work = works.get(idx)
        how = "OpenAlex author id" if matched_by_id else "name"
        label = f"Reference {idx + 1}: {name} (matched by {how})"
        evidence.append(Evidence(label=label, url=doi_url(work.doi) if work and work.doi else None))
    return CheckResult(
        flags=[
            Flag(
                check_id="C3",
                code="self_citation",
                severity=severity,
                confidence=round(confidence, 3),
                summary=(
                    f"{len(hits)} of {considered} references ({share:.0%}) share an author "
                    "with the manuscript."
                ),
                explanation=(
                    f"Threshold {cfg.review_share:.0%} for review, {cfg.high_share:.0%} for high. "
                    f"{n_by_id} matched by OpenAlex author id, {len(hits) - n_by_id} by name only. "
                    "Field baselines are not yet applied; some fields self-cite more than others."
                ),
                evidence=evidence,
                details={"share": round(share, 4), "matched_by_id": n_by_id},
            )
        ],
        metrics=metrics,
    )
