"""Stage 1: PDF to ParsedManuscript via GROBID, with a cache keyed by the PDF's SHA-256."""

from typing import Any

from sqlalchemy.orm import Session

from refcheck.db.models import Check, GrobidCache, Manuscript
from refcheck.observability import span
from refcheck.parsing.tei import parse_tei
from refcheck.pipeline.context import PipelineContext


class StageError(RuntimeError):
    pass


def parse_stage(session: Session, check: Check, ctx: PipelineContext) -> dict[str, Any]:
    manuscript = session.get(Manuscript, check.id)
    if manuscript is None:
        raise StageError("manuscript missing")

    cached = session.get(GrobidCache, manuscript.sha256)
    if cached is None:
        if ctx.parser is None:
            raise StageError("GROBID is not configured")
        session.commit()  # release the connection: a cold GROBID takes a minute or more
        with span("grobid.fulltext"):
            tei = ctx.parser.process_fulltext(ctx.storage.load(manuscript.storage_uri))
        cached = GrobidCache(
            sha256=manuscript.sha256, tei_xml=tei, grobid_version=ctx.parser.version()
        )
        session.add(cached)
        session.flush()

    return parse_tei(cached.tei_xml).model_dump(mode="json")
