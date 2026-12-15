from pathlib import Path

from sqlalchemy.orm import Session

from refcheck.db.models import Base, Check, Manuscript
from refcheck.db.session import make_engine
from refcheck.parsing.models import ParsedManuscript
from refcheck.pipeline.context import PipelineContext
from refcheck.pipeline.runner import run_check
from refcheck.storage import LocalStorage
from tests.conftest import MINIMAL_PDF, FakeGrobid, FakeResolverFactory


def _setup(tmp_path: Path, parser: FakeGrobid | None) -> tuple[Session, PipelineContext, str]:
    engine = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    storage = LocalStorage(str(tmp_path / "files"))
    check = Check()
    session.add(check)
    session.flush()
    uri = storage.save(f"{check.id}.pdf", MINIMAL_PDF)
    session.add(Manuscript(check_id=check.id, storage_uri=uri, sha256="a" * 64))
    session.commit()
    ctx = PipelineContext(storage=storage, parser=parser, resolver=FakeResolverFactory())
    return session, ctx, check.id


def test_parse_stage_output_is_a_parsed_manuscript(tmp_path: Path) -> None:
    session, ctx, check_id = _setup(tmp_path, FakeGrobid())
    run_check(session, check_id, ctx)
    from refcheck.db.models import StageResult

    result = session.get(StageResult, (check_id, "parse"))
    assert result is not None
    assert result.status == "completed"
    parsed = ParsedManuscript.model_validate(result.output)
    assert len(parsed.references) == 2


def test_missing_grobid_fails_with_clear_error(tmp_path: Path) -> None:
    session, ctx, check_id = _setup(tmp_path, None)
    run_check(session, check_id, ctx)
    from refcheck.db.models import StageResult

    result = session.get(StageResult, (check_id, "parse"))
    assert result is not None
    assert result.error == "GROBID is not configured"
    check = session.get(Check, check_id)
    assert check is not None
    assert check.status == "failed"
