# Eval run 20261223T030027Z-7e28881-retracted-cites-100-test-gemini-3.5-flash-lite

Set `retracted-cites-100`, split `test`, model `gemini-3.5-flash-lite`, prompt `hand-written` v1, commit `7e28881`.

| Metric | Value |
|---|---|
| cases | 59 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| cases_gold_unclear | 5 |
| accuracy | 0.963 |
| macro_f1 | 0.9493 |
| critical_precision | 1.0 |
| critical_recall | 0.8571 |
| relies_precision | 0.9524 |
| relies_recall | 1.0 |
| input_tokens_per_case | 778.7 |
| output_tokens_per_case | 48.2 |
| cost_usd_per_1000_cases | 0.3542 |
| seconds_per_call_p50 | 1.29 |
| seconds_per_call_p95 | 3.57 |
| llm_calls | 60 |
| llm_cache_hits | 0 |
| llm_failed_calls | 1 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| critical | contrasts_or_critiques | 1 |
| critical | discusses_retraction | 11 |
| critical | methods_or_data | 1 |
| critical | supports_claim | 1 |
| relies | background | 11 |
| relies | methods_or_data | 5 |
| relies | supports_claim | 24 |
| unclear | supports_claim | 5 |
