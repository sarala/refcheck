"""Stage 5: run checks C1 to C5. Pure: no network, no database."""

from refcheck.checks.c1_retractions import check_retractions
from refcheck.checks.c2_unresolved import check_unresolved
from refcheck.checks.c3_self_citation import check_self_citation
from refcheck.checks.c4_concentration import check_concentration
from refcheck.checks.c5_author_history import check_author_history
from refcheck.checks.models import CheckInput, CheckResult
from refcheck.checks.settings import ChecksConfig


def run_checks(inp: CheckInput, cfg: ChecksConfig) -> CheckResult:
    c3 = check_self_citation(inp, cfg.c3)
    c4 = check_concentration(inp, cfg.c4)
    flags = [
        *check_retractions(inp, cfg.c1),
        *check_unresolved(inp, cfg.c2),
        *c3.flags,
        *c4.flags,
        *check_author_history(inp, cfg.c5),
    ]
    flags.sort(key=lambda f: (-f.severity.rank, f.check_id, f.reference_idx or 0))
    return CheckResult(flags=flags, metrics={**c3.metrics, **c4.metrics})
