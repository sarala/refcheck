# retracted-cites-100

110 passages from CC BY papers that cite a retracted work, for `CitationContextClassifier`. Built by `src/refcheck/eval/build_contexts.py`.

- **Source**: a seeded OpenAlex sample of retracted works with more than 10 citations and a Retraction Watch retraction date, plus the 200 most cited retracted works for papers that mention retractions in their title or abstract. Citing papers come from OpenAlex; their text is the publisher JATS on PMC Open Access (AWS Open Data), CC BY only. Retraction and correction notices are excluded.
- **Timing**: every citing paper was published after the retraction, the case check C1 flags as `high`.
- **Passage**: the citing sentence and the one before it, with the citation of the retracted work marked by private-use characters (`refcheck.parsing.contexts`). At most one passage per paper and two per retracted work.
- **Strata**: about a quarter mention a retraction or misconduct and a fifth contain a contrast word, because a plain random sample has few critical citations. The rest is random. `stratum` is recorded per case, so class shares here do not estimate real-world frequencies.
- **Splits**: 40% `dev`, 60% `test`, by a hash of the citing paper's PMCID.
- **Attribution**: `pmcid` and `citing_doi` identify the source article of each passage.

## Labels

`labels.csv` (`case_id`, `label`, `note`) is made by hand by one annotator, without seeing model output or the stratum. The question is the decision the report takes: do the authors show that they know the cited work has a problem?

- `critical`: yes. They say it was retracted or discredited, doubt it, or disagree with it.
- `relies`: no. They cite, use or build on it as if it were sound. Reporting mixed results from several works counts here.
- `unclear`: the passage does not show it. Left out of the scores.

The classifier's six labels map to this decision (`decision` in `src/refcheck/eval/llm_eval.py`), so the set does not test the difference between, say, `background` and `supports_claim`. Hand labels of 2026-12-22:

| | `critical` | `relies` | `unclear` |
|---|---|---|---|
| dev | 15 | 32 | 4 |
| test | 14 | 40 | 5 |

**Second look.** After the first dev runs the annotator reviewed the five dev passages where a model disagreed with the label, with the model answers and a suggested reading of the label rules visible. One label changed from `critical` to `relies` (`PMC4057750-175-1`), the others stayed. This favours the models slightly on dev. Test labels were not reviewed.

## Limitations

- One annotator, so there is no agreement figure; no close calls were noted.
- Two sentences can be too little context to show what the authors know.
- Biomedical papers dominate, as in PMC and Retraction Watch.
