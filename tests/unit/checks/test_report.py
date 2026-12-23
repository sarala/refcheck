from refcheck.checks.run import run_checks
from refcheck.checks.settings import load_checks_config
from refcheck.report.build import build_report
from refcheck.report.html import render_html
from refcheck.resolvers.models import MatchStatus, Method, ResolutionStats, ResolvedReference
from tests.unit.checks.factories import inputs, raw


def test_report_counts_and_html_escaping() -> None:
    cfg = load_checks_config("config")
    inp = inputs(3)
    inp.references[2] = raw(2, raw_text='<script>alert("x")</script> Fake ref', venue=None)
    inp.resolved[2] = ResolvedReference(
        idx=2, status=MatchStatus.UNRESOLVED, method=Method.NONE, confidence=0
    )
    result = run_checks(inp, cfg)
    stats = ResolutionStats(total=3, matched=2, unresolved=1, api_calls={"crossref.search": 1})
    report = build_report(
        inp.references, inp.resolved, stats, inp.enrichment, result, cfg.version, "c-1"
    )
    assert report.summary.references == 3
    assert report.summary.flags_by_check == {"C2": 1}
    assert report.references[2].flags == ["C2:unresolved_reference"]
    assert report.config_version == cfg.version

    page = render_html(report)
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
    # Flags and references link to each other; site navigation only appears on the demo.
    assert 'id="flag-1"' in page and 'href="#flag-1"' in page
    assert 'id="ref-3"' in page and 'href="#ref-3"' in page
    assert "<nav" not in page
    assert "<nav" in render_html(report, home_url="/")
