# Eval run 20261215T205445Z-a62d992-synthetic-injection-dev

Set `synthetic-injection`, split `dev`, commit `a62d992`, checks config `2026-12-15`.

| Metric | Value |
|---|---|
| cases | 70 |
| cases_failed | 0 |
| c1_retracted_recall | 0.9667 |
| c2_fabricated_recall | 0.9333 |
| c2_wrong_doi_recall | 1.0 |
| c3_self_citation_recall | 1.0 |
| c4_journal_stacking_recall | 1.0 |
| c4_stacking_off_topic_share | 1.0 |
| c5_author_retractions_recall | 1.0 |
| c3_false_positive_rate | 0.1 |
| c4_false_positive_rate | 0.1 |
| c5_flags_per_control | 0.4 |
| c1_flags_per_control | 0.0 |
| c2_flags_per_control | 0.5 |
| control_self_citation_share_median | 0.025 |
| control_journal_max_share_median | 0.1138 |
| seconds_per_case_p50 | 0.21 |
| seconds_per_case_p95 | 0.55 |
| api_calls | 14 |
| cache_hit_rate | 0.9988 |
| api_errors | 14 |
| openalex_cost_usd_per_case | 0.0 |

## By injection

| Injection | Cases | Injected | Detected | Recall |
|---|---|---|---|---|
| control | 10 | 0 | 0 | n/a |
| retracted | 10 | 30 | 29 | 0.9667 |
| fabricated | 10 | 30 | 28 | 0.9333 |
| wrong_doi | 10 | 20 | 20 | 1.0 |
| self_citation | 10 | 10 | 10 | 1.0 |
| journal_stacking | 10 | 10 | 10 | 1.0 |
| author_retractions | 10 | 10 | 10 | 1.0 |
