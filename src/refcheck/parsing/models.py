"""Typed output of the parse stage."""

from pydantic import BaseModel, Field


class PersonName(BaseModel):
    forenames: list[str] = Field(default_factory=list)
    surname: str | None = None

    @property
    def display(self) -> str:
        return " ".join([*self.forenames, self.surname or ""]).strip()


class Affiliation(BaseModel):
    raw: str | None = None
    institution: str | None = None
    department: str | None = None
    country: str | None = None


class ManuscriptAuthor(BaseModel):
    name: PersonName
    orcid: str | None = None
    email_present: bool = False
    affiliations: list[Affiliation] = Field(default_factory=list)


class RawReference(BaseModel):
    """One entry of the reference list, as parsed by GROBID (not yet resolved)."""

    idx: int
    xml_id: str | None = None
    raw_text: str | None = None
    title: str | None = None
    venue: str | None = None
    authors: list[PersonName] = Field(default_factory=list)
    year: int | None = None
    volume: str | None = None
    issue: str | None = None
    first_page: str | None = None
    last_page: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    arxiv_id: str | None = None


class CitationContext(BaseModel):
    """A sentence in the body that cites one or more references."""

    reference_ids: list[str]
    sentence: str
    section: str | None = None
    # The sentence before it in the same section, for context.
    previous: str | None = None
    # `sentence` with each citation wrapped as CITE_OPEN + ref ids + CITE_SEP + text + CITE_CLOSE
    # (refcheck.parsing.contexts), so one citation among several can be pointed out.
    marked: str | None = None


class ParsedManuscript(BaseModel):
    title: str | None = None
    doi: str | None = None
    abstract: str | None = None
    authors: list[ManuscriptAuthor] = Field(default_factory=list)
    references: list[RawReference] = Field(default_factory=list)
    citation_contexts: list[CitationContext] = Field(default_factory=list)
    grobid_version: str | None = None
