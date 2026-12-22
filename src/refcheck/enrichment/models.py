"""Typed output of the enrich stage: retraction status, authorships, venues and topics."""

import datetime as dt
from enum import StrEnum

from pydantic import BaseModel, Field


class NoticeType(StrEnum):
    RETRACTION = "retraction"
    EXPRESSION_OF_CONCERN = "expression_of_concern"
    CORRECTION = "correction"
    REINSTATEMENT = "reinstatement"
    OTHER = "other"


class NoticeSource(StrEnum):
    CROSSREF_PUBLISHER = "crossref_publisher"
    CROSSREF_RETRACTION_WATCH = "crossref_retraction_watch"
    RETRACTION_WATCH = "retraction_watch"
    OPENALEX = "openalex"


class Notice(BaseModel):
    """A retraction, expression of concern or correction attached to a work."""

    type: NoticeType
    source: NoticeSource
    notice_doi: str | None = None
    date: dt.date | None = None
    record_id: str | None = None
    reasons: list[str] = Field(default_factory=list)


class WorkAuthor(BaseModel):
    name: str
    openalex_id: str | None = None
    orcid: str | None = None


class WorkRecord(BaseModel):
    """What is known about one cited work, keyed by the reference index."""

    ref_idx: int
    doi: str | None = None
    openalex_id: str | None = None
    title: str | None = None
    year: int | None = None
    venue_id: str | None = None
    venue_name: str | None = None
    field_id: str | None = None
    field_name: str | None = None
    authors: list[WorkAuthor] = Field(default_factory=list)
    openalex_is_retracted: bool | None = None
    notices: list[Notice] = Field(default_factory=list)


class AuthorMethod(StrEnum):
    MANUSCRIPT_RECORD = "manuscript_record"  # authorship of the manuscript's own OpenAlex record
    NAME_ONLY = "name_only"


class ResolvedAuthor(BaseModel):
    idx: int
    name: str
    surname: str | None = None
    forename: str | None = None
    openalex_id: str | None = None
    orcid: str | None = None
    method: AuthorMethod
    confidence: float


class ManuscriptProfile(BaseModel):
    doi: str | None = None
    openalex_id: str | None = None
    title: str | None = None
    publication_date: dt.date | None = None
    venue_id: str | None = None
    field_id: str | None = None
    field_name: str | None = None
    authors: list[ResolvedAuthor] = Field(default_factory=list)


class AuthorMatch(StrEnum):
    OPENALEX_AUTHOR_ID = "openalex_author_id"
    NAME_AND_COAUTHOR = "name_and_coauthor"  # name match, and another manuscript author too
    NAME_ONLY = "name_only"


class AuthorRetraction(BaseModel):
    """A retracted work linked to a manuscript author."""

    author_idx: int
    match: AuthorMatch
    work_doi: str | None = None
    work_openalex_id: str | None = None
    work_title: str | None = None
    retraction_date: dt.date | None = None
    record_id: str | None = None
    matched_name: str | None = None
    coauthors: list[str] = Field(default_factory=list)


class EnrichmentStats(BaseModel):
    api_calls: dict[str, int] = Field(default_factory=dict)
    cache_hits: dict[str, int] = Field(default_factory=dict)
    api_errors: dict[str, int] = Field(default_factory=dict)
    openalex_cost_usd: float = 0.0


class Enrichment(BaseModel):
    manuscript: ManuscriptProfile
    works: list[WorkRecord] = Field(default_factory=list)
    author_retractions: list[AuthorRetraction] = Field(default_factory=list)
    stats: EnrichmentStats = Field(default_factory=EnrichmentStats)

    def work_for(self, ref_idx: int) -> WorkRecord | None:
        return next((w for w in self.works if w.ref_idx == ref_idx), None)
