"""Stage 4: retraction status, authorships, venues and fields for the manuscript and its
references, from Crossref `updated-by`, OpenAlex and the Retraction Watch dataset.

Every source is optional: a failed call leaves its fields empty and is counted in the stats,
so checks can say what they could not verify.
"""

import asyncio
from datetime import date
from typing import Any, Protocol

from refcheck.checks.settings import ChecksConfig
from refcheck.enrichment.models import (
    AuthorMatch,
    AuthorMethod,
    AuthorRetraction,
    Enrichment,
    EnrichmentStats,
    ManuscriptProfile,
    Notice,
    NoticeSource,
    NoticeType,
    ResolvedAuthor,
    WorkAuthor,
    WorkRecord,
)
from refcheck.enrichment.names import full_name_key, initial_key, split_display_name
from refcheck.parsing.models import ManuscriptAuthor, ParsedManuscript
from refcheck.resolvers.http import ApiError, ApiUsage
from refcheck.resolvers.models import Candidate, MatchStatus, ResolvedReference
from refcheck.resolvers.normalize import clean_doi, strip_openalex_id, title_similarity
from refcheck.resolvers.openalex import OpenAlexBudgetExceeded
from refcheck.resolvers.retraction_watch import RetractionIndex, RetractionRecord, author_keys

_CROSSREF_TYPES = {
    "retraction": NoticeType.RETRACTION,
    "partial_retraction": NoticeType.RETRACTION,
    "withdrawal": NoticeType.RETRACTION,
    "removal": NoticeType.RETRACTION,
    "expression_of_concern": NoticeType.EXPRESSION_OF_CONCERN,
    "correction": NoticeType.CORRECTION,
    "erratum": NoticeType.CORRECTION,
    "corrigendum": NoticeType.CORRECTION,
    "addendum": NoticeType.CORRECTION,
    "clarification": NoticeType.CORRECTION,
    "reinstatement": NoticeType.REINSTATEMENT,
}
_RW_NATURES = {
    "retraction": NoticeType.RETRACTION,
    "expression of concern": NoticeType.EXPRESSION_OF_CONCERN,
    "correction": NoticeType.CORRECTION,
    "reinstatement": NoticeType.REINSTATEMENT,
}


class CrossrefRecords(Protocol):
    async def lookup_record(self, doi: str) -> dict[str, Any] | None: ...


class OpenAlexWorks(Protocol):
    async def work(self, id_kind: str, value: str) -> dict[str, Any] | None: ...
    async def search(self, query: str, per_page: int) -> list[Candidate]: ...
    async def abstract(self, openalex_id: str) -> str | None: ...
    async def retracted_works_by_authors(self, author_ids: list[str]) -> list[dict[str, Any]]: ...


def _date_parts(value: dict[str, Any] | None) -> date | None:
    parts = ((value or {}).get("date-parts") or [[None]])[0]
    if not parts or not isinstance(parts[0], int):
        return None
    year, month, day = [*parts, 1, 1][:3]
    try:
        return date(year, month or 1, day or 1)
    except (TypeError, ValueError):
        return None


def _iso_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def crossref_notices(record: dict[str, Any]) -> list[Notice]:
    notices = []
    for update in record.get("updated-by") or []:
        source = (
            NoticeSource.CROSSREF_RETRACTION_WATCH
            if update.get("source") == "retraction-watch"
            else NoticeSource.CROSSREF_PUBLISHER
        )
        notices.append(
            Notice(
                type=_CROSSREF_TYPES.get(str(update.get("type", "")).lower(), NoticeType.OTHER),
                source=source,
                notice_doi=clean_doi(update.get("DOI")),
                date=_date_parts(update.get("updated")),
                record_id=update.get("record-id"),
            )
        )
    return notices


def rw_notice(record: RetractionRecord) -> Notice:
    return Notice(
        type=_RW_NATURES.get(record.nature.lower(), NoticeType.OTHER),
        source=NoticeSource.RETRACTION_WATCH,
        notice_doi=record.retraction_doi,
        date=record.retraction_date,
        record_id=record.record_id,
        reasons=record.reasons,
    )


def _authors(work: dict[str, Any]) -> list[WorkAuthor]:
    out = []
    for authorship in work.get("authorships") or []:
        author = authorship.get("author") or {}
        out.append(
            WorkAuthor(
                name=author.get("display_name") or "",
                openalex_id=strip_openalex_id(author.get("id")),
                orcid=strip_openalex_id(author.get("orcid")),
            )
        )
    return out


def _venue(work: dict[str, Any]) -> tuple[str | None, str | None]:
    source = (work.get("primary_location") or {}).get("source") or {}
    return strip_openalex_id(source.get("id")), source.get("display_name")


def _field(work: dict[str, Any]) -> tuple[str | None, str | None]:
    field = (work.get("primary_topic") or {}).get("field") or {}
    return strip_openalex_id(field.get("id")), field.get("display_name")


def match_authors(parsed: list[ManuscriptAuthor], record: list[WorkAuthor]) -> list[ResolvedAuthor]:
    """Link parsed manuscript authors to the authorships of the manuscript's OpenAlex record.

    ORCID first, then full name, then surname plus initial. With no parsed authors, the
    record's authorships are used as they are.
    """
    if not parsed:
        resolved = []
        for i, wa in enumerate(record):
            forename, surname = split_display_name(wa.name)
            resolved.append(
                ResolvedAuthor(
                    idx=i,
                    name=wa.name,
                    forename=forename,
                    surname=surname,
                    openalex_id=wa.openalex_id,
                    orcid=wa.orcid,
                    method=AuthorMethod.MANUSCRIPT_RECORD,
                    confidence=0.95,
                )
            )
        return resolved

    keyed = []
    for wa in record:
        forename, surname = split_display_name(wa.name)
        keyed.append((wa, full_name_key(forename, surname), initial_key(forename, surname)))

    resolved = []
    used: set[int] = set()
    for i, author in enumerate(parsed):
        forename = " ".join(author.name.forenames) or None
        surname = author.name.surname
        full, initial = full_name_key(forename, surname), initial_key(forename, surname)
        match: tuple[int, float] | None = None
        for j, (wa, wa_full, wa_initial) in enumerate(keyed):
            if j in used:
                continue
            if author.orcid and wa.orcid and author.orcid.endswith(wa.orcid):
                match = (j, 0.99)
                break
            if full and full == wa_full:
                match = (j, 0.95)
                break
            if match is None and initial and initial == wa_initial:
                match = (j, 0.85)
        base = {"idx": i, "name": author.name.display, "forename": forename, "surname": surname}
        if match is None:
            resolved.append(
                ResolvedAuthor(
                    **base, orcid=author.orcid, method=AuthorMethod.NAME_ONLY, confidence=0.0
                )
            )
            continue
        j, confidence = match
        used.add(j)
        wa = keyed[j][0]
        resolved.append(
            ResolvedAuthor(
                **base,
                openalex_id=wa.openalex_id,
                orcid=author.orcid or wa.orcid,
                method=AuthorMethod.MANUSCRIPT_RECORD,
                confidence=confidence,
            )
        )
    return resolved


class Enricher:
    def __init__(
        self,
        crossref: CrossrefRecords,
        openalex: OpenAlexWorks,
        retractions: RetractionIndex,
        config: ChecksConfig,
        usage: ApiUsage | None = None,
        search_cost_usd: float = 0.0,
    ) -> None:
        self._crossref = crossref
        self._openalex = openalex
        self._retractions = retractions
        self._cfg = config
        self._usage = usage or ApiUsage()
        self._search_cost = search_cost_usd

    async def enrich(
        self, manuscript: ParsedManuscript, resolved: list[ResolvedReference]
    ) -> Enrichment:
        profile_task = asyncio.create_task(self._manuscript(manuscript))
        matched = [
            r for r in resolved if r.status == MatchStatus.MATCHED and (r.doi or r.openalex_id)
        ]
        works = list(await asyncio.gather(*(self._work(r) for r in matched)))
        profile = await profile_task

        by_doi = self._retractions.by_dois(w.doi for w in works if w.doi)
        for work in works:
            work.notices += [rw_notice(rec) for rec in by_doi.get(work.doi or "", [])]

        author_retractions = await self._author_retractions(profile)
        net = self._usage.network
        cost = (
            net.get("openalex.list", 0) * self._cfg.enrichment.openalex_list_cost_usd
            + net.get("openalex.search", 0) * self._search_cost
        )
        return Enrichment(
            manuscript=profile,
            works=works,
            author_retractions=author_retractions,
            stats=EnrichmentStats(
                api_calls=dict(net),
                cache_hits=dict(self._usage.cache_hits),
                api_errors=dict(self._usage.errors),
                openalex_cost_usd=round(cost, 4),
            ),
        )

    async def abstracts(self, openalex_ids: list[str]) -> dict[str, str]:
        """Abstracts by OpenAlex id. Works without one, or whose lookup fails, are left out."""

        async def one(openalex_id: str) -> str | None:
            try:
                return await self._openalex.abstract(openalex_id)
            except ApiError:
                return None

        ids = list(dict.fromkeys(openalex_ids))
        texts = await asyncio.gather(*(one(i) for i in ids))
        return {i: t for i, t in zip(ids, texts, strict=True) if t}

    async def _safe_work(self, id_kind: str, value: str) -> dict[str, Any] | None:
        try:
            return await self._openalex.work(id_kind, value)
        except ApiError:
            return None

    async def _manuscript(self, manuscript: ParsedManuscript) -> ManuscriptProfile:
        doi = clean_doi(manuscript.doi)
        work = await self._safe_work("doi", doi) if doi else None
        if work is None and manuscript.title:
            work = await self._find_by_title(manuscript.title)
        if work is None:
            return ManuscriptProfile(
                doi=doi,
                title=manuscript.title,
                authors=match_authors(manuscript.authors, []),
            )
        venue_id, _ = _venue(work)
        field_id, field_name = _field(work)
        return ManuscriptProfile(
            doi=doi or clean_doi(work.get("doi")),
            openalex_id=strip_openalex_id(work.get("id")),
            title=manuscript.title or work.get("title"),
            publication_date=_iso_date(work.get("publication_date")),
            venue_id=venue_id,
            field_id=field_id,
            field_name=field_name,
            authors=match_authors(manuscript.authors, _authors(work)),
        )

    async def _find_by_title(self, title: str) -> dict[str, Any] | None:
        try:
            found = await self._openalex.search(title, 3)
        except (ApiError, OpenAlexBudgetExceeded):
            return None
        for cand in found:
            if (
                cand.openalex_id
                and cand.title
                and title_similarity(title, cand.title)
                >= self._cfg.enrichment.manuscript_title_match
            ):
                return await self._safe_work("openalex", cand.openalex_id)
        return None

    async def _work(self, ref: ResolvedReference) -> WorkRecord:
        async def crossref() -> dict[str, Any] | None:
            if not ref.doi:
                return None
            try:
                return await self._crossref.lookup_record(ref.doi)
            except ApiError:
                return None

        async def openalex() -> dict[str, Any] | None:
            if ref.openalex_id:
                return await self._safe_work("openalex", ref.openalex_id)
            return await self._safe_work("doi", ref.doi) if ref.doi else None

        cr, oa = await asyncio.gather(crossref(), openalex())
        record = WorkRecord(ref_idx=ref.idx, doi=ref.doi, openalex_id=ref.openalex_id)
        if cr:
            record.notices = crossref_notices(cr)
            record.title = next(iter(cr.get("title") or []), None)
        if oa:
            record.openalex_id = record.openalex_id or strip_openalex_id(oa.get("id"))
            record.title = record.title or oa.get("title")
            record.year = oa.get("publication_year")
            record.venue_id, record.venue_name = _venue(oa)
            record.field_id, record.field_name = _field(oa)
            record.authors = _authors(oa)
            record.openalex_is_retracted = oa.get("is_retracted")
        return record

    async def _author_retractions(self, profile: ManuscriptProfile) -> list[AuthorRetraction]:
        out: list[AuthorRetraction] = []
        idx_by_id = {a.openalex_id: a.idx for a in profile.authors if a.openalex_id}
        works: list[dict[str, Any]] = []
        if idx_by_id:
            try:
                works = await self._openalex.retracted_works_by_authors(list(idx_by_id))
            except ApiError:
                works = []
        seen: set[tuple[int, str]] = set()
        dois = [d for d in (clean_doi(w.get("doi")) for w in works) if d]
        rw_dates = {
            doi: min(
                (
                    r.retraction_date
                    for r in recs
                    if r.retraction_date and r.nature.lower() == "retraction"
                ),
                default=None,
            )
            for doi, recs in self._retractions.by_dois(dois).items()
        }
        for work in works:
            doi = clean_doi(work.get("doi"))
            for wa in _authors(work):
                idx = idx_by_id.get(wa.openalex_id or "")
                if idx is None:
                    continue
                seen.add((idx, doi or ""))
                out.append(
                    AuthorRetraction(
                        author_idx=idx,
                        match=AuthorMatch.OPENALEX_AUTHOR_ID,
                        work_doi=doi,
                        work_openalex_id=strip_openalex_id(work.get("id")),
                        work_title=work.get("title"),
                        retraction_date=rw_dates.get(doi or ""),
                    )
                )

        # Retraction Watch by name. A match is corroborated when another manuscript author is
        # also on the record. Uncorroborated matches are kept only for authors without an
        # OpenAlex id: with an id, the OpenAlex list above is the better source.
        keys = {a.idx: k for a in profile.authors if (k := full_name_key(a.forename, a.surname))}
        has_id = {a.idx for a in profile.authors if a.openalex_id}
        by_key = self._retractions.by_author_keys(keys.values())
        for idx, key in keys.items():
            for rec in by_key.get(key, []):
                work_key = rec.original_doi or f"rw:{rec.record_id}"
                if rec.nature.lower() != "retraction" or (idx, work_key) in seen:
                    continue
                on_record = author_keys(rec)
                coauthors = sorted(
                    profile.authors[i].name for i, k in keys.items() if i != idx and k in on_record
                )
                if not coauthors and idx in has_id:
                    continue
                seen.add((idx, work_key))
                matched_name = next(
                    (n for n in rec.authors if full_name_key(*split_display_name(n)) == key), None
                )
                out.append(
                    AuthorRetraction(
                        author_idx=idx,
                        match=AuthorMatch.NAME_AND_COAUTHOR if coauthors else AuthorMatch.NAME_ONLY,
                        work_doi=rec.original_doi,
                        work_title=rec.title,
                        retraction_date=rec.retraction_date,
                        record_id=rec.record_id,
                        matched_name=matched_name,
                        coauthors=coauthors,
                    )
                )
        return out
