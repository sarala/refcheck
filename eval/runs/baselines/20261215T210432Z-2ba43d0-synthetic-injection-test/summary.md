# Eval run 20261215T210432Z-2ba43d0-synthetic-injection-test

Set `synthetic-injection`, split `test`, commit `2ba43d0`, checks config `2026-12-15`.

| Metric | Value |
|---|---|
| cases | 70 |
| cases_failed | 0 |
| c1_retracted_recall | 1.0 |
| c2_fabricated_recall | 1.0 |
| c2_wrong_doi_recall | 1.0 |
| c3_self_citation_recall | 1.0 |
| c4_journal_stacking_recall | 1.0 |
| c4_stacking_off_topic_share | 0.9 |
| c5_author_retractions_recall | 1.0 |
| c3_false_positive_rate | 0.0 |
| c4_false_positive_rate | 0.0 |
| c5_flags_per_control | 0.6 |
| c1_flags_per_control | 0.1 |
| c2_flags_per_control | 0.2 |
| control_self_citation_share_median | 0.1 |
| control_journal_max_share_median | 0.1379 |
| seconds_per_case_p50 | 0.19 |
| seconds_per_case_p95 | 0.23 |
| api_calls | 0 |
| cache_hit_rate | 1.0 |
| api_errors | 0 |
| openalex_cost_usd_per_case | 0.0 |

## By injection

| Injection | Cases | Injected | Detected | Recall |
|---|---|---|---|---|
| control | 10 | 0 | 0 | n/a |
| retracted | 10 | 30 | 30 | 1.0 |
| fabricated | 10 | 30 | 30 | 1.0 |
| wrong_doi | 10 | 20 | 20 | 1.0 |
| self_citation | 10 | 10 | 10 | 1.0 |
| journal_stacking | 10 | 10 | 10 | 1.0 |
| author_retractions | 10 | 10 | 10 | 1.0 |
