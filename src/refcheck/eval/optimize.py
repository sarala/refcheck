"""Optimize the CitationContextClassifier prompt with DSPy's GEPA on the labelled dev split.

GEPA rewrites the instructions from feedback on wrong answers. The test split is never read.
The result is a DSPy program file; it takes effect once config/llm.toml names it.

    uv run python -m refcheck.eval.optimize --llm gemini-3.5-flash-lite --max-calls 300
"""

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import dspy

from refcheck.cache import SqliteCache
from refcheck.eval.datasets import DATASETS_DIR, Split
from refcheck.eval.llm_eval import (
    EVAL_MAX_CALLS,
    ContextCase,
    ContextGold,
    decision,
    load_contexts,
    load_labels,
)
from refcheck.llm.engine import module_scope
from refcheck.llm.factory import build_llm
from refcheck.llm.models import ContextLabel
from refcheck.llm.modules import clean_field
from refcheck.llm.settings import load_llm_config

log = logging.getLogger(__name__)

PROGRAMS_DIR = Path("src/refcheck/llm/programs")
REFLECTION_MODEL = "gemini-3.8-flash"
# Every third dev case is held out to choose between candidate prompts.
VALIDATION_EVERY = 3


def score_label(gold: str, predicted: str) -> tuple[float, str]:
    """Score and written feedback on the severity decision, the part that has a gold label."""
    right = decision(ContextLabel(predicted)) == gold
    if right:
        return 1.0, f"Correct: {predicted} leads to the right decision."
    if gold == ContextGold.CRITICAL:
        return 0.0, (
            f"Wrong: {predicted}. The authors show that they know the cited work has a problem:"
            " they say it was retracted or discredited, doubt it, or disagree with it."
            " Use discusses_retraction or contrasts_or_critiques."
        )
    return 0.0, (
        f"Wrong: {predicted}. The authors cite, use or build on the work as if it were sound."
        " Reporting mixed results from several works is not criticism of this one."
        " Use supports_claim, background or methods_or_data."
    )


def metric(gold: Any, pred: Any, trace: Any = None, name: Any = None, step: Any = None) -> Any:
    predicted = getattr(pred, "label", ContextLabel.UNCLEAR.value)
    score, feedback = score_label(gold.decision, predicted)
    return dspy.Prediction(score=score, feedback=feedback)


def to_example(case: ContextCase, gold: ContextGold, limit: int) -> Any:
    return dspy.Example(
        cited_work=clean_field(case.cited_work, limit),
        section=clean_field(case.section, limit),
        passage=clean_field(case.passage, limit),
        decision=gold.value,
    ).with_inputs("cited_work", "section", "passage")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm", default=None)
    parser.add_argument("--reflection-llm", default=REFLECTION_MODEL)
    parser.add_argument("--max-calls", type=int, default=300, help="GEPA metric calls")
    parser.add_argument("--cache", default="eval/cache/api.sqlite")
    parser.add_argument("--datasets-dir", type=Path, default=DATASETS_DIR)
    parser.add_argument("--out", type=Path, default=PROGRAMS_DIR / "citation_context.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    config = load_llm_config()
    cache = SqliteCache(args.cache, frozen=True)
    llm = build_llm(config, cache, args.llm, max_calls=EVAL_MAX_CALLS)
    reflection = build_llm(config, cache, args.reflection_llm, max_calls=EVAL_MAX_CALLS)
    if llm is None or reflection is None:
        raise SystemExit("the optimizer needs the provider key in the environment")

    labels = load_labels(args.datasets_dir)
    cases = [
        c
        for c in load_contexts(args.datasets_dir)
        if c.split == Split.DEV and labels.get(c.case_id, ContextGold.UNCLEAR) != "unclear"
    ]
    limit = config.limits.max_field_chars
    examples = [to_example(c, labels[c.case_id], limit) for c in cases]
    train = [e for i, e in enumerate(examples) if i % VALIDATION_EVERY]
    held_out = examples[::VALIDATION_EVERY]
    log.info("%s training and %s validation cases", len(train), len(held_out))

    optimizer = dspy.GEPA(
        metric=metric,
        max_metric_calls=args.max_calls,
        reflection_lm=reflection.lm.copy(max_tokens=8192),
        num_threads=1,
        seed=0,
    )
    version = config.modules.citation_context.version
    with (
        module_scope("citation_context_optimizer", version),
        dspy.context(lm=llm.lm, adapter=dspy.XMLAdapter()),
    ):
        best = optimizer.compile(llm.citation_context.predict, trainset=train, valset=held_out)
    if llm.engine.exhausted or reflection.engine.exhausted:
        # Unanswered cases score zero, which would favour the wrong prompt. Answers so far are
        # cached, so a later run continues from here.
        raise SystemExit("rate limit or daily quota reached: no program written, run again later")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    best.save(str(args.out))
    calls = llm.drain_calls() + reflection.drain_calls()
    print(f"program: {args.out}")
    print(
        f"optimizer calls: {len(calls)}, cost at paid price ${sum(c.cost_usd for c in calls):.4f}"
    )
    print(json.dumps(json.loads(args.out.read_text()), indent=1))


if __name__ == "__main__":
    main()
