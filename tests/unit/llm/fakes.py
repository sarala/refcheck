"""Stands in for the provider: scripted answers, no network."""

from collections.abc import Callable

from dspy.lm15 import LM15Error, Message, Request, Response, TextPart, Usage

from refcheck.cache import Cache, MemoryCache
from refcheck.llm.factory import LLMClient, build_llm
from refcheck.llm.settings import load_llm_config

Answer = str | LM15Error


def xml(**fields: object) -> str:
    return "\n\n".join(f"<{k}>\n{v}\n</{k}>" for k, v in fields.items())


def prompt_text(request: Request) -> str:
    return "".join(p.text for m in request.messages for p in m.parts if isinstance(p, TextPart))


class FakeProvider:
    def __init__(self, answer: Answer | Callable[[Request], Answer]) -> None:
        self._answer = answer
        self.requests: list[Request] = []

    def complete(self, request: Request) -> Response:
        self.requests.append(request)
        answer = self._answer(request) if callable(self._answer) else self._answer
        if isinstance(answer, LM15Error):
            raise answer
        return Response(
            id=None,
            model="fake",
            message=Message.assistant([TextPart(answer)]),
            finish_reason="stop",
            usage=Usage(input_tokens=1000, output_tokens=100),
        )


def fake_llm(
    provider: FakeProvider, cache: Cache | None = None, max_calls: int | None = None
) -> LLMClient:
    config = load_llm_config("config").model_copy(deep=True)
    config.request.retries = 0
    llm = build_llm(
        config,
        cache or MemoryCache(),
        model_name="gemini-3.5-flash-lite",
        max_calls=max_calls,
        inner=provider,
    )
    assert llm is not None
    return llm
