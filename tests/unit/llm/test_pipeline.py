"""The llm_review stage in the pipeline: flags updated, calls saved, usage in the report."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from refcheck.checks.settings import load_checks_config
from refcheck.db.models import (
    Base,
    Check,
    CheckStatus,
    Flag,
    LLMCallRecord,
    StageResult,
    utcnow,
)
from refcheck.db.session import make_engine
from refcheck.pipeline.context import PipelineContext
from refcheck.pipeline.runner import run_check
from refcheck.report.build import Report
from refcheck.report.html import render_html
from refcheck.storage import LocalStorage
from tests.conftest import FakeEnricherFactory
from tests.unit.llm.fakes import FakeProvider, fake_llm, xml
from tests.unit.llm.test_review import c1_flag, check_input, manuscript


def test_review_stage_updates_flags_and_records_calls(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    check = Check()
    session.add(check)
    session.flush()
    ms = manuscript("The study <b>was</b> retracted.")
    inp = check_input(ms)
    done = {
        "parse": ms.model_dump(mode="json"),
        "resolve_references": {
            "references": [r.model_dump(mode="json") for r in inp.resolved],
            "stats": {},
        },
        "enrich": inp.enrichment.model_dump(mode="json"),
        "checks": {"flags": [c1_flag().model_dump(mode="json")]},
    }
    for stage, output in done.items():
        session.add(
            StageResult(
                check_id=check.id,
                stage=stage,
                status="completed",
                started_at=utcnow(),
                output=output,
            )
        )
    session.commit()
    provider = FakeProvider(xml(rationale="Says so.", label="discusses_retraction"))
    ctx = PipelineContext(
        storage=LocalStorage(str(tmp_path / "files")),
        parser=None,
        enricher=FakeEnricherFactory(),
        checks_config=load_checks_config("config"),
        llm=fake_llm(provider),
    )
    run_check(session, check.id, ctx)

    assert check.status == CheckStatus.COMPLETED
    assert session.scalars(select(Flag.severity)).all() == ["review"]
    (call,) = session.scalars(select(LLMCallRecord)).all()
    assert (call.module, call.input_tokens, call.cache_hit) == ("citation_context", 1000, False)
    stage_result = session.get(StageResult, (check.id, "report"))
    assert stage_result is not None
    report = Report.model_validate(stage_result.output)
    assert report.llm is not None
    assert report.llm.calls == 1
    assert report.llm.cost_usd > 0
    html = render_html(report)
    assert "discusses retraction (LLM): Says so." in html
    assert "<b>was</b>" not in html
