"""End to end on a real open access paper that cites a retracted article, from recorded
Crossref and OpenAlex responses.

PLOS ONE 10.1371/journal.pone.0270872 (CC BY) cites Wakefield et al. 1998, retracted by
The Lancet in 2010. Re-record (needs network) with:
VCR_RECORD_MODE=once uv run pytest tests/unit/checks/test_retracted_citation.py
"""

import asyncio
import os
from pathlib import Path

from refcheck.cache import MemoryCache
from refcheck.checks.models import CheckInput, Severity
from refcheck.checks.run import run_checks
from refcheck.checks.settings import load_checks_config
from refcheck.enrichment.factory import HttpEnricherFactory
from refcheck.parsing.tei import parse_tei
from refcheck.report.build import build_report
from refcheck.report.html import render_html
from refcheck.resolvers.factory import HttpResolverFactory
from refcheck.resolvers.retraction_watch import MemoryRetractionIndex
from refcheck.resolvers.settings import load_resolution_config
from tests.unit.resolvers.conftest import recorder

FIXTURES = Path(__file__).parents[2] / "fixtures"
WAKEFIELD = "10.1016/s0140-6736(97)11096-0"


def test_known_retracted_citation_is_flagged() -> None:
    parsed = parse_tei((FIXTURES / "tei" / "pone.0270872.tei.xml").read_bytes())
    refs = [r for r in parsed.references if r.idx in (12, 13, 14)]
    resolution = load_resolution_config("config").model_copy(deep=True)
    if not os.environ.get("VCR_RECORD_MODE"):
        resolution.crossref.public.query_rps = resolution.crossref.public.lookup_rps = 1000
        resolution.openalex.rps = 1000
    checks = load_checks_config("config")
    index = MemoryRetractionIndex.from_csv(FIXTURES / "retraction_watch_sample.csv")

    async def run():  # type: ignore[no-untyped-def]
        cache = MemoryCache()
        async with HttpResolverFactory(resolution, cache, None, None).open() as linker:
            resolved, stats = await linker.resolve_all(refs)
        async with HttpEnricherFactory(resolution, checks, cache, None, None).open(index) as e:
            enrichment = await e.enrich(parsed, resolved)
        return resolved, stats, enrichment

    with recorder().use_cassette("c1_pone_0270872.yaml"):
        resolved, stats, enrichment = asyncio.run(run())

    result = run_checks(
        CheckInput(references=refs, resolved=resolved, enrichment=enrichment), checks
    )
    c1 = [f for f in result.flags if f.check_id == "C1" and f.code == "retracted_reference"]
    assert len(c1) == 1
    flag = c1[0]
    assert flag.reference_idx == 13
    assert flag.severity == Severity.HIGH  # retracted 2010, manuscript published 2022
    assert flag.confidence > 0.8
    assert {"OpenAlex", "Retraction Watch"} <= set(flag.details["sources"])
    urls = {e.url for e in flag.evidence}
    assert f"https://doi.org/{WAKEFIELD}" in urls
    assert "https://doi.org/10.1016/s0140-6736(10)60175-4" in urls  # the retraction notice
    assert enrichment.manuscript.publication_date is not None
    assert [a.openalex_id is not None for a in enrichment.manuscript.authors] == [True, True]

    report = build_report(refs, resolved, stats, enrichment, result, checks.version)
    assert report.summary.flags_by_severity["high"] >= 1
    assert "doi.org/10.1016/s0140-6736(10)60175-4" in render_html(report)
