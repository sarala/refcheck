import json
import sys
from pathlib import Path

import pytest
from dspy.lm15 import Request

from refcheck.eval import optimize
from refcheck.eval.datasets import Split
from refcheck.eval.llm_eval import ContextCase
from refcheck.llm.modules import CitationContextClassifier
from tests.unit.llm.fakes import FakeProvider, fake_llm, prompt_text, xml

NEW_PROMPT = "Label the citation. Retraction words mean discusses_retraction."


def test_score_follows_the_severity_decision() -> None:
    assert optimize.score_label("relies", "background")[0] == 1
    assert optimize.score_label("critical", "contrasts_or_critiques")[0] == 1
    assert optimize.score_label("relies", "discusses_retraction")[0] == 0
    score, feedback = optimize.score_label("critical", "supports_claim")
    assert score == 0
    assert "discusses_retraction" in feedback


def test_optimizer_reads_dev_only_and_saves_a_loadable_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "retracted-cites-100"
    root.mkdir()
    cases = [
        ContextCase(
            case_id=f"c{i}",
            split=Split.TEST if i >= 9 else Split.DEV,
            pmcid=f"PMC{i}",
            citing_title="t",
            citing_date="2020-01-01",
            cited_doi="10.1/x",
            cited_work="w",
            retraction_date="2019-01-01",
            passage=("SECRET TEST CASE" if i >= 9 else f"case {i} retracted"),
        )
        for i in range(12)
    ]
    (root / "contexts.jsonl").write_text("".join(c.model_dump_json() + "\n" for c in cases))
    rows = "".join(f"c{i},critical,\n" for i in range(12))
    (root / "labels.csv").write_text("case_id,label,note\n" + rows)

    def student(request: Request) -> str:
        better = "Retraction words mean" in str(request.system)
        return xml(rationale="r", label="discusses_retraction" if better else "background")

    worker = FakeProvider(student)
    reflector = FakeProvider(json.dumps({"new_instruction": NEW_PROMPT}))
    monkeypatch.setattr(
        optimize,
        "build_llm",
        lambda cfg, cache, name, **kw: fake_llm(
            reflector if name == optimize.REFLECTION_MODEL else worker
        ),
    )
    out = tmp_path / "program.json"
    argv = ["optimize", "--max-calls", "40", "--datasets-dir", str(tmp_path), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", [*argv, "--cache", str(tmp_path / "c.sqlite")])
    optimize.main()

    seen = "".join(prompt_text(r) for r in worker.requests + reflector.requests)
    assert "case 1 retracted" in seen
    assert "SECRET TEST CASE" not in seen
    assert NEW_PROMPT in json.loads(out.read_text())["signature"]["instructions"]

    llm = fake_llm(worker)
    config = llm.config.modules.citation_context.model_copy(update={"program": str(out)})
    loaded = CitationContextClassifier(llm.lm, config, 1000)
    assert loaded("p", "w").label == "discusses_retraction"
