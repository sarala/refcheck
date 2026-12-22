"""C5: retracted works by the manuscript's authors.

Matches by OpenAlex author id, or by name with a manuscript co-author also on the Retraction
Watch record, are `review`. Name-only matches are reported separately as `info` with low
confidence and are never presented as fact.
"""

from refcheck.checks.models import (
    CheckInput,
    Evidence,
    Flag,
    Severity,
    clean_title,
    doi_url,
    openalex_url,
)
from refcheck.checks.settings import C5Config
from refcheck.enrichment.models import AuthorMatch, AuthorRetraction


def _evidence(items: list[AuthorRetraction]) -> list[Evidence]:
    out = []
    for r in items:
        title = clean_title(r.work_title)
        when = f", retracted {r.retraction_date.isoformat()}" if r.retraction_date else ""
        rw = f" (Retraction Watch record {r.record_id})" if r.record_id else ""
        url = (
            doi_url(r.work_doi)
            if r.work_doi
            else openalex_url(r.work_openalex_id)
            if r.work_openalex_id
            else None
        )
        out.append(Evidence(label=f"{title}{when}{rw}", url=url))
    return out


def check_author_history(inp: CheckInput, cfg: C5Config) -> list[Flag]:
    authors = {a.idx: a for a in inp.enrichment.manuscript.authors}
    grouped: dict[tuple[int, AuthorMatch], list[AuthorRetraction]] = {}
    for r in inp.enrichment.author_retractions:
        grouped.setdefault((r.author_idx, r.match), []).append(r)

    flags = []
    for (idx, match), items in sorted(grouped.items()):
        author = authors.get(idx)
        name = author.name if author else f"Author {idx + 1}"
        n = len(items)
        works = "work" if n == 1 else "works"
        if match == AuthorMatch.OPENALEX_AUTHOR_ID:
            confidence = cfg.id_match_confidence * (author.confidence if author else 1.0)
            flag = Flag(
                check_id="C5",
                code="author_retractions",
                severity=Severity.REVIEW,
                confidence=round(confidence, 3),
                summary=f"{name} has {n} retracted {works} in OpenAlex.",
                explanation=(
                    "Found through the author's OpenAlex id, which was taken from the manuscript's "
                    "own OpenAlex record. OpenAlex author profiles can merge different people."
                ),
                evidence=(
                    [Evidence(label=f"{name} in OpenAlex", url=openalex_url(author.openalex_id))]
                    if author and author.openalex_id
                    else []
                )
                + _evidence(items),
                author_idx=idx,
                details={"match": match.value, "count": n},
            )
        elif match == AuthorMatch.NAME_AND_COAUTHOR:
            coauthors = sorted({c for r in items for c in r.coauthors})
            flag = Flag(
                check_id="C5",
                code="author_retractions_name_and_coauthor",
                severity=Severity.REVIEW,
                confidence=cfg.name_coauthor_confidence,
                summary=(
                    f"Retraction Watch lists {n} retracted {works} by "
                    f"{items[0].matched_name or name} with {', '.join(coauthors)}, "
                    + ("also an author" if len(coauthors) == 1 else "also authors")
                    + " of this manuscript."
                ),
                explanation=(
                    "Matched on first name and surname, corroborated by a shared co-author. "
                    "Likely the same people, but not confirmed by an identifier."
                ),
                evidence=_evidence(items),
                author_idx=idx,
                details={"match": match.value, "count": n, "coauthors": coauthors},
            )
        else:
            matched = items[0].matched_name or name
            flag = Flag(
                check_id="C5",
                code="author_retractions_name_only",
                severity=Severity.INFO,
                confidence=cfg.name_match_confidence,
                summary=(
                    f"Retraction Watch lists {n} retracted {works} by an author named "
                    f"{matched}. Name match only; not confirmed to be {name}."
                ),
                explanation=(
                    "Matched on first name and surname only. Common names produce false matches; "
                    "check the affiliations before relying on this."
                ),
                evidence=_evidence(items),
                author_idx=idx,
                details={"match": match.value, "count": n},
            )
        flags.append(flag)
    return flags
