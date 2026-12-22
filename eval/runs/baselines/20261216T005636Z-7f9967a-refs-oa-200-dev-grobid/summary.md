# Eval run 20261216T005636Z-7f9967a-refs-oa-200-dev-grobid

Set `refs-oa-200`, split `dev`, parser `grobid`, commit `7f9967a`, config `84cdfbc5b45d`.

| Metric | Value |
|---|---|
| papers | 47 |
| papers_failed | 0 |
| references | 2043 |
| gold_dois | 1757 |
| correct | 1640 |
| wrong | 13 |
| abstained | 99 |
| missed_by_parser | 5 |
| precision | 0.9921 |
| recall | 0.9334 |
| f1 | 0.9619 |
| precision_no_doi_in_input | 0.9942 |
| recall_no_doi_in_input | 0.8767 |
| abstained_top_candidate_correct | 0.4141 |
| ece | 0.0052 |
| refs_with_api_errors | 5 |
| parse_ref_recall | 0.9912 |
| parse_ref_precision | 0.9907 |
| parse_title_accuracy | 0.9787 |
| parse_first_author_accuracy | 0.9718 |
| parse_year_accuracy | 0.9803 |
| parse_venue_accuracy | 0.9196 |
| parse_doi_accuracy | 0.5331 |
| resolve_seconds_p50 | 6.709 |
| resolve_seconds_p95 | 14.606 |
| parse_seconds_p50 | 0.0 |
| parse_seconds_p95 | 0.0 |
| api_calls.crossref.lookup | 14 |
| api_calls.crossref.search | 182 |
| api_calls.openalex.lookup | 18 |
| api_calls.openalex.search | 95 |
| cache_hit_rate | 0.9274 |
| api_errors | 5 |
| api_errors.crossref.lookup.301 | 1 |
| api_errors.crossref.lookup.429 | 1 |
| api_errors.crossref.search.429 | 3 |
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
| 0.95-1.00 | 1558 | 0.993 | 0.9923 |
