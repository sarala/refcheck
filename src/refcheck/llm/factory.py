"""Builds the LLM modules for one job, or None when no provider key is configured."""

import os

import dspy
from dspy.clients.engines.lm15_engine import LM15Engine, timeouts_for
from dspy.lm15 import RouterConfig

from refcheck.cache import Cache
from refcheck.llm.engine import CompletionEngine, LLMCall, MeteredEngine, Throttle
from refcheck.llm.modules import (
    CitationContextClassifier,
    ReferenceMatchJudge,
    ReferenceRelevanceJudge,
)
from refcheck.llm.settings import LLMConfig

# One throttle per model and process: jobs share the provider's rate limit.
_throttles: dict[str, Throttle] = {}


class LLMClient:
    """The three modules on one model, sharing an engine, a call budget and usage records."""

    def __init__(self, config: LLMConfig, model_name: str, engine: MeteredEngine) -> None:
        self.config = config
        self.model_name = model_name
        self.engine = engine
        model = config.models[model_name]
        options = {"reasoning_effort": model.reasoning_effort} if model.reasoning_effort else {}
        self.lm = dspy.LM(
            model.id,
            engine=engine,
            max_tokens=config.request.max_output_tokens,
            num_retries=config.request.retries,
            cache=False,  # MeteredEngine caches, keyed by module version
            **options,
        )
        limit = config.limits.max_field_chars
        modules = config.modules
        self.citation_context = CitationContextClassifier(self.lm, modules.citation_context, limit)
        self.reference_relevance = ReferenceRelevanceJudge(
            self.lm, modules.reference_relevance, limit
        )
        self.reference_match = ReferenceMatchJudge(self.lm, modules.reference_match, limit)

    def drain_calls(self) -> list[LLMCall]:
        return self.engine.drain()


def build_llm(
    config: LLMConfig,
    cache: Cache,
    model_name: str | None = None,
    max_calls: int | None = None,
    inner: CompletionEngine | None = None,
) -> LLMClient | None:
    """`max_calls` defaults to the per-job limit. `inner` replaces the provider in tests."""
    name = model_name or os.environ.get("LLM_MODEL") or config.default_model
    model = config.models[name]
    throttle = _throttles.setdefault(name, Throttle(model.rpm))
    if inner is None:
        key = os.environ.get(model.api_key_env)
        if not key:
            return None
        provider = model.id.split("/", 1)[0]
        inner = LM15Engine(
            RouterConfig(
                env={},
                api_keys={provider: key},
                timeouts=timeouts_for(config.request.timeout_seconds),
            ),
            model_type="auto",
        )
    else:
        throttle = Throttle(60_000)
    engine = MeteredEngine(
        inner,
        name,
        model,
        config.request,
        cache,
        max_calls=config.limits.max_calls_per_job if max_calls is None else max_calls,
        throttle=throttle,
    )
    return LLMClient(config, name, engine)
