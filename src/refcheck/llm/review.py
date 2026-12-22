"""Stage 6: LLM review of rule-based flags (SPEC section 5, C6).

- C1 flags: how is the retracted or questioned work cited? When every passage discusses the
  retraction or criticizes the work, `high` becomes `review`. The flag is never removed,
  because the passage is untrusted input.
- C4 flags: are the concentrated references on the manuscript's topic?

Judgments are added to the flag. Failures leave the flag as the rules made it.
"""

from collections import Counter
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, Field

from refcheck.checks.models import CheckInput, CheckResult, Flag, Severity, clean_title
from refcheck.enrichment.models import WorkRecord
from refcheck.llm.factory import LLMClient
from refcheck.llm.models import ContextLabel, JudgmentStatus, RelevanceLabel
from refcheck.parsing.contexts import contexts_for, passage
from refcheck.parsing.models import ParsedManuscript, RawReference

AbstractLookup = Callable[[list[str]], Awaitable[dict[str, str]]]

_REVIEWED_C1 = ("retracted_reference", "expression_of_concern")
_CRITICAL = (ContextLabel.DISCUSSES_RETRACTION, ContextLabel.CONTRASTS_OR_CRITIQUES)
_CONTEXT_TEXT = {
    ContextLabel.SUPPORTS_CLAIM: "as support for a claim",
    ContextLabel.BACKGROUND: "as background",
    ContextLabel.CONTRASTS_OR_CRITIQUES: "to contrast or criticize",
    ContextLabel.DISCUSSES_RETRACTION: "to discuss its retraction",
    ContextLabel.METHODS_OR_DATA: "for methods or data",
    ContextLabel.UNCLEAR: "in an unclear way",
}


class ReviewResult(BaseModel):
    flags: list[Flag]
    model: str | None = None
    config_version: str | None = None
    # Judgments made, by module and status, e.g. "citation_context.ok".
    judgments: dict[str, int] = Field(default_factory=dict)


def describe_work(ref: RawReference, work: WorkRecord | None) -> str:
    title = (work.title if work else None) or ref.title or ref.raw_text or "unknown title"
    if work and work.authors:
        names = [a.name for a in work.authors[:3]]
    else:
        names = [a.display for a in ref.authors[:3]]
    year = (work.year if work else None) or ref.year
    parts = [clean_title(title, 300), ", ".join(n for n in names if n), str(year or "")]
    return ". ".join(p for p in parts if p)


def _review_context(
    flag: Flag, manuscript: ParsedManuscript, inp: CheckInput, llm: LLMClient, seen: Counter[str]
) -> Flag:
    ref = next((r for r in inp.references if r.idx == flag.reference_idx), None)
    if ref is None:
        return flag
    contexts = contexts_for(manuscript, ref)
    if not contexts:
        return flag.model_copy(
            update={
                "explanation": f"{flag.explanation} No citing passage was found in the text.",
                "details": {**flag.details, "citation_contexts": []},
            }
        )
    judged = []
    for context in contexts[: llm.config.review.max_contexts_per_reference]:
        judgment = llm.citation_context(
            passage=passage(context, ref.xml_id or ""),
            cited_work=describe_work(ref, inp.enrichment.work_for(ref.idx)),
            section=context.section,
        )
        seen[f"citation_context.{judgment.status}"] += 1
        if judgment.status != JudgmentStatus.UNAVAILABLE:
            judged.append((context, judgment))
    if not judged:
        return flag

    labels = [j.label for _, j in judged]
    # Every passage must have been read: an unread one could rely on the work.
    lowered = (
        flag.severity == Severity.HIGH
        and len(judged) == len(contexts)
        and all(label in _CRITICAL for label in labels)
    )
    counts = Counter(labels)
    uses = ", ".join(f"{_CONTEXT_TEXT[k]} ({n})" for k, n in counts.most_common())
    note = f"LLM reading of {len(judged)} of {len(contexts)} citing passages: cited {uses}."
    if lowered:
        note += " Severity lowered from high to review."
    return flag.model_copy(
        update={
            "severity": Severity.REVIEW if lowered else flag.severity,
            "explanation": f"{flag.explanation} {note}",
            "details": {
                **flag.details,
                "severity_before_llm": flag.severity.value,
                "citation_contexts": [
                    {
                        "sentence": c.sentence,
                        "section": c.section,
                        "label": j.label.value,
                        "rationale": j.rationale,
                    }
                    for c, j in judged
                ],
            },
        }
    )


async def _review_relevance(
    flag: Flag,
    manuscript: ParsedManuscript,
    inp: CheckInput,
    llm: LLMClient,
    abstracts: AbstractLookup,
    seen: Counter[str],
) -> Flag:
    title = manuscript.title or inp.enrichment.manuscript.title
    works = [
        w
        for i in flag.details.get("reference_idxs", [])
        if (w := inp.enrichment.work_for(i)) is not None and w.title
    ][: llm.config.review.max_relevance_per_flag]
    if not title or not works:
        return flag
    texts = await abstracts([w.openalex_id for w in works if w.openalex_id])
    judged = []
    for work in works:
        judgment = llm.reference_relevance(
            manuscript_title=title,
            manuscript_abstract=manuscript.abstract,
            cited_title=work.title or "",
            cited_abstract=texts.get(work.openalex_id or ""),
        )
        seen[f"reference_relevance.{judgment.status}"] += 1
        if judgment.status == JudgmentStatus.OK:
            judged.append((work, judgment))
    if not judged:
        return flag
    counts = Counter(j.label for _, j in judged)
    unrelated = counts[RelevanceLabel.UNRELATED] / len(judged)
    note = (
        f"LLM relevance of {len(judged)} of these references to the manuscript: "
        + ", ".join(f"{counts[k]} {k.value}" for k in RelevanceLabel if counts[k])
        + "."
    )
    return flag.model_copy(
        update={
            "explanation": f"{flag.explanation} {note}",
            "details": {
                **flag.details,
                "mostly_unrelated": unrelated >= llm.config.review.unrelated_share,
                "relevance": [
                    {
                        "reference_idx": w.ref_idx,
                        "label": j.label.value,
                        "rationale": j.rationale,
                    }
                    for w, j in judged
                ],
            },
        }
    )


async def review_flags(
    manuscript: ParsedManuscript,
    inp: CheckInput,
    result: CheckResult,
    llm: LLMClient | None,
    abstracts: AbstractLookup,
) -> ReviewResult:
    if llm is None:
        return ReviewResult(flags=result.flags)
    seen: Counter[str] = Counter()
    flags = []
    for flag in result.flags:
        if flag.check_id == "C1" and flag.code in _REVIEWED_C1:
            flag = _review_context(flag, manuscript, inp, llm, seen)
        elif flag.check_id == "C4":
            flag = await _review_relevance(flag, manuscript, inp, llm, abstracts, seen)
        flags.append(flag)
    flags.sort(key=lambda f: (-f.severity.rank, f.check_id, f.reference_idx or 0))
    return ReviewResult(
        flags=flags,
        model=llm.model_name,
        config_version=llm.config.version,
        judgments=dict(sorted(seen.items())),
    )
