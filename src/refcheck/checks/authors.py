"""Author matching shared by C3 and C4: is a cited work's author a manuscript author?"""

from dataclasses import dataclass

from refcheck.enrichment.models import ManuscriptProfile, WorkRecord
from refcheck.enrichment.names import initial_key, split_display_name
from refcheck.parsing.models import RawReference


@dataclass(frozen=True)
class RefAuthor:
    """One author of a cited work: an OpenAlex id when known, else a name key."""

    key: str
    by_id: bool
    name: str


def ref_authors(ref: RawReference, work: WorkRecord | None) -> list[RefAuthor]:
    if work and work.authors:
        out = []
        for wa in work.authors:
            if wa.openalex_id:
                out.append(RefAuthor(f"id:{wa.openalex_id}", True, wa.name))
            elif key := initial_key(*split_display_name(wa.name)):
                out.append(RefAuthor(f"name:{key}", False, wa.name))
        return out
    out = []
    for name in ref.authors:
        key = initial_key(" ".join(name.forenames) or None, name.surname)
        if key:
            out.append(RefAuthor(f"name:{key}", False, name.display))
    return out


class ManuscriptAuthors:
    def __init__(self, profile: ManuscriptProfile) -> None:
        self.ids = {a.openalex_id: a.idx for a in profile.authors if a.openalex_id}
        self.names = {
            k: a.idx for a in profile.authors if (k := initial_key(a.forename, a.surname))
        }
        # Manuscript authors without an OpenAlex id can only be matched by name.
        self.name_only = {
            k: a.idx
            for a in profile.authors
            if not a.openalex_id and (k := initial_key(a.forename, a.surname))
        }

    def match(self, author: RefAuthor, work_has_ids: bool) -> int | None:
        """Index of the manuscript author `author` is, or None."""
        if author.by_id:
            idx = self.ids.get(author.key.removeprefix("id:"))
            if idx is not None:
                return idx
        name = author.key.removeprefix("name:") if not author.by_id else None
        if name is None:
            name = initial_key(*split_display_name(author.name))
        if name is None:
            return None
        # When both sides have OpenAlex ids, a name match alone is not trusted.
        pool = self.name_only if work_has_ids and author.by_id else self.names
        return pool.get(name)
