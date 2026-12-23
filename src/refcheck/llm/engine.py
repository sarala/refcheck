"""DSPy engine that adds caching, throttling, a call budget and usage records.

DSPy modules call this through `dspy.LM(engine=...)`. The provider call itself is DSPy's
native engine, so switching provider is a config change. Prompts and completions are never
logged: they contain manuscript text.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
from typing import Any, Protocol

from dspy import lm15
from dspy.lm15 import Message, Request, Response, TextPart, Usage
from pydantic import BaseModel

from refcheck.cache import Cache
from refcheck.llm.settings import ModelConfig, RequestConfig
from refcheck.observability import span

log = logging.getLogger(__name__)

_module: ContextVar[tuple[str, str]] = ContextVar("llm_module", default=("unknown", "0"))


@contextmanager
def module_scope(name: str, version: str) -> Iterator[None]:
    """Attribute the LLM calls made inside the block to a module, for cache keys and records."""
    token = _module.set((name, version))
    try:
        yield
    finally:
        _module.reset(token)


class LLMCall(BaseModel):
    """One request to a model (or its cached answer). Holds no prompt or completion text."""

    module: str
    module_version: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    # At the paid price. For a cache hit: what the call cost when it was made.
    cost_usd: float = 0.0
    latency_ms: int = 0
    cache_hit: bool = False
    error: str | None = None


class CompletionEngine(Protocol):
    def complete(self, request: Request) -> Response: ...


class LLMUnavailable(lm15.BillingError):
    """Budget or free-tier quota used up. Not retried by DSPy."""


class Throttle:
    """Spaces call starts at least 60/rpm seconds apart, across threads."""

    def __init__(self, rpm: float) -> None:
        self._interval = 60.0 / rpm
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self._interval
        if delay > 0:
            time.sleep(delay)


class MeteredEngine:
    def __init__(
        self,
        inner: CompletionEngine,
        model_name: str,
        model: ModelConfig,
        request: RequestConfig,
        cache: Cache,
        max_calls: int | None = None,
        throttle: Throttle | None = None,
    ) -> None:
        self._inner = inner
        self._name = model_name
        self._model = model
        self._cfg = request
        self._cache = cache
        self._max_calls = max_calls
        self._throttle = throttle or Throttle(model.rpm)
        self._lock = threading.Lock()
        self._network_calls = 0
        self._rate_limited = 0
        self.calls: list[LLMCall] = []

    @property
    def exhausted(self) -> bool:
        return self._rate_limited >= self._cfg.max_consecutive_rate_limits

    def drain(self) -> list[LLMCall]:
        """Return the calls recorded since the last drain."""
        with self._lock:
            calls, self.calls = self.calls, []
        return calls

    def complete(self, request: Request) -> Response:
        module, version = _module.get()
        key = self._key(request, module, version)
        start = time.monotonic()
        cached = self._cache.get(key)
        if cached is not None:
            response = _load(json.loads(cached))
            self._record(module, version, response, start, cache_hit=True)
            return response

        self._claim()
        self._throttle.wait()
        start = time.monotonic()
        try:
            with span(f"llm.{module}", model=self._name):
                response = self._inner.complete(request)
        except lm15.LM15Error as exc:
            with self._lock:
                limited = isinstance(exc, lm15.RateLimitError)
                self._rate_limited = self._rate_limited + 1 if limited else 0
            self._record(module, version, None, start, error=type(exc).__name__)
            if self.exhausted:
                raise LLMUnavailable("LLM rate limit or daily quota reached") from exc
            raise
        with self._lock:
            self._rate_limited = 0
        # A truncated answer is a failure to retry, not something to keep.
        if response.finish_reason == "stop":
            self._cache.set(key, json.dumps(_dump(response)), self._cfg.cache_ttl_seconds)
        self._record(module, version, response, start)
        return response

    def _claim(self) -> None:
        with self._lock:
            if self.exhausted:
                raise LLMUnavailable("LLM rate limit or daily quota reached")
            if self._max_calls is not None and self._network_calls >= self._max_calls:
                raise LLMUnavailable("LLM call budget for this job is used up")
            self._network_calls += 1

    def _key(self, request: Request, module: str, version: str) -> str:
        body = json.dumps(asdict(request), sort_keys=True, default=str)
        digest = hashlib.sha256(body.encode()).hexdigest()
        return f"refcheck:llm:{module}:{version}:{self._name}:{digest}"

    def _record(
        self,
        module: str,
        version: str,
        response: Response | None,
        start: float,
        cache_hit: bool = False,
        error: str | None = None,
    ) -> None:
        usage = response.usage if response else None
        tokens_in = (usage.input_tokens or 0) if usage else 0
        tokens_out = (usage.output_tokens or 0) if usage else 0
        call = LLMCall(
            module=module,
            module_version=version,
            model=self._name,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            cost_usd=round(self._model.cost_usd(tokens_in, tokens_out), 8),
            latency_ms=round((time.monotonic() - start) * 1000),
            cache_hit=cache_hit,
            error=error,
        )
        with self._lock:
            self.calls.append(call)
        log.info("llm call", extra={"llm": call.model_dump(exclude_none=True)})


def _dump(response: Response) -> dict[str, Any]:
    """Text, model and token counts: all the modules need from a cached answer."""
    text = "".join(p.text for p in response.message.parts if isinstance(p, TextPart))
    return {
        "model": response.model,
        "text": text,
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
    }


def _load(data: dict[str, Any]) -> Response:
    return Response(
        id=None,
        model=data["model"],
        message=Message.assistant([TextPart(data["text"])]),
        finish_reason="stop",
        usage=Usage(input_tokens=data["input_tokens"], output_tokens=data["output_tokens"]),
    )
