# Eval run 20261223T084909Z-8a254e3-retracted-cites-100-dev-gemini-3.1-flash-lite

Set `retracted-cites-100`, split `dev`, model `gemini-3.1-flash-lite`, prompt `citation_context.json` v2, commit `8a254e3`.

| Metric | Value |
|---|---|
| cases | 51 |
| cases_unavailable_failed | 0 |
| invalid_output_failed | 0 |
| cases_gold_unclear | 4 |
| accuracy | 0.9574 |
| macro_f1 | 0.951 |
| critical_precision | 0.9333 |
| critical_recall | 0.9333 |
| relies_precision | 0.9688 |
| relies_recall | 0.9688 |
| input_tokens_per_case | 1082.6 |
| output_tokens_per_case | 174.3 |
| cost_usd_per_1000_cases | 0.5321 |
| seconds_per_call_p50 | 3.19 |
| seconds_per_call_p95 | 6.64 |
| llm_calls | 52 |
| llm_cache_hits | 0 |
| llm_failed_calls | 1 |

## Gold and predicted labels

| Gold | Predicted | N |
|---|---|---|
| critical | background | 1 |
| critical | discusses_retraction | 14 |
| relies | background | 9 |
| relies | contrasts_or_critiques | 1 |
| relies | methods_or_data | 1 |
| relies | supports_claim | 21 |
| unclear | background | 3 |
| unclear | supports_claim | 1 |
