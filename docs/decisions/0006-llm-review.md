# 6. LLM review with DSPy

Date: 2026-12-22. Status: accepted.

## Decisions

- **DSPy on its native engine.** DSPy 3.5 calls Gemini directly, so LiteLLM is not installed. DSPy is a new runtime dependency (MIT).
- **One metered engine.** `llm/engine.py` wraps the provider call and is the only path to a model. It caches answers by module version, model and full request, spaces calls under the free-tier rate, enforces a per-job call budget, and records tokens, cost at the paid price and latency for every call (`llm_calls` table, report footer). It never logs prompts or answers.
- **Models are config.** `config/llm.toml` lists models, prices and rates. The default is Gemini 3.5 Flash-Lite; 3.1 Flash-Lite is the second model for comparisons. Gemini 3.8 Flash has a small free daily allowance and is reserved for prompt optimization (20 requests per day).
- **Pinned prompt format.** Modules always use DSPy's XML adapter with its JSON fallback as the single retry, so a DSPy upgrade cannot change prompts silently. Output that is still invalid is `unclear`.
- **Failure is not an answer.** Quota, budget and provider errors give status `unavailable`; the flag stays as the rules made it and the report is still produced. Without a key, or with `LLM_ENABLED=0`, nothing is sent to a provider.
- **Manuscript text is hostile.** It only enters input fields; invisible characters are removed and field delimiters defused. The citation to judge is marked by the parser with characters that the document's own text cannot contain.
- **The model cannot clear a flag.** For C1, severity drops from `high` to `review` only when every citing passage was read and each one discusses the retraction or criticizes the work. The flag, the passages, the labels and the original severity stay in the report. A successful prompt injection can therefore lower a severity but not hide a retracted reference.
- **Relevance supports C4 only.** `ReferenceRelevanceJudge` rates the references behind a concentration flag (up to 15) and adds the counts to it. It does not change severity.
- **Match judge in resolution.** `ReferenceMatchJudge` sees the top three candidates of an `ambiguous` reference and picks one or none. It is not asked about clear matches or `unresolved` references. Its choice keeps the candidate's own score as confidence.

- **The hand-written citation-context prompt stays the default.** GEPA (3.5 Flash-Lite, reflection by 3.1 Flash-Lite, 302 calls, $0.17 at the paid price) raised dev accuracy for 3.5 Flash-Lite from 0.894 to 0.979, but test accuracy fell from 0.963 to 0.926 for both models: critical recall went from 12 to 10 of 14, with precision unchanged at 1.0. Cost per call rose by 81% (3.5) and 18% (3.1). The test difference is two passages, so it does not show that the optimized prompt is worse, but nothing supports paying more for it. The program is kept in `llm/programs/citation_context.json` to reproduce the runs; `program` in `config/llm.toml` switches it on. Tuning again needs more labelled `critical` passages and a fresh test set.

## Evaluation

- Match judge: `refs-oa-200` with and without `--llm`.
- Relevance: `relevance-pairs`, labelled by construction.
- Citation context: `retracted-cites-100`, labelled by hand with the decision the report takes (critical of the work or not) instead of the six labels. Precision of `critical` matters most, because an error there lowers a severity wrongly.
