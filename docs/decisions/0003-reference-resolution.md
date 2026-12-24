# 3. Reference resolution

Date: 2026-12-15. Status: accepted.

## Decisions

- **Identifiers first, verified.** DOI (Crossref, then OpenAlex for DataCite DOIs; one in neither is looked up at doi.org, see [ADR 9](0009-doi-org.md)), PMID, PMCID and arXiv id are looked up before any search. A record is accepted only if its title agrees (similarity at least 0.5) and its overall score reaches `doi_verify`. A contradicted or unregistered identifier is recorded in the decision path and the reference falls through to search, which is the input for check C2.
- **Candidates from both sources.** Crossref `query.bibliographic` on the raw reference string and OpenAlex `search` on the title, top `per_source` from each, merged by DOI (Crossref metadata wins, OpenAlex id is attached).
- **Hand-weighted score.** Title similarity (token-set blended with token-sort, so a one-word subset does not score as a match), first-author surname, year difference, venue (with NLM abbreviation matching) and volume/first page. Missing features are left out and the weights renormalized. The score is multiplied by a record-type prior so an article beats its preprint copy, peer-review reports, proceedings volume or errata. Weights, thresholds and priors are in `config/resolution.toml`; M2 replaces hand weights with a model fitted on the benchmark.
- **Three outcomes.** `matched` needs score >= `accept`, a margin over the runner-up and at least one field besides the title. `ambiguous` (between `floor` and `accept`, or a near tie) keeps the best candidate in `candidates` but no DOI; M4 sends these to `ReferenceMatchJudge`. Below `floor` is `unresolved`.
- **Confidence.** For search matches, the score. For verified identifiers, `1 - (1 - score) / 2`: the identifier halves the remaining doubt.
- **Explainability.** Each reference stores every candidate with its features, score and route, plus the decision path, in `stage_results` and in the `references` table (which adds `status` and `decision_path` to the columns in SPEC section 9).
- **HTTP.** Async httpx with per-route rate limits (Crossref polite pool when `CROSSREF_MAILTO` is set, December 2025 limits), retries with backoff on 429/5xx honouring `Retry-After`, and a read-through cache (Redis, in-memory fallback) that also caches 404s. OpenAlex searches are capped per job (`max_searches_per_job`); lookups are free. Logs carry source, route, status and latency, never query text.
- **New dependencies.** `rapidfuzz` (string similarity, MIT). `vcrpy` (dev) for cassettes, used directly so one cassette can back a module-scoped fixture. Cassettes drop auth, `mailto`, cookies and response fields the resolvers do not read.
