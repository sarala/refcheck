"""Resolver clients and linker against recorded Crossref, OpenAlex and doi.org responses.

Re-record (needs network) with:
VCR_RECORD_MODE=all uv run pytest tests/unit/resolvers/test_live_apis.py
"""

import asyncio

import pytest

from refcheck.cache import MemoryCache
from refcheck.resolvers.factory import HttpResolverFactory
from refcheck.resolvers.models import MatchStatus, Method, ResolvedReference
from refcheck.resolvers.settings import ResolutionConfig
from tests.unit.resolvers import refs
from tests.unit.resolvers.conftest import recorder


@pytest.fixture(scope="module")
def resolved(fast_config: ResolutionConfig) -> dict[int, ResolvedReference]:
    async def run() -> list[ResolvedReference]:
        factory = HttpResolverFactory(fast_config, MemoryCache(), None, None)
        async with factory.open() as linker:
            results, _ = await linker.resolve_all(refs.ALL)
        return results

    with recorder().use_cassette("resolve_pone_0217918.yaml"):
        return {r.idx: r for r in asyncio.run(run())}


def test_correct_doi_is_verified(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.DOI_OK.idx]
    assert (r.status, r.method, r.doi) == (
        MatchStatus.MATCHED,
        Method.DOI,
        "10.1371/journal.pone.0170056",
    )
    assert r.openalex_id is not None and r.openalex_id.startswith("W")
    assert r.confidence > 0.95


def test_search_handles_abbreviated_venue(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.SEARCH_ABBREV.idx]
    assert (r.status, r.method, r.doi) == (
        MatchStatus.MATCHED,
        Method.SEARCH,
        "10.1136/jme.2010.040964",
    )


def test_wrong_doi_is_rejected_then_found_by_search(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.WRONG_DOI.idx]
    assert r.status == MatchStatus.MATCHED
    assert r.doi == "10.1073/pnas.1212247109"
    assert any("metadata disagrees" in step for step in r.decision_path)
    # The erratum for the same paper is a candidate but scores clearly lower.
    correction = next(c for c in r.candidates if c.candidate.doi == "10.1073/pnas.1220649110")
    assert correction.score < 0.8


def test_pmid_lookup(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.PMID_OK.idx]
    assert (r.status, r.method, r.doi) == (MatchStatus.MATCHED, Method.PMID, "10.1038/35042753")


def test_grey_literature_is_not_matched(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.GREY.idx]
    assert r.status != MatchStatus.MATCHED
    assert r.doi is None


def test_raw_text_only_reference(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.RAW_ONLY.idx]
    assert (r.status, r.doi) == (MatchStatus.MATCHED, "10.2214/ajr.15.15163")


def test_unregistered_doi_and_title_typo(resolved: dict[int, ResolvedReference]) -> None:
    r = resolved[refs.BAD_DOI_TYPO.idx]
    assert (r.status, r.doi) == (MatchStatus.MATCHED, "10.1148/radiol.11101500")
    assert r.decision_path[:2] == ["doi: identifier not found", "doi.org: not registered"]
    assert r.doi_registered is False


def test_every_candidate_is_explained(resolved: dict[int, ResolvedReference]) -> None:
    for r in resolved.values():
        assert r.decision_path
        assert all(c.features.title is not None or c.score == 0 for c in r.candidates)


def test_usage_is_counted(fast_config: ResolutionConfig) -> None:
    async def run() -> dict[str, int]:
        factory = HttpResolverFactory(fast_config, MemoryCache(), None, None)
        async with factory.open() as linker:
            _, stats = await linker.resolve_all([refs.PMID_OK])
        return stats.api_calls

    with recorder().use_cassette("resolve_pone_0217918.yaml", allow_playback_repeats=True):
        calls = asyncio.run(run())
    assert calls == {"openalex.lookup": 1}
