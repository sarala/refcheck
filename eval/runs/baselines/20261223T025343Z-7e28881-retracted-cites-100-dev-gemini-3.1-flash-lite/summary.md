# Eval run 20261223T025343Z-7e28881-retracted-cites-100-dev-gemini-3.1-flash-lite

Set `retracted-cites-100`, split `dev`, model `gemini-3.1-flash-lite`, prompt `hand-written` v1, commit `7e28881`.

| Metric | Value |
|---|---|
| cases | 51 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| cases_gold_unclear | 4 |
| accuracy | 0.9362 |
| macro_f1 | 0.93 |
| critical_precision | 0.8824 |
| critical_recall | 0.9375 |
| relies_precision | 0.9667 |
| relies_recall | 0.9355 |
| input_tokens_per_case | 766.6 |
| output_tokens_per_case | 179.9 |
| cost_usd_per_1000_cases | 0.4615 |
| seconds_per_call_p50 | 2.54 |
| seconds_per_call_p95 | 6.68 |
| llm_calls | 51 |
| llm_cache_hits | 0 |
| llm_failed_calls | 0 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| critical | background | 1 |
| critical | contrasts_or_critiques | 1 |
| critical | discusses_retraction | 14 |
| relies | background | 4 |
| relies | contrasts_or_critiques | 2 |
| relies | methods_or_data | 1 |
| relies | supports_claim | 24 |
| unclear | contrasts_or_critiques | 1 |
| unclear | supports_claim | 3 |
