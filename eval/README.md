# Evaluation

Benchmark sets, runs and baselines for the harness in `src/refcheck/eval/` ([ADR 4](../docs/decisions/0004-eval-harness.md)).

| Path | Contents |
|---|---|
| `datasets/<set>/manifest.csv` | Papers: PMCID, DOI, journal, year, licence, split, PDF URLs |
| `datasets/<set>/gold.jsonl.gz` | Publisher reference list per paper, parsed from JATS |
| `datasets/<set>/DATASHEET.md` | How the set was built and its limitations |
| `datasets/synthetic-injection/cases.jsonl.gz` | Injected references and labels over `refs-oa-200` base lists ([datasheet](datasets/synthetic-injection/DATASHEET.md)) |
| `datasets/relevance-pairs/pairs.jsonl` | Manuscript and cited-work pairs, relevant or unrelated by construction ([datasheet](datasets/relevance-pairs/DATASHEET.md)) |
| `datasets/retracted-cites-100/contexts.jsonl` | Passages citing retracted works, for hand labels ([datasheet](datasets/retracted-cites-100/DATASHEET.md)) |
| `runs/baselines/` | Committed reference runs (`results.json`, `summary.md`) |
| `runs/`, `cache/` | Local runs and API/GROBID caches (git-ignored) |

## Commands

```
make eval SET=refs-oa-200 SPLIT=dev PARSER=jats      # resolution only, no GROBID
make eval SET=refs-oa-200 SPLIT=test PARSER=grobid   # end to end, needs GROBID_URL
make eval SET=synthetic-injection SPLIT=dev          # checks C1 to C5, no GROBID
make eval SET=refs-oa-200 SPLIT=dev PARSER=grobid LLM=gemini-3.5-flash-lite  # with the match judge
make eval SET=relevance-pairs SPLIT=dev LLM=gemini-3.5-flash-lite
make eval SET=retracted-cites-100 SPLIT=dev LLM=gemini-3.5-flash-lite  # needs labels.csv
make eval-compare BASE=eval/runs/<base> HEAD=eval/runs/<head>
```

The synthetic-injection run downloads the Retraction Watch CSV to `eval/cache/` if it is missing.

The `eval` workflow also runs the LLM sets (`llm` input); `set: llm-smoke` sends one request to each configured model.

End-to-end runs use the `eval` workflow (Actions, manual trigger), which runs GROBID as a service container and keeps `eval/cache/` between runs. With `baseline` checked, the run is pushed to an `eval-baseline/<run id>` branch so it can be reviewed and merged into `runs/baselines/`.

## Metrics

- **precision**: correct DOIs / DOIs predicted, over references with a gold DOI.
- **recall**: correct DOIs / gold DOIs. Abstentions (`ambiguous`, `unresolved`) and references lost by the parser count against recall.
- **abstained_top_candidate_correct**: share of abstentions whose best candidate was right; the ceiling for an adjudication step.
- **ece**: expected calibration error of the confidence of scorable matches.
- **parse_\***: GROBID references aligned to gold and field accuracy (grobid mode).
- **latency, api_calls, cache_hit_rate, \*_cost_usd_per_paper**: cost is at the paid price with a cold cache.
- **api_errors**: non-zero means rate limits or outages affected the run; `api_errors.<source>.<kind>.<status>` breaks them down, and `refs_with_api_errors` counts scorable references whose lookup or search failed (flagged `api_error` in `results.json`, with the `decision_path`).

### synthetic-injection

- **c1_retracted_recall**, **c2_fabricated_recall**, **c2_wrong_doi_recall**: injected references that received the expected flag (C2 at `review` or `high`).
- **c3_self_citation_recall**, **c4_journal_stacking_recall**, **c5_author_retractions_recall**: cases that received the expected paper-level flag. **c4_stacking_off_topic_share**: detected stacking cases marked off-topic.
- **c3_false_positive_rate**, **c4_false_positive_rate**: control cases with a C3 or C4 flag. **c\*_flags_per_control**: flags at `review` or `high` per control case (real lists can contain real signals).
- **control_\*_median**: measured shares on control lists, for threshold tuning.

### LLM sets

- **accuracy, macro_f1, \<label\>_precision, \<label\>_recall**: over cases the provider answered. `cases_unavailable_failed` counts the rest; `invalid_output_failed` counts answers unusable after the retry (scored as `unclear`).
- **critical_precision, critical_recall** (`retracted-cites-100`): the report's decision against the hand label. A citation counts as critical when the model answers `discusses_retraction` or `contrasts_or_critiques`. Passages with an `unclear` hand label are left out (`cases_gold_unclear`).
- **own_references_tangential_share** (`relevance-pairs`): share of a paper's own references rated `tangential`.
- **\*_tokens_per_case, cost_usd_per_1000_cases, seconds_per_call_\***: cost at the paid price, cached answers included; latency from network calls only.
- **llm_\*** (`refs-oa-200` with `--llm`): calls, cost per paper and latency of the match judge.
