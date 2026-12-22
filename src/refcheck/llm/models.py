"""Typed results of the LLM modules."""

from enum import StrEnum

from pydantic import BaseModel


class ContextLabel(StrEnum):
    SUPPORTS_CLAIM = "supports_claim"
    BACKGROUND = "background"
    CONTRASTS_OR_CRITIQUES = "contrasts_or_critiques"
    DISCUSSES_RETRACTION = "discusses_retraction"
    METHODS_OR_DATA = "methods_or_data"
    UNCLEAR = "unclear"


class RelevanceLabel(StrEnum):
    RELEVANT = "relevant"
    TANGENTIAL = "tangential"
    UNRELATED = "unrelated"
    UNCLEAR = "unclear"


class JudgmentStatus(StrEnum):
    OK = "ok"
    INVALID_OUTPUT = "invalid_output"  # unusable answer twice; the label is `unclear`
    UNAVAILABLE = "unavailable"  # quota, budget or provider failure; nothing was judged


class ContextJudgment(BaseModel):
    label: ContextLabel = ContextLabel.UNCLEAR
    rationale: str = ""
    status: JudgmentStatus = JudgmentStatus.OK


class RelevanceJudgment(BaseModel):
    label: RelevanceLabel = RelevanceLabel.UNCLEAR
    rationale: str = ""
    status: JudgmentStatus = JudgmentStatus.OK


class MatchJudgment(BaseModel):
    # Position in the candidate list, or None when no candidate is the cited work.
    choice: int | None = None
    rationale: str = ""
    status: JudgmentStatus = JudgmentStatus.OK
