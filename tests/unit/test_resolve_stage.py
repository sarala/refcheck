from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from refcheck.db.models import Base, Check, Manuscript, Reference, StageResult
from refcheck.db.session import make_engine
from refcheck.pipeline.context import PipelineContext
from refcheck.pipeline.resolve import resolve_references_stage
from refcheck.pipeline.runner import run_check
from refcheck.resolvers.models import ResolvedReference
from refcheck.storage import LocalStorage
from tests.conftest import MINIMAL_PDF, FakeGrobid, FakeResolverFactory


def _setup(
    tmp_path: Path, resolver: FakeResolverFactory | None
) -> tuple[Session, PipelineContext, str]:
    engine = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    storage = LocalStorage(str(tmp_path / "files"))
    check = Check()
    session.add(check)
    session.flush()
    uri = storage.save(f"{check.id}.pdf", MINIMAL_PDF)
    session.add(Manuscript(check_id=check.id, storage_uri=uri, sha256="b" * 64))
    session.commit()
    ctx = PipelineContext(storage=storage, parser=FakeGrobid(), resolver=resolver)
    return session, ctx, check.id


def test_resolved_references_are_saved_to_stage_results_and_table(tmp_path: Path) -> None:
    session, ctx, check_id = _setup(tmp_path, FakeResolverFactory())
    run_check(session, check_id, ctx)

    stage = session.get(StageResult, (check_id, "resolve_references"))
    assert stage is not None and stage.status == "completed" and stage.output is not None
    assert stage.output["stats"]["total"] == 2
    resolved = [ResolvedReference.model_validate(r) for r in stage.output["references"]]
    assert [r.idx for r in resolved] == [0, 1]

    rows = session.scalars(select(Reference).where(Reference.check_id == check_id)).all()
    assert [(r.idx, r.status) for r in rows] == [(0, "unresolved"), (1, "unresolved")]
    assert rows[0].parsed["title"] == "Ileal-lymphoid-nodular hyperplasia"


def test_rerunning_the_stage_replaces_rows(tmp_path: Path) -> None:
    session, ctx, check_id = _setup(tmp_path, FakeResolverFactory())
    run_check(session, check_id, ctx)
    check = session.get(Check, check_id)
    assert check is not None
    resolve_references_stage(session, check, ctx)
    session.commit()
    rows = session.scalars(select(Reference).where(Reference.check_id == check_id)).all()
    assert len(rows) == 2


def test_missing_resolver_fails_the_check_cleanly(tmp_path: Path) -> None:
    session, ctx, check_id = _setup(tmp_path, None)
    run_check(session, check_id, ctx)
    stage = session.get(StageResult, (check_id, "resolve_references"))
    assert stage is not None and stage.error == "resolvers are not configured"
