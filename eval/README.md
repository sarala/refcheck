# Evaluation

Benchmark sets, runs and baselines for the harness in `src/refcheck/eval/` ([ADR 4](../docs/decisions/0004-eval-harness.md)).

| Path | Contents |
|---|---|
| `datasets/<set>/manifest.csv` | Papers: PMCID, DOI, journal, year, licence, split, PDF URLs |
| `datasets/<set>/gold.jsonl.gz` | Publisher reference list per paper, parsed from JATS |
| `datasets/<set>/DATASHEET.md` | How the set was built and its limitations |
| `runs/baselines/` | Committed reference runs (`results.json`, `summary.md`) |
| `runs/`, `cache/` | Local runs and API/GROBID caches (git-ignored) |

## Commands

```
make eval SET=refs-oa-200 SPLIT=dev PARSER=jats      # resolution only, no GROBID
make eval SET=refs-oa-200 SPLIT=test PARSER=grobid   # end to end, needs GROBID_URL
make eval-compare BASE=eval/runs/<base> HEAD=eval/runs/<head>
```

End-to-end runs use the `eval` workflow (Actions, manual trigger), which runs GROBID as a service container and keeps `eval/cache/` between runs. With `baseline` checked, the run is pushed to an `eval-baseline/<run id>` branch so it can be reviewed and merged into `runs/baselines/`.

## Metrics

- **precision**: correct DOIs / DOIs predicted, over references with a gold DOI.
- **recall**: correct DOIs / gold DOIs. Abstentions (`ambiguous`, `unresolved`) and references lost by the parser count against recall.
- **abstained_top_candidate_correct**: share of abstentions whose best candidate was right; the ceiling for an adjudication step.
- **ece**: expected calibration error of the confidence of scorable matches.
- **parse_\***: GROBID references aligned to gold and field accuracy (grobid mode).
- **latency, api_calls, cache_hit_rate, \*_cost_usd_per_paper**: cost is at the paid price with a cold cache.
- **api_errors**: non-zero means rate limits or outages affected the run; `api_errors.<source>.<kind>.<status>` breaks them down, and `refs_with_api_errors` counts scorable references whose lookup or search failed (flagged `api_error` in `results.json`, with the `decision_path`).
