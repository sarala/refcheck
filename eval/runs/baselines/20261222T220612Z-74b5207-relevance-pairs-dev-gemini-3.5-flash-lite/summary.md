# Eval run 20261222T220612Z-74b5207-relevance-pairs-dev-gemini-3.5-flash-lite

Set `relevance-pairs`, split `dev`, model `gemini-3.5-flash-lite`, prompt `hand-written` v1, commit `74b5207`.

| Metric | Value |
|---|---|
| cases | 92 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| accuracy | 1.0 |
| macro_f1 | 1.0 |
| relevant_precision | 1.0 |
| relevant_recall | 1.0 |
| unrelated_precision | 1.0 |
| unrelated_recall | 1.0 |
| own_references_tangential_share | 0.2609 |
| input_tokens_per_case | 986.4 |
| output_tokens_per_case | 100.3 |
| cost_usd_per_1000_cases | 0.5467 |
| seconds_per_call_p50 | 2.85 |
| seconds_per_call_p95 | 7.42 |
| llm_calls | 104 |
| llm_cache_hits | 0 |
| llm_failed_calls | 11 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| relevant | relevant | 34 |
| relevant | tangential | 12 |
| unrelated | unrelated | 46 |
