# Eval run 20261223T025330Z-7e28881-retracted-cites-100-dev-gemini-3.5-flash-lite

Set `retracted-cites-100`, split `dev`, model `gemini-3.5-flash-lite`, prompt `hand-written` v1, commit `7e28881`.

| Metric | Value |
|---|---|
| cases | 51 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| cases_gold_unclear | 4 |
| accuracy | 0.9149 |
| macro_f1 | 0.9078 |
| critical_precision | 0.8333 |
| critical_recall | 0.9375 |
| relies_precision | 0.9655 |
| relies_recall | 0.9032 |
| input_tokens_per_case | 766.6 |
| output_tokens_per_case | 48.6 |
| cost_usd_per_1000_cases | 0.3514 |
| seconds_per_call_p50 | 0.95 |
| seconds_per_call_p95 | 3.9 |
| llm_calls | 52 |
| llm_cache_hits | 0 |
| llm_failed_calls | 1 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| critical | contrasts_or_critiques | 1 |
| critical | discusses_retraction | 14 |
| critical | supports_claim | 1 |
| relies | background | 5 |
| relies | contrasts_or_critiques | 3 |
| relies | methods_or_data | 1 |
| relies | supports_claim | 22 |
| unclear | background | 1 |
| unclear | contrasts_or_critiques | 2 |
| unclear | supports_claim | 1 |
