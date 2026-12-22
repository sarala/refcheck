# retracted-cites-100

110 passages from CC BY papers that cite a retracted work, for `CitationContextClassifier`. Built by `src/refcheck/eval/build_contexts.py`.

- **Source**: a seeded OpenAlex sample of retracted works with more than 10 citations and a Retraction Watch retraction date, plus the 200 most cited retracted works for papers that mention retractions in their title or abstract. Citing papers come from OpenAlex; their text is the publisher JATS on PMC Open Access (AWS Open Data), CC BY only. Retraction and correction notices are excluded.
- **Timing**: every citing paper was published after the retraction, the case check C1 flags as `high`.
- **Passage**: the citing sentence and the one before it, with the citation of the retracted work marked by private-use characters (`refcheck.parsing.contexts`). At most one passage per paper and two per retracted work.
- **Strata**: about a quarter mention a retraction or misconduct and a fifth contain a contrast word, because a plain random sample has few critical citations. The rest is random. `stratum` is recorded per case, so class shares here do not estimate real-world frequencies.
- **Splits**: 40% `dev`, 60% `test`, by a hash of the citing paper's PMCID.
- **Attribution**: `pmcid` and `citing_doi` identify the source article of each passage.

## Labels

`labels.csv` (`case_id`, `label`, `note`) is made by hand by one annotator, without seeing model output or the stratum. Label definitions are those of `ClassifyCitationContext` in `src/refcheck/llm/signatures.py`. Until the file exists the set cannot be scored.

## Limitations

- One annotator, so there is no agreement figure; close calls carry a note.
- Two sentences can be too little context to tell a claim from background.
- Biomedical papers dominate, as in PMC and Retraction Watch.
