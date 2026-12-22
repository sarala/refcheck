"""C4: citation concentration on one journal, one author, or one connected author group."""

from collections import Counter

from refcheck.checks.authors import ManuscriptAuthors, RefAuthor, ref_authors
from refcheck.checks.models import CheckInput, CheckResult, Evidence, Flag, Severity, doi_url
from refcheck.checks.settings import C4Config
from refcheck.enrichment.models import WorkRecord
from refcheck.resolvers.normalize import fold

# Works with more authors than this are left out of author grouping (consortium papers
# would connect everything).
MAX_GROUP_AUTHORS = 20


def _venue_key(work: WorkRecord | None, raw_venue: str | None) -> tuple[str, str] | None:
    if work and work.venue_id:
        return f"id:{work.venue_id}", work.venue_name or work.venue_id
    if work and work.venue_name:
        return f"name:{fold(work.venue_name)}", work.venue_name
    if raw_venue and fold(raw_venue):
        return f"name:{fold(raw_venue)}", raw_venue
    return None


def _topic_overlap(
    idxs: list[int], works: dict[int, WorkRecord], field_id: str | None
) -> float | None:
    """Share of `idxs` in the manuscript's field; None if not enough is known."""
    fields = [works[i].field_id for i in idxs if i in works and works[i].field_id]
    if not field_id or len(fields) < 3:
        return None
    return sum(1 for f in fields if f == field_id) / len(fields)


class _Groups:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, x: int) -> int:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        self.parent[self.find(a)] = self.find(b)


def check_concentration(inp: CheckInput, cfg: C4Config) -> CheckResult:
    ms = ManuscriptAuthors(inp.enrichment.manuscript)
    ms_field = inp.enrichment.manuscript.field_id
    ms_venue = inp.enrichment.manuscript.venue_id
    works = {w.ref_idx: w for w in inp.enrichment.works}
    flags: list[Flag] = []
    metrics: dict[str, float | int | None] = {}

    def make_flag(
        code: str, what: str, idxs: list[int], considered: int, base: Severity, extra: str = ""
    ) -> Flag:
        share = len(idxs) / considered
        overlap = _topic_overlap(idxs, works, ms_field)
        off_topic = overlap is not None and overlap < cfg.min_topic_overlap
        severity = base.raised() if off_topic else base
        topic = (
            "Topical overlap with the manuscript's field is unknown."
            if overlap is None
            else f"{overlap:.0%} of these works are in the manuscript's field"
            + (" (off-topic)." if off_topic else ".")
        )
        evidence = []
        for i in idxs[:25]:
            work = works.get(i)
            url = doi_url(work.doi) if work and work.doi else None
            evidence.append(Evidence(label=f"Reference {i + 1}", url=url))
        return Flag(
            check_id="C4",
            code=code,
            severity=severity,
            confidence=0.9 if code != "author_group_concentration" else 0.7,
            summary=f"{len(idxs)} of {considered} references ({share:.0%}) {what}.",
            explanation=f"{extra}{topic}".strip(),
            evidence=evidence,
            details={
                "share": round(share, 4),
                "topic_overlap": overlap,
                "off_topic": off_topic,
                "reference_idxs": idxs,
            },
        )

    # Journal.
    venues: dict[str, list[int]] = {}
    names: dict[str, str] = {}
    for ref in inp.references:
        venue = _venue_key(works.get(ref.idx), ref.venue)
        if venue:
            venues.setdefault(venue[0], []).append(ref.idx)
            names[venue[0]] = venue[1]
    considered = sum(len(v) for v in venues.values())
    if venues:
        top_key, top = max(venues.items(), key=lambda kv: len(kv[1]))
        share = len(top) / considered
        metrics |= {"journal_max_share": round(share, 4), "journal_considered": considered}
        if (
            considered >= cfg.min_references
            and len(top) >= cfg.journal_min_count
            and share >= cfg.journal_share
        ):
            own = " This is the manuscript's own journal." if top_key == f"id:{ms_venue}" else ""
            flags.append(
                make_flag(
                    "journal_concentration",
                    f"cite the same journal, {names[top_key]}",
                    top,
                    considered,
                    Severity.REVIEW,
                    f"Threshold {cfg.journal_share:.0%}.{own} ",
                )
            )
    else:
        metrics |= {"journal_max_share": None, "journal_considered": 0}

    # Single author and connected group (manuscript authors excluded).
    by_ref: dict[int, list[RefAuthor]] = {}
    for ref in inp.references:
        authors = ref_authors(ref, works.get(ref.idx))
        if not authors:
            continue
        has_ids = any(a.by_id for a in authors)
        by_ref[ref.idx] = [a for a in authors if ms.match(a, has_ids) is None]
    considered = len(by_ref)
    counts: Counter[str] = Counter()
    display: dict[str, str] = {}
    for authors in by_ref.values():
        for a in {a.key: a for a in authors}.values():
            counts[a.key] += 1
            display[a.key] = a.name
    if counts:
        key, count = counts.most_common(1)[0]
        share = count / considered
        metrics |= {"author_max_share": round(share, 4), "author_considered": considered}
        if (
            considered >= cfg.min_references
            and count >= cfg.author_min_count
            and share >= cfg.author_share
        ):
            idxs = [i for i, authors in by_ref.items() if any(a.key == key for a in authors)]
            flags.append(
                make_flag(
                    "author_concentration",
                    f"include the same author, {display[key]}, who is not a manuscript author",
                    idxs,
                    considered,
                    Severity.REVIEW,
                    f"Threshold {cfg.author_share:.0%}. ",
                )
            )
    else:
        metrics |= {"author_max_share": None, "author_considered": considered}

    groups = _Groups()
    first_ref: dict[str, int] = {}
    grouped = [i for i, a in by_ref.items() if a and len(a) <= MAX_GROUP_AUTHORS]
    for i in grouped:
        groups.find(i)
        for a in by_ref[i]:
            if not a.by_id:
                continue
            if a.key in first_ref:
                groups.union(i, first_ref[a.key])
            else:
                first_ref[a.key] = i
    components: dict[int, list[int]] = {}
    for i in grouped:
        components.setdefault(groups.find(i), []).append(i)
    largest = max(components.values(), key=len, default=[])
    group_share = len(largest) / considered if considered else None
    metrics["author_group_max_share"] = round(group_share, 4) if group_share is not None else None
    if (
        group_share is not None
        and considered >= cfg.min_references
        and len(largest) >= cfg.group_min_count
        and group_share >= cfg.group_share
    ):
        flags.append(
            make_flag(
                "author_group_concentration",
                "come from one connected group of co-authors outside the manuscript's authors",
                sorted(largest),
                considered,
                Severity.INFO,
                f"Threshold {cfg.group_share:.0%}. Works are connected when they share an author. ",
            )
        )
    return CheckResult(flags=flags, metrics=metrics)
