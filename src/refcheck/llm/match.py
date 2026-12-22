"""Adapter from ReferenceMatchJudge to the linker's adjudication step (SPEC section 6)."""

import asyncio

from refcheck.llm.factory import LLMClient
from refcheck.llm.models import JudgmentStatus
from refcheck.parsing.models import RawReference
from refcheck.resolvers.models import Adjudication, Candidate


def _describe_reference(ref: RawReference) -> str:
    fields = {
        "title": ref.title,
        "authors": ", ".join(a.display for a in ref.authors[:6]),
        "venue": ref.venue,
        "year": ref.year,
        "volume": ref.volume,
        "first page": ref.first_page,
    }
    parsed = "; ".join(f"{k}: {v}" for k, v in fields.items() if v)
    return f"As printed: {ref.raw_text}\nParsed fields: {parsed}" if ref.raw_text else parsed


def _describe_candidate(cand: Candidate) -> str:
    fields = {
        "title": cand.title,
        "authors": ", ".join(cand.author_surnames[:6]),
        "venue": " / ".join(cand.venues[:2]),
        "year": cand.year,
        "volume": cand.volume,
        "first page": cand.first_page,
        "type": cand.work_type,
    }
    return "; ".join(f"{k}: {v}" for k, v in fields.items() if v)


class LLMAdjudicator:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    @property
    def max_candidates(self) -> int:
        return self._llm.config.review.match_candidates

    async def pick(self, ref: RawReference, candidates: list[Candidate]) -> Adjudication:
        judgment = await asyncio.to_thread(
            self._llm.reference_match,
            _describe_reference(ref),
            [_describe_candidate(c) for c in candidates],
        )
        return Adjudication(
            available=judgment.status == JudgmentStatus.OK,
            choice=judgment.choice,
            rationale=judgment.rationale,
        )
