"""Stage 2: resolve parsed references to DOIs and OpenAlex ids, with confidences."""

import asyncio
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from refcheck.db.models import Check, Reference, StageResult
from refcheck.parsing.models import ParsedManuscript, RawReference
from refcheck.pipeline.context import PipelineContext, ResolverFactory
from refcheck.pipeline.parse import StageError
from refcheck.resolvers.models import ResolutionStats, ResolvedReference


async def _resolve(
    factory: ResolverFactory, refs: list[RawReference]
) -> tuple[list[ResolvedReference], ResolutionStats]:
    async with factory.open() as linker:
        return await linker.resolve_all(refs)


def resolve_references_stage(
    session: Session, check: Check, ctx: PipelineContext
) -> dict[str, Any]:
    parse = session.get(StageResult, (check.id, "parse"))
    if parse is None or parse.output is None:
        raise StageError("parse output missing")
    if ctx.resolver is None:
        raise StageError("resolvers are not configured")

    refs = ParsedManuscript.model_validate(parse.output).references
    session.commit()  # release the connection: this takes minutes and an idle database suspends
    resolved, stats = asyncio.run(_resolve(ctx.resolver, refs))

    session.execute(delete(Reference).where(Reference.check_id == check.id))
    by_idx = {r.idx: r for r in refs}
    for res in resolved:
        raw = by_idx[res.idx]
        dumped = res.model_dump(mode="json")
        session.add(
            Reference(
                check_id=check.id,
                idx=res.idx,
                raw_text=raw.raw_text,
                parsed=raw.model_dump(mode="json"),
                status=res.status,
                doi=res.doi,
                openalex_id=res.openalex_id,
                confidence=res.confidence,
                method=res.method,
                candidates=dumped["candidates"],
                decision_path=res.decision_path,
            )
        )
    session.flush()
    return {
        "stats": stats.model_dump(mode="json"),
        "references": [r.model_dump(mode="json") for r in resolved],
    }
