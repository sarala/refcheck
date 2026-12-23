# Eval run 20261223T084911Z-8a254e3-retracted-cites-100-dev-gemini-3.5-flash-lite

Set `retracted-cites-100`, split `dev`, model `gemini-3.5-flash-lite`, prompt `citation_context.json` v2, commit `8a254e3`.

| Metric | Value |
|---|---|
| cases | 51 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| cases_gold_unclear | 4 |
| accuracy | 0.9787 |
| macro_f1 | 0.9751 |
| critical_precision | 1.0 |
| critical_recall | 0.9333 |
| relies_precision | 0.9697 |
| relies_recall | 1.0 |
| input_tokens_per_case | 1082.6 |
| output_tokens_per_case | 111.2 |
| cost_usd_per_1000_cases | 0.6027 |
| seconds_per_call_p50 | 2.29 |
| seconds_per_call_p95 | 6.49 |
| llm_calls | 60 |
| llm_cache_hits | 0 |
| llm_failed_calls | 9 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| critical | background | 1 |
| critical | discusses_retraction | 14 |
| relies | background | 12 |
| relies | supports_claim | 20 |
| unclear | background | 3 |
| unclear | supports_claim | 1 |
