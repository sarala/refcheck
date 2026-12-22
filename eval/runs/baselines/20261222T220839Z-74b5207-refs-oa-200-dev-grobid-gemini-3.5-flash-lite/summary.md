# Eval run 20261222T220839Z-74b5207-refs-oa-200-dev-grobid-gemini-3.5-flash-lite

Set `refs-oa-200`, split `dev`, parser `grobid`, commit `74b5207`, config `84cdfbc5b45d`.

| Metric | Value |
|---|---|
| papers | 47 |
| papers_failed | 0 |
| references | 2043 |
| gold_dois | 1757 |
| correct | 1685 |
| wrong | 21 |
| abstained | 46 |
| missed_by_parser | 5 |
| precision | 0.9877 |
| recall | 0.959 |
| f1 | 0.9731 |
| precision_no_doi_in_input | 0.9865 |
| recall_no_doi_in_input | 0.9288 |
| abstained_top_candidate_correct | 0.2174 |
| ece | 0.0128 |
| refs_with_api_errors | 2 |
| parse_ref_recall | 0.9912 |
| parse_ref_precision | 0.9907 |
| parse_title_accuracy | 0.9787 |
| parse_first_author_accuracy | 0.9718 |
| parse_year_accuracy | 0.9803 |
| parse_venue_accuracy | 0.9196 |
| parse_doi_accuracy | 0.5331 |
| resolve_seconds_p50 | 13.659 |
| resolve_seconds_p95 | 58.758 |
| parse_seconds_p50 | 0.0 |
| parse_seconds_p95 | 0.0 |
| api_calls.crossref.lookup | 2 |
| api_calls.crossref.search | 3 |
| api_calls.openalex.lookup | 37 |
| cache_hit_rate | 0.9902 |
| api_errors | 2 |
| api_errors.crossref.lookup.301 | 2 |
| openalex_searches_per_paper | 23.0426 |
| openalex_cost_usd_per_paper | 0.023 |
| llm_cost_usd_per_paper | 0.001277 |
| llm_calls | 195 |
| llm_failed_calls | 15 |
| llm_seconds_per_call_p50 | 1.37 |

## Calibration (scorable matches)

| Confidence | N | Mean confidence | Accuracy |
|---|---|---|---|
| 0.00-0.60 | 14 | 0.5633 | 1.0 |
| 0.60-0.70 | 8 | 0.6413 | 0.625 |
| 0.70-0.80 | 12 | 0.7541 | 0.9167 |
| 0.80-0.90 | 35 | 0.8565 | 0.9714 |
| 0.90-0.95 | 67 | 0.9277 | 1.0 |
| 0.95-1.00 | 1570 | 0.9929 | 0.9898 |
