# Eval run 20261215T145702Z-40b619c-refs-oa-200-dev-jats

Set `refs-oa-200`, split `dev`, parser `jats`, commit `40b619c`, config `84cdfbc5b45d`.

| Metric | Value |
|---|---|
| papers | 10 |
| papers_failed | 0 |
| references | 415 |
| gold_dois | 332 |
| correct | 314 |
| wrong | 3 |
| abstained | 15 |
| missed_by_parser | 0 |
| precision | 0.9905 |
| recall | 0.9458 |
| f1 | 0.9676 |
| precision_no_doi_in_input | 0.9905 |
| recall_no_doi_in_input | 0.9458 |
| abstained_top_candidate_correct | 0.8 |
| ece | 0.0024 |
| resolve_seconds_p50 | 149.715 |
| resolve_seconds_p95 | 274.847 |
| api_calls.crossref.search | 415 |
| api_calls.openalex.lookup | 8 |
| api_calls.openalex.search | 415 |
| cache_hit_rate | 0.0 |
| api_errors | 0 |
| openalex_searches_per_paper | 41.5 |
| openalex_cost_usd_per_paper | 0.0415 |
| llm_cost_usd_per_paper | 0.0 |

## Calibration (scorable matches)

| Confidence | N | Mean confidence | Accuracy |
|---|---|---|---|
| 0.00-0.60 | 0 | None | None |
| 0.60-0.70 | 0 | None | None |
| 0.70-0.80 | 0 | None | None |
| 0.80-0.90 | 7 | 0.8827 | 0.8571 |
| 0.90-0.95 | 15 | 0.9295 | 0.9333 |
| 0.95-1.00 | 295 | 0.9948 | 0.9966 |
