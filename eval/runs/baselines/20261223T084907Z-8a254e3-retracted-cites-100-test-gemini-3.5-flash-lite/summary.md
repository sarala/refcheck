# Eval run 20261223T084907Z-8a254e3-retracted-cites-100-test-gemini-3.5-flash-lite

Set `retracted-cites-100`, split `test`, model `gemini-3.5-flash-lite`, prompt `citation_context.json` v2, commit `8a254e3`.

| Metric | Value |
|---|---|
| cases | 59 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| cases_gold_unclear | 5 |
| accuracy | 0.9259 |
| macro_f1 | 0.8929 |
| critical_precision | 1.0 |
| critical_recall | 0.7143 |
| relies_precision | 0.9091 |
| relies_recall | 1.0 |
| input_tokens_per_case | 1094.7 |
| output_tokens_per_case | 125.3 |
| cost_usd_per_1000_cases | 0.6417 |
| seconds_per_call_p50 | 2.6 |
| seconds_per_call_p95 | 6.41 |
| llm_calls | 68 |
| llm_cache_hits | 0 |
| llm_failed_calls | 9 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| critical | background | 2 |
| critical | discusses_retraction | 10 |
| critical | methods_or_data | 1 |
| critical | supports_claim | 1 |
| relies | background | 15 |
| relies | methods_or_data | 5 |
| relies | supports_claim | 20 |
| unclear | background | 1 |
| unclear | supports_claim | 4 |
