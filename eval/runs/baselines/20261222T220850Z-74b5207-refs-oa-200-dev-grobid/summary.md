# Eval run 20261222T220850Z-74b5207-refs-oa-200-dev-grobid

Set `refs-oa-200`, split `dev`, parser `grobid`, commit `74b5207`, config `84cdfbc5b45d`.

| Metric | Value |
|---|---|
| papers | 47 |
| papers_failed | 0 |
| references | 2043 |
| gold_dois | 1757 |
| correct | 1641 |
| wrong | 13 |
| abstained | 98 |
| missed_by_parser | 5 |
| precision | 0.9921 |
| recall | 0.934 |
| f1 | 0.9622 |
| precision_no_doi_in_input | 0.9942 |
| recall_no_doi_in_input | 0.878 |
| abstained_top_candidate_correct | 0.4184 |
| ece | 0.0051 |
| refs_with_api_errors | 2 |
| parse_ref_recall | 0.9912 |
| parse_ref_precision | 0.9907 |
| parse_title_accuracy | 0.9787 |
| parse_first_author_accuracy | 0.9718 |
| parse_year_accuracy | 0.9803 |
| parse_venue_accuracy | 0.9196 |
| parse_doi_accuracy | 0.5331 |
| resolve_seconds_p50 | 0.045 |
| resolve_seconds_p95 | 1.998 |
| parse_seconds_p50 | 0.0 |
| parse_seconds_p95 | 0.0 |
| api_calls.crossref.lookup | 2 |
| api_calls.crossref.search | 3 |
| api_calls.openalex.lookup | 1 |
| cache_hit_rate | 0.9986 |
| api_errors | 2 |
| api_errors.crossref.lookup.301 | 2 |
| openalex_searches_per_paper | 23.0426 |
| openalex_cost_usd_per_paper | 0.023 |
| llm_cost_usd_per_paper | 0.0 |

## Calibration (scorable matches)

| Confidence | N | Mean confidence | Accuracy |
|---|---|---|---|
| 0.00-0.60 | 0 | None | None |
| 0.60-0.70 | 0 | None | None |
| 0.70-0.80 | 0 | None | None |
| 0.80-0.90 | 28 | 0.8706 | 0.9643 |
| 0.90-0.95 | 67 | 0.9277 | 1.0 |
| 0.95-1.00 | 1559 | 0.993 | 0.9923 |
