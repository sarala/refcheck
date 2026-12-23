"""Send one small request to each configured model and print the outcome.

Shows whether the key works, which models it can use and what a refusal says about quota:

    uv run python -m refcheck.llm.smoke [model ...]
"""

import sys

import dspy

from refcheck.cache import MemoryCache
from refcheck.llm.factory import build_llm
from refcheck.llm.settings import load_llm_config


def main() -> None:
    config = load_llm_config()
    failed = False
    for name in sys.argv[1:] or list(config.models):
        llm = build_llm(config, MemoryCache(), name)
        if llm is None:
            raise SystemExit(f"{config.models[name].api_key_env} is not set")
        judgment = llm.citation_context(
            passage="The 1998 study \ue000[4]\ue002 was retracted by the journal in 2010.",
            cited_work="An example study. 1998",
            section="Introduction",
        )
        call = llm.drain_calls()[-1]
        print(f"{name}: {judgment.status} label={judgment.label} {call.model_dump()}")
        if call.error:
            failed = True
            try:
                llm.lm.copy(num_retries=0)("Say OK")
            except dspy.LMError as exc:
                print(f"  {str(exc)[:600]}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
