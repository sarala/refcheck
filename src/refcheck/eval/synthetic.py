"""The synthetic-injection benchmark: clean reference lists with known problems injected.

Each case is one base paper from refs-oa-200 with one kind of injection (or none, for
controls). Labels are known by construction.
"""

import gzip
import json
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from refcheck.eval.datasets import DATASETS_DIR, GoldPaper, Split
from refcheck.parsing.models import RawReference

SET_NAME = "synthetic-injection"


class Injection(StrEnum):
    CONTROL = "control"
    RETRACTED = "retracted"  # C1: references to retracted works
    FABRICATED = "fabricated"  # C2: invented references, some with a made-up DOI
    WRONG_DOI = "wrong_doi"  # C2: real references given another work's DOI
    SELF_CITATION = "self_citation"  # C3: works by a manuscript author
    JOURNAL_STACKING = "journal_stacking"  # C4: many works from one unrelated journal
    AUTHOR_RETRACTIONS = "author_retractions"  # C5: manuscript by an author with retractions


EXPECTED_CHECK = {
    Injection.RETRACTED: "C1",
    Injection.FABRICATED: "C2",
    Injection.WRONG_DOI: "C2",
    Injection.SELF_CITATION: "C3",
    Injection.JOURNAL_STACKING: "C4",
    Injection.AUTHOR_RETRACTIONS: "C5",
}


class SyntheticCase(BaseModel):
    """One case. The reference list is the first `base_count` gold references of the base
    paper with `injected` inserted at their own `idx` positions (see `references`)."""

    case_id: str
    split: Split
    injection: Injection
    base_pmcid: str
    base_count: int
    manuscript_doi: str
    injected: list[RawReference] = Field(default_factory=list)
    # The author expected in a C5 flag, or the journal expected in a C4 flag.
    target_id: str | None = None

    @property
    def injected_idx(self) -> list[int]:
        return [r.idx for r in self.injected]

    def references(self, gold: dict[str, GoldPaper]) -> list[RawReference]:
        base = iter(gold[self.base_pmcid].references[: self.base_count])
        new = {r.idx: r for r in self.injected}
        total = self.base_count + len(new)
        return [
            new[i] if i in new else next(base).model_copy(update={"idx": i}) for i in range(total)
        ]


def write_cases(path: Path, cases: Iterable[SyntheticCase]) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for case in cases:
            f.write(case.model_dump_json(exclude_none=True) + "\n")


def load_cases(
    split: Split | None = None, datasets_dir: Path = DATASETS_DIR
) -> list[SyntheticCase]:
    path = datasets_dir / SET_NAME / "cases.jsonl.gz"
    with gzip.open(path, "rt", encoding="utf-8") as f:
        cases = [SyntheticCase.model_validate(json.loads(line)) for line in f if line.strip()]
    return [c for c in cases if split is None or c.split == split]
