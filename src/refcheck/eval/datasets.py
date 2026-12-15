"""Benchmark set files under eval/datasets/<set>/.

- manifest.csv: one row per paper (identifiers, licence, split, PDF URLs).
- gold.jsonl.gz: the publisher's reference list per paper, parsed from JATS.
"""

import csv
import gzip
import hashlib
import json
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from refcheck.parsing.models import RawReference

DATASETS_DIR = Path("eval/datasets")


class Split(StrEnum):
    DEV = "dev"
    TEST = "test"


class Paper(BaseModel):
    pmcid: str
    doi: str | None = None
    journal: str
    year: int
    license: str
    split: Split
    n_refs: int
    pdf_urls: list[str] = Field(default_factory=list)


class GoldPaper(BaseModel):
    pmcid: str
    references: list[RawReference]


def assign_split(pmcid: str, dev_share: float = 0.25) -> Split:
    """Stable split from a hash of the id, so adding papers never moves existing ones."""
    bucket = int(hashlib.sha256(pmcid.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return Split.DEV if bucket < dev_share else Split.TEST


def write_manifest(path: Path, papers: Iterable[Paper]) -> None:
    fields = list(Paper.model_fields)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for paper in papers:
            row = paper.model_dump(mode="json")
            row["pdf_urls"] = " ".join(paper.pdf_urls)
            writer.writerow(row)


def read_manifest(path: Path) -> list[Paper]:
    with path.open(newline="") as f:
        return [
            Paper.model_validate(
                {**row, "doi": row["doi"] or None, "pdf_urls": row["pdf_urls"].split()}
            )
            for row in csv.DictReader(f)
        ]


def write_gold(path: Path, papers: Iterable[GoldPaper]) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for paper in papers:
            f.write(paper.model_dump_json(exclude_none=True) + "\n")


def read_gold(path: Path) -> dict[str, GoldPaper]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        papers = [GoldPaper.model_validate(json.loads(line)) for line in f if line.strip()]
    return {p.pmcid: p for p in papers}


def load_set(
    name: str, split: Split | None = None, datasets_dir: Path = DATASETS_DIR
) -> tuple[list[Paper], dict[str, GoldPaper]]:
    root = datasets_dir / name
    papers = read_manifest(root / "manifest.csv")
    if split is not None:
        papers = [p for p in papers if p.split == split]
    return papers, read_gold(root / "gold.jsonl.gz")
