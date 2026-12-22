"""The three LLM modules (SPEC section 5, C6): typed input, typed judgment out.

Invalid output is retried once (DSPy's JSON fallback), then reported as `unclear`. Provider
failures, an exhausted quota or budget give status `unavailable`, never an exception, so a
manuscript still gets its rule-based report.
"""

import logging
import re
import unicodedata
from importlib import resources
from typing import Any

import dspy
from dspy.utils.exceptions import AdapterParseError, LMError

from refcheck.llm.engine import module_scope
from refcheck.llm.models import (
    ContextJudgment,
    ContextLabel,
    JudgmentStatus,
    MatchJudgment,
    RelevanceJudgment,
    RelevanceLabel,
)
from refcheck.llm.settings import ModuleConfig
from refcheck.llm.signatures import (
    ClassifyCitationContext,
    JudgeReferenceRelevance,
    PickReferenceMatch,
)
from refcheck.parsing.contexts import CITE_CLOSE, CITE_OPEN

log = logging.getLogger(__name__)

_FIELD_MARKER = re.compile(r"\[\[\s*##|##\s*\]\]")
_TAG_START = re.compile(r"<(?=\s*[/!?A-Za-z])")


def clean_field(text: str | None, limit: int) -> str:
    """Untrusted text for an input field.

    Invisible characters are dropped (they are used to hide instructions) and anything that
    could pass for a field delimiter is defused. The parser's citation marks become <cited>
    tags here, so tags of that kind in the text itself cannot be mistaken for them.
    """
    if not text:
        return ""
    visible = "".join(
        c
        for c in text[:limit]
        if c in f"\n\t{CITE_OPEN}{CITE_CLOSE}"
        or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cn")
    )
    defused = _TAG_START.sub("\u2039", _FIELD_MARKER.sub("", visible)).strip()
    return defused.replace(CITE_OPEN, "<cited>").replace(CITE_CLOSE, "</cited>")


class _Module:
    name: str
    signature: type[dspy.Signature]

    def __init__(self, lm: dspy.LM, config: ModuleConfig, max_field_chars: int) -> None:
        self._lm = lm
        self._config = config
        self._limit = max_field_chars
        self.predict: Any = dspy.Predict(self.signature)
        if config.program:
            path = resources.files("refcheck.llm") / "programs" / config.program
            with resources.as_file(path) as file:
                self.predict.load(str(file))

    def _run(self, **inputs: str) -> tuple[Any, JudgmentStatus]:
        cleaned = {k: clean_field(v, self._limit) for k, v in inputs.items()}
        try:
            with (
                module_scope(self.name, self._config.version),
                # Pinned: DSPy picks a default prompt format per model, which would make
                # prompts, cache keys and eval results depend on the DSPy release.
                dspy.context(adapter=dspy.XMLAdapter()),
            ):
                out = self.predict(lm=self._lm, **cleaned)
        except AdapterParseError:
            return None, JudgmentStatus.INVALID_OUTPUT
        except LMError as exc:
            log.warning("llm module %s unavailable: %s", self.name, type(exc).__name__)
            return None, JudgmentStatus.UNAVAILABLE
        return out, JudgmentStatus.OK


class CitationContextClassifier(_Module):
    name = "citation_context"
    signature = ClassifyCitationContext

    def __call__(
        self, passage: str, cited_work: str, section: str | None = None
    ) -> ContextJudgment:
        out, status = self._run(passage=passage, cited_work=cited_work, section=section or "")
        if out is None:
            return ContextJudgment(status=status)
        return ContextJudgment(label=ContextLabel(out.label), rationale=out.rationale or "")


class ReferenceRelevanceJudge(_Module):
    name = "reference_relevance"
    signature = JudgeReferenceRelevance

    def __call__(
        self,
        manuscript_title: str,
        manuscript_abstract: str | None,
        cited_title: str,
        cited_abstract: str | None,
    ) -> RelevanceJudgment:
        out, status = self._run(
            manuscript_title=manuscript_title,
            manuscript_abstract=manuscript_abstract or "",
            cited_title=cited_title,
            cited_abstract=cited_abstract or "",
        )
        if out is None:
            return RelevanceJudgment(status=status)
        return RelevanceJudgment(label=RelevanceLabel(out.label), rationale=out.rationale or "")


class ReferenceMatchJudge(_Module):
    name = "reference_match"
    signature = PickReferenceMatch

    def __call__(self, reference: str, candidates: list[str]) -> MatchJudgment:
        numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(candidates, 1))
        out, status = self._run(reference=reference, candidates=numbered)
        if out is None:
            return MatchJudgment(status=status)
        if not 0 <= out.choice <= len(candidates):
            return MatchJudgment(status=JudgmentStatus.INVALID_OUTPUT)
        return MatchJudgment(choice=out.choice - 1 if out.choice else None, rationale=out.rationale)
