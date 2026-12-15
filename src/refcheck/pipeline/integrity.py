"""Stages 4, 5 and 7: enrich resolved references, run checks C1 to C5, build the report."""

import asyncio
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from refcheck.checks.models import CheckInput, CheckResult
from refcheck.checks.run import run_checks
from refcheck.db.models import Check, Flag, StageResult
from refcheck.enrichment.models import Enrichment
from refcheck.parsing.models import ParsedManuscript
from refcheck.pipeline.context import EnricherFactory, PipelineContext
from refcheck.pipeline.parse import StageError
from refcheck.report.build import build_report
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
    session.execute(delete(Flag).where(Flag.check_id == check.id))
    for f in result.flags:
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
    return result.model_dump(mode="json")


def report_stage(session: Session, check: Check, ctx: PipelineContext) -> dict[str, Any]:
    manuscript = ParsedManuscript.model_validate(_output(session, check, "parse"))
    resolved, stats = _resolved(session, check)
    report = build_report(
        manuscript.references,
        resolved,
        stats,
        Enrichment.model_validate(_output(session, check, "enrich")),
        CheckResult.model_validate(_output(session, check, "checks")),
        config_version=ctx.checks_config.version if ctx.checks_config else "unknown",
        check_id=check.id,
    )
    return report.model_dump(mode="json")
