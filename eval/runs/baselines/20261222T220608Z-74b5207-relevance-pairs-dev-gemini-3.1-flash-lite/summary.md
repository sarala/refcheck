# Eval run 20261222T220608Z-74b5207-relevance-pairs-dev-gemini-3.1-flash-lite

Set `relevance-pairs`, split `dev`, model `gemini-3.1-flash-lite`, prompt `hand-written` v1, commit `74b5207`.

| Metric | Value |
|---|---|
| cases | 92 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| accuracy | 0.9891 |
| macro_f1 | 0.9891 |
| relevant_precision | 1.0 |
| relevant_recall | 0.9783 |
| unrelated_precision | 0.9787 |
| unrelated_recall | 1.0 |
| own_references_tangential_share | 0.1522 |
| input_tokens_per_case | 972.9 |
| output_tokens_per_case | 167.2 |
| cost_usd_per_1000_cases | 0.494 |
| seconds_per_call_p50 | 3.67 |
| seconds_per_call_p95 | 7.3 |
| llm_calls | 92 |
| llm_cache_hits | 0 |
| llm_failed_calls | 0 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| relevant | relevant | 38 |
| relevant | tangential | 7 |
| relevant | unrelated | 1 |
| unrelated | unrelated | 46 |
