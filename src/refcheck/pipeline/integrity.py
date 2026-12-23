"""Stages 4 to 7: enrich resolved references, run checks C1 to C5, LLM review, report."""

import asyncio
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from refcheck.checks.models import CheckInput, CheckResult
from refcheck.checks.models import Flag as RaisedFlag
from refcheck.checks.run import run_checks
from refcheck.db.models import Check, Flag, LLMCallRecord, StageResult
from refcheck.enrichment.models import Enrichment
from refcheck.llm.review import ReviewResult, review_flags
from refcheck.parsing.models import ParsedManuscript
from refcheck.pipeline.context import EnricherFactory, PipelineContext
from refcheck.pipeline.parse import StageError
from refcheck.report.build import LLMUsage, build_report
from refcheck.resolvers.models import ResolutionStats, ResolvedReference
from refcheck.resolvers.retraction_watch import RetractionIndex, SqlRetractionIndex


def _output(session: Session, check: Check, stage: str) -> dict[str, Any]:
    result = session.get(StageResult, (check.id, stage))
    if result is None or result.output is None:
        raise StageError(f"{stage} output missing")
    return result.output


def _resolved(session: Session, check: Check) -> tuple[list[ResolvedReference], ResolutionStats]:
    out = _output(session, check, "resolve_references")
    refs = [ResolvedReference.model_validate(r) for r in out["references"]]
    return refs, ResolutionStats.model_validate(out["stats"])


async def _enrich(
    factory: EnricherFactory,
    index: RetractionIndex,
    manuscript: ParsedManuscript,
    resolved: list[ResolvedReference],
) -> Enrichment:
    async with factory.open(index) as enricher:
        return await enricher.enrich(manuscript, resolved)


def enrich_stage(session: Session, check: Check, ctx: PipelineContext) -> dict[str, Any]:
    if ctx.enricher is None:
        raise StageError("enrichment is not configured")
    manuscript = ParsedManuscript.model_validate(_output(session, check, "parse"))
    resolved, _ = _resolved(session, check)
    enrichment = asyncio.run(
        _enrich(ctx.enricher, SqlRetractionIndex(session), manuscript, resolved)
    )
    return enrichment.model_dump(mode="json")


def _save_flags(session: Session, check: Check, flags: list[RaisedFlag]) -> None:
    session.execute(delete(Flag).where(Flag.check_id == check.id))
    for f in flags:
        session.add(
            Flag(
                check_id=check.id,
                check_code=f.check_id,
                code=f.code,
                severity=f.severity,
                confidence=f.confidence,
                summary=f.summary,
                reference_idx=f.reference_idx,
                author_idx=f.author_idx,
                evidence=[e.model_dump(mode="json") for e in f.evidence],
            )
        )
    session.flush()


def checks_stage(session: Session, check: Check, ctx: PipelineContext) -> dict[str, Any]:
    if ctx.checks_config is None:
        raise StageError("checks are not configured")
    manuscript = ParsedManuscript.model_validate(_output(session, check, "parse"))
    resolved, _ = _resolved(session, check)
    enrichment = Enrichment.model_validate(_output(session, check, "enrich"))
    result = run_checks(
        CheckInput(references=manuscript.references, resolved=resolved, enrichment=enrichment),
        ctx.checks_config,
    )
    _save_flags(session, check, result.flags)
    return result.model_dump(mode="json")


async def _review(
    session: Session,
    ctx: PipelineContext,
    manuscript: ParsedManuscript,
    inp: CheckInput,
    result: CheckResult,
) -> ReviewResult:
    factory = ctx.enricher
    if factory is None:
        raise StageError("enrichment is not configured")

    async def abstracts(ids: list[str]) -> dict[str, str]:
        async with factory.open(SqlRetractionIndex(session)) as enricher:
            return await enricher.abstracts(ids)

    return await review_flags(manuscript, inp, result, ctx.llm, abstracts)


def llm_review_stage(session: Session, check: Check, ctx: PipelineContext) -> dict[str, Any]:
    result = CheckResult.model_validate(_output(session, check, "checks"))
    if ctx.llm is None:
        return ReviewResult(flags=result.flags).model_dump(mode="json")
    manuscript = ParsedManuscript.model_validate(_output(session, check, "parse"))
    resolved, _ = _resolved(session, check)
    inp = CheckInput(
        references=manuscript.references,
        resolved=resolved,
        enrichment=Enrichment.model_validate(_output(session, check, "enrich")),
    )
    session.commit()  # release the connection during the LLM calls
    review = asyncio.run(_review(session, ctx, manuscript, inp, result))
    _save_flags(session, check, review.flags)
    return review.model_dump(mode="json")


def report_stage(session: Session, check: Check, ctx: PipelineContext) -> dict[str, Any]:
    manuscript = ParsedManuscript.model_validate(_output(session, check, "parse"))
    resolved, stats = _resolved(session, check)
    checks = CheckResult.model_validate(_output(session, check, "checks"))
    review = ReviewResult.model_validate(_output(session, check, "llm_review"))
    calls = session.scalars(select(LLMCallRecord).where(LLMCallRecord.check_id == check.id)).all()
    llm = (
        LLMUsage(
            model=review.model,
            config_version=review.config_version or "unknown",
            calls=sum(not c.cache_hit for c in calls),
            cache_hits=sum(c.cache_hit for c in calls),
            failed_calls=sum(c.error is not None for c in calls),
            cost_usd=round(sum(c.cost_usd for c in calls if not c.cache_hit), 6),
            judgments=review.judgments,
        )
        if review.model
        else None
    )
    report = build_report(
        manuscript.references,
        resolved,
        stats,
        Enrichment.model_validate(_output(session, check, "enrich")),
        checks.model_copy(update={"flags": review.flags}),
        config_version=ctx.checks_config.version if ctx.checks_config else "unknown",
        check_id=check.id,
        llm=llm,
    )
    return report.model_dump(mode="json")
