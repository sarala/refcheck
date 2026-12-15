# RefCheck: a manuscript reference integrity checker

**Status:** spec v1, December 2026
**Owner:** Sarala
**Purpose:** a portfolio project that does, on open data, what a publisher-facing research integrity service does: take a submitted manuscript, check its references and its authors, and return an evidence-backed report that an editor can act on. It is built to show production engineering, LLM pipelines with a real evaluation harness, and entity linking across scholarly data.

> Working name only. Rename freely.

## 0. Constraints (these override anything else in this spec)

1. **Nothing runs on the owner's computer.** Code is written by Claude Code on the web (claude.ai/code) against a GitHub repo. Tests and integration tests run in GitHub Actions. Deployment runs from GitHub Actions. One-time cloud setup is done in the Google Cloud console and Cloud Shell, both in the browser.
2. **Google Cloud, not AWS.** The job ad lists Cloud Run, Cloud Tasks, Vertex AI and BigQuery; AWS appears only as Lambda.
3. **Zero ongoing cost.** Every hosted piece must sit inside a free tier and scale to zero when idle. A $5 GCP budget alert is required. If a design choice would cost money every month, pick the free option or make the feature optional and off by default.
4. **Stay on the job ad's stack** (Python, FastAPI, REST, SQL, Docker, GCP, Redis, DSPy, GROBID, Gemini/OpenAI). Matching it is the point of the project.

---

## 1. Problem

Editors and research integrity teams at publishers receive more submissions than they can check by hand. Common problems that are hard to spot by reading:

- The manuscript cites **retracted papers** as supporting evidence, or cites papers with an expression of concern.
- The reference list contains **references that do not exist** (fabricated, or hallucinated by an LLM) or that do not match what they claim to be.
- **Inappropriate citation practices**: heavy self-citation, citation stacking (many references to one journal or one small group of authors), or references that have nothing to do with the manuscript's topic.
- One or more **authors have a retraction history** that an editor would want to know about.

RefCheck does not decide whether a manuscript is fraudulent. It produces **signals with evidence and a confidence**, so a human can decide quickly.

## 2. Users and the main flow

- **Editor or integrity analyst** (primary): uploads a PDF or receives a report through their submission system, reads flags, follows evidence links.
- **Submission platform** (integration client): sends manuscripts by API and receives the result by webhook.
- **Engineer** (Sarala): runs the eval harness to measure every change.

Main flow:

1. Client `POST`s a manuscript PDF (or structured JSON of title, authors and references).
2. API stores it, returns `202 Accepted` with a job id, and enqueues processing.
3. Worker runs the pipeline (section 4) stage by stage, saving results per stage.
4. Client polls `GET /v1/checks/{id}` or receives a webhook when done.
5. Report is available as JSON and as a simple HTML page.

## 3. Scope

### In scope for the MVP

- PDF parsing with GROBID: header (title, authors, affiliations, ORCIDs where present), reference list, and the in-text citation contexts for each reference.
- Reference resolution to DOIs and OpenAlex work ids, with a confidence score and match explanation.
- Manuscript author resolution to OpenAlex author ids (and ORCID when available).
- Five checks (section 5): retracted or flagged references, unresolvable references, self-citation, citation concentration, and author retraction history.
- One LLM-based check: citation context classification for flagged references, plus a topical relevance check.
- REST API with API-key auth, async jobs, webhooks.
- Evaluation harness with benchmark sets and before/after comparison of accuracy, latency and cost.
- Docker images built in GitHub Actions and deployed to Cloud Run on GCP, all inside free tiers.

### Out of scope (say so in the README)

- Image manipulation detection, plagiarism or text-similarity checks, paper mill text classifiers.
- Any claim of misconduct. The UI and API language is "signal", "flag", "needs review", never "fraud".
- Proprietary data (Dimensions, Web of Science, Scopus). Everything uses open data so anyone can run it.

## 4. Architecture

```
            ┌──────────────┐   POST /v1/checks    ┌────────────────┐
 client ───▶│  FastAPI API │────── enqueue ──────▶│  Cloud Tasks    │
            │  (Cloud Run, │◀── GET status/report │  queue          │
            │  scale to 0) │                      └───────┬────────┘
            └──────┬───────┘                              │ HTTP push
                   ▼                                      ▼
             ┌───────────┐                          ┌──────────────┐
             │ Postgres  │◀──── stage results ──────│ Worker       │
             │ (Neon     │                          │ (Cloud Run,  │
             │ free tier)│                          │  scale to 0) │
             └───────────┘                          └──┬───┬───┬───┘
                               ┌───────────────────────┘   │   └──────────────┐
                               ▼                           ▼                  ▼
                        GROBID service            Resolvers + cache      LLM via DSPy
                        (Cloud Run, scale         Crossref, OpenAlex,    Gemini Flash via
                        to 0, image pulled        Retraction Watch data  AI Studio free tier
                        from Docker Hub)          Redis cache (Upstash   (OpenAI / Claude /
                                                  free tier)             Vertex optional)
```

In tests and in a `DEV_INLINE=1` mode, the API runs the pipeline in-process instead of through Cloud Tasks, so no queue is needed to develop.

### Pipeline stages

Each stage is a pure-ish function with typed input and output (Pydantic models), saved to the `stage_results` table with timing, so a failed job can resume from the last good stage and the eval harness can run stages on their own.

| # | Stage | Input | Output |
|---|---|---|---|
| 1 | `parse` | PDF bytes | `ParsedManuscript`: header, authors, `RawReference[]`, citation contexts |
| 2 | `resolve_references` | `RawReference[]` | `ResolvedReference[]` with DOI, OpenAlex id, confidence, method, candidates considered |
| 3 | `resolve_authors` | authors + affiliations | `ResolvedAuthor[]` with OpenAlex author id, ORCID, confidence |
| 4 | `enrich` | resolved ids | retraction status, update notices, authorships, venue, topics |
| 5 | `checks` | everything above | `Flag[]` from rule-based checks |
| 6 | `llm_review` | flagged references + contexts | context class, relevance judgment, rationale |
| 7 | `report` | all of the above | `Report` JSON and HTML |

### Tech stack

| Piece | Choice | Free tier it relies on (check current terms) |
|---|---|---|
| Language and API | Python 3.12, FastAPI, Pydantic v2, httpx (async), SQLAlchemy 2 + Alembic | n/a |
| Database | **Neon Postgres** free plan | 1 GB storage per project, 100 compute-hours a month, suspends after 5 minutes idle |
| Cache | **Upstash Redis** free tier, via `redis-py` over TLS. Cache behind an interface with an in-memory fallback, so Redis is never required to run. | 500K commands a month, 256 MB |
| Queue | **Cloud Tasks**, HTTP push to the worker service | first 1M operations a month free |
| Compute | **Cloud Run** for api, worker and grobid, `min-instances=0`, `max-instances=1` or `2`, region `us-central1` | monthly free allowance of vCPU-seconds, GiB-seconds and requests |
| PDF parsing | **GROBID**, CRF-only image, deployed to Cloud Run straight from Docker Hub (no image storage cost), 2 vCPU, 4 GiB | Cloud Run free allowance; parse results are cached so each PDF is parsed once |
| LLM | **DSPy** for all calls. Primary: a **Gemini Flash or Flash-Lite model via the Google AI Studio free tier**. Provider and model are config, so OpenAI, Claude or Vertex AI can be swapped in. | free tier with daily request limits; free-tier data may be used by Google to improve its products (see section 10) |
| PDF storage | Cloud Storage bucket in `us-central1`, lifecycle rule deletes objects after 7 days | 5 GB a month free in US regions |
| Secrets | Secret Manager | a few active secrets free |
| Images | Artifact Registry for the app image only, with a cleanup policy keeping the last 2 images | 0.5 GB storage free |
| CI/CD | GitHub Actions in a **public** repo, with service containers for Postgres, Redis and GROBID in integration tests | free for public repos |
| Analytics (optional, off by default) | BigQuery for eval runs and Retraction Watch analysis | 10 GB storage and 1 TB queries a month free |
| Tooling | `uv`, `ruff`, `mypy --strict` on `src/`, `pytest`, `pytest-recording` (VCR cassettes), OpenTelemetry to Cloud Trace, structured JSON logs to Cloud Logging | Cloud Trace and Logging free allowances |

### Data sources (all open)

| Source | Used for | Notes |
|---|---|---|
| GROBID | PDF to TEI XML: header, references, citation contexts | Hosted on Cloud Run (and as a service container in CI). Cache TEI output in Postgres keyed by the PDF's SHA-256. Use `processFulltextDocument` with `consolidateHeader=0`, `consolidateCitations=0` so resolution stays in our code and is measurable. |
| Crossref REST API | DOI lookup, bibliographic search (`query.bibliographic`), retraction and correction notices in `update-to` | Retraction Watch records are in the Crossref API with `source: retraction-watch`. Use the polite pool: set a `mailto` from config, never hardcode it. |
| Retraction Watch dataset | Bulk retraction lookup by DOI, and author retraction history by name | CSV in `gitlab.com/crossref/retraction-watch-data`, updated each working day. Load into Postgres with a daily job. |
| OpenAlex API | Work search and lookup, `is_retracted`, authorships, author profiles, topics, venues | API key required for real use, free key has a daily budget (about $1/day as of late 2026). Cache aggressively; budget per job. |
| ORCID public API (optional) | Confirm author identity when ORCID is in the manuscript | |
| ROR (optional) | Normalize affiliations to help author disambiguation | Good place to show ontology/entity-linking skill. |

## 5. Checks

Every flag has: `check_id`, `severity` (`info`, `review`, `high`), `confidence` (0 to 1), `summary` (one plain sentence), `evidence` (links and ids), and `explanation` (how it was computed). Thresholds live in a versioned config file, not in code.

### C1. Retracted or flagged references
- For each resolved reference, look up retraction, expression of concern, and correction status from Crossref `update-to`, the local Retraction Watch table, and OpenAlex `is_retracted`. Record which sources agree.
- Severity: `high` if retracted and the retraction date is before the manuscript date; `review` for expression of concern or retraction after submission date.
- The LLM step (C6) then classifies how the paper is cited, which removes the common false positive where a manuscript cites a retracted paper *to discuss its retraction*.

### C2. Unresolvable or mismatched references
- Reference has no confident match in Crossref or OpenAlex, or has a DOI whose metadata disagrees with the reference text (different title, year, or authors).
- This catches fabricated and LLM-hallucinated references and wrong DOIs. Report the closest candidates found so the editor can see why.

### C3. Self-citation
- Share of references with at least one author matching a manuscript author (by OpenAlex author id, with ORCID or name plus coauthor overlap as fallback).
- Compare with a baseline per field (from OpenAlex topic of the manuscript). MVP can use a fixed threshold plus the field median computed once from a sample and stored in config.

### C4. Citation concentration (stacking)
- Share of references to a single journal, to a single author (not a manuscript author), and to a small connected group of authors.
- Flag when shares exceed thresholds and when the concentrated venue or author group has no topical overlap with the manuscript.

### C5. Author retraction history
- For each resolved manuscript author, list their retracted works (OpenAlex authorship plus Retraction Watch author names).
- Name-only matches are shown separately with lower confidence. Never present a name-only match as fact. This is where author disambiguation quality matters most.

### C6. LLM review (DSPy modules)
- `CitationContextClassifier`: given the citing sentence(s) and the cited work's metadata, classify as `supports_claim`, `background`, `contrasts_or_critiques`, `discusses_retraction`, `methods_or_data`, `unclear`. Used on C1 flags.
- `ReferenceRelevanceJudge`: given the manuscript title and abstract and a cited work's title and abstract, rate topical relevance (`relevant`, `tangential`, `unrelated`). Used to support C4 and to flag clusters of unrelated references.
- `ReferenceMatchJudge` (used in stage 2, not a check): decides between the top resolution candidates when string scores are ambiguous.
- Each module returns a rationale that goes into the report. Output is validated against the Pydantic schema; invalid output is retried once, then marked `unclear`.

## 6. Entity linking (the differentiator)

Reference and author resolution is where accuracy is won or lost, and it plays to Sarala's background building ontology mapping and search tools for curators. Build it as a clear, inspectable pipeline:

1. **Normalize**: clean GROBID output, split author strings, normalize journal titles and abbreviations, Unicode and diacritics.
2. **Exact keys**: DOI, PMID, arXiv id present in the reference. Verify the metadata still agrees.
3. **Candidate generation**: Crossref `query.bibliographic` and OpenAlex title search, top k from each, merged and deduplicated.
4. **Scoring**: features such as title similarity (token set ratio), first author surname match, year difference, venue similarity, page/volume match. Start with a hand-weighted score; later fit a logistic regression on the benchmark gold.
5. **Adjudication**: if the top score is in an ambiguous band, call `ReferenceMatchJudge`. If below the floor, mark unresolved.
6. **Explain**: store every candidate, its features and the decision path, so the report and the eval harness can show why.

Author resolution follows the same pattern: ORCID if present, else candidates from OpenAlex by name, scored by affiliation (normalized via ROR), coauthor overlap with the other manuscript authors, and topic overlap with the manuscript.

## 7. Evaluation harness

The job ad asks for measuring "accuracy, latency and cost against benchmark sets before and after each change". This is the core of the project; build it in the first two weeks, not at the end.

### Benchmark sets (stored under `eval/datasets/`, versioned, with a datasheet each)

| Set | How to build it | Gold labels |
|---|---|---|
| `refs-oa-200` | 200 open access papers (PMC OA, arXiv, PLOS) with PDFs available. Parse with GROBID. | OpenAlex `referenced_works` and Crossref reference DOIs for each paper. Gives resolution precision and recall with no hand labelling. |
| `retracted-cites-100` | OA papers that cite at least one retracted work (OpenAlex filter on works citing works with `is_retracted:true`). | Which references are retracted (automatic). Hand-label the citation context class for about 100 contexts. |
| `synthetic-injection` | Take clean reference lists and inject: fabricated references, LLM-generated fake references, retracted references, self-citation and journal stacking at known rates. | Known by construction. Tests C2 to C4 recall and the thresholds. |
| `authors-50` | 50 manuscript authors, including common names and authors with known retractions. | Hand-checked OpenAlex author ids. |

Keep a frozen `dev` split for tuning DSPy optimizers and a `test` split that is only used for reported numbers.

### Metrics
- **Accuracy**: per stage and per check, precision, recall and F1; resolution accuracy at the top candidate; calibration of confidence (reliability plot).
- **Latency**: p50 and p95 per stage and end to end, from stored timings.
- **Cost**: LLM input and output tokens and dollar cost per manuscript (price table in config), plus external API call counts and cache hit rate.

### Workflow
- `make eval SET=refs-oa-200 SPLIT=test` writes `eval/runs/<timestamp>-<git-sha>/results.json` and `summary.md`.
- `make eval-compare BASE=<run> HEAD=<run>` produces a diff table (metric, before, after, change) that gets pasted into the PR description.
- CI runs a small smoke subset (10 manuscripts, recorded API responses, LLM calls replayed from cache) on every PR and fails if F1 drops more than a set tolerance or cost per manuscript rises more than 20 percent.
- Full eval runs are a manually triggered GitHub Actions workflow (`workflow_dispatch`), not something run on a laptop. Results are committed to `eval/runs/baselines/` or uploaded as a workflow artifact.
- To stay free: cache GROBID output by PDF hash, cache Crossref/OpenAlex responses, and cache LLM responses keyed by (module version, model, input hash) so re-runs only pay for what changed. Throttle LLM calls to stay under the Gemini free-tier rate limits, and let a run resume where it stopped if it hits the daily limit.
- "Cost" in the reports is still computed at the provider's paid price per token, so the numbers mean something to an employer even though the free tier is used.
- Optional: load runs into BigQuery and add a small dashboard of metrics over time.

## 8. API

All endpoints under `/v1`, JSON, API-key auth in `Authorization: Bearer <key>`, OpenAPI docs generated by FastAPI.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/checks` | Multipart PDF or JSON body. Optional `callback_url`, `external_id`, `Idempotency-Key` header. Returns `202` with `{id, status}`. |
| `GET` | `/v1/checks/{id}` | Status and stage progress. |
| `GET` | `/v1/checks/{id}/report` | Report JSON. `?format=html` for the HTML view. |
| `GET` | `/v1/checks/{id}/references` | Resolved references with candidates and explanations (for debugging and the UI). |
| `DELETE` | `/v1/checks/{id}` | Delete manuscript and derived data. |
| `GET` | `/healthz`, `/readyz` | Liveness and readiness (readiness checks DB, Redis, GROBID). |

Webhooks: on completion, `POST` the report summary to `callback_url`, signed with HMAC-SHA256 in a header, retried with backoff. This stands in for an integration with a manuscript submission platform.

## 9. Data model (Postgres)

- `api_clients(id, name, key_hash, created_at)`
- `checks(id, client_id, external_id, status, idempotency_key, created_at, completed_at, config_version, model_config)`
- `manuscripts(check_id, storage_uri, sha256, title, abstract, expires_at)` (PDF stored in a Cloud Storage bucket with a 7-day lifecycle delete rule)
- `grobid_cache(sha256, tei_xml, grobid_version, created_at)`
- `stage_results(check_id, stage, status, started_at, finished_at, output jsonb, error)`
- `references(check_id, idx, raw_text, parsed jsonb, doi, openalex_id, confidence, method, candidates jsonb)`
- `authors(check_id, idx, raw_name, orcid, openalex_author_id, confidence)`
- `flags(check_id, check_id_code, severity, confidence, summary, evidence jsonb)`
- `llm_calls(check_id, module, provider, model, input_tokens, output_tokens, cost_usd, latency_ms, cache_hit)`
- `retraction_watch(record_id, doi, title, authors, journal, retraction_date, nature, reasons, ...)` loaded from the CSV.

## 10. Security and data handling

- Manuscripts are confidential. Store them with a short retention (default 7 days, `expires_at`, purge job). Never log manuscript text.
- **Treat manuscript text as untrusted input to the LLM.** Papers have been found with hidden prompt injection text aimed at AI reviewers. Wrap manuscript content in clear delimiters, never let it change instructions or tool access, and add a test fixture with hidden injected text that must not change the output.
- Config switch per client for "no external LLM" (rule-based checks only), since some publishers will not allow manuscripts to go to third-party models.
- **Free-tier LLM data use.** Google's terms say free-tier Gemini API data may be used to improve its products. So this deployment only ever processes open access papers, and the README and demo page say "do not upload unpublished manuscripts". The README explains that a real deployment would use a paid tier or Vertex AI with no training on customer data, which is a one-line config change.
- Validate uploads: content type sniffing, size limit, page limit, timeouts on GROBID.
- API keys stored hashed; secrets from Secret Manager in prod and GitHub Actions secrets in CI. Nothing secret in the repo.
- Dependency scanning (`pip-audit`) and container scanning in CI. Cloud Run services run with least-privilege service accounts.
- Webhook callback URLs: block private IP ranges to avoid SSRF.

## 11. Observability and operations

- OpenTelemetry traces with one span per stage and per external call; export to Cloud Trace.
- Structured logs with `check_id` on every line.
- Metrics: jobs by status, stage latency, external API errors and 429s, LLM cost per day.
- Per-job budget limits for OpenAlex calls and LLM spend; job fails gracefully with a partial report if hit.
- Runbook in `docs/runbook.md`: GROBID down, OpenAlex budget exhausted, LLM provider outage or free-tier limit reached (fall back to rule-based report), Neon or Upstash quota reached.

### Cost guardrails (required)

- GCP budget of $5 a month with email alerts at 50, 90 and 100 percent. Note that a budget alert warns but does not stop spending, so the caps below are what actually limit cost.
- Every Cloud Run service: `min-instances=0`, low `max-instances`, request timeout set. GROBID `max-instances=1`.
- Cloud Tasks queue with `max-dispatches-per-second` and `max-concurrent-dispatches` set low.
- Public demo: rate limit uploads per IP and a daily cap on checks; PDF size and page limits.
- No Cloud SQL, no always-on instances, no Cloud Build (build images in GitHub Actions), no paid LLM keys in production config.
- `docs/costs.md` lists every service, its free allowance and how close the project is to it.

## 12. Repository layout

```
refcheck/
  CLAUDE.md
  docs/
    SPEC.md               # this file
    decisions/            # short ADRs, one per significant choice
    runbook.md
  src/refcheck/
    api/                  # FastAPI routers, auth, schemas
    pipeline/             # one module per stage
    resolvers/            # crossref.py, openalex.py, retraction_watch.py, scoring.py
    checks/               # c1_retractions.py ... c5_author_history.py
    llm/                  # DSPy signatures, modules, provider config
    worker/               # task handlers (inline in dev/tests, Cloud Tasks HTTP target in prod)
    db/                   # models, alembic migrations
    report/               # JSON assembly, HTML template
  eval/
    datasets/             # benchmark sets + datasheets
    runners/              # run, compare, report
    runs/                 # results (git-ignored except baselines/)
  tests/
    unit/  integration/  fixtures/  cassettes/
  deploy/
    Dockerfile            # app image (api and worker share it)
    docker-compose.yml    # optional, for anyone who wants to run it locally; not used by the owner
    gcp-setup.sh          # one-time setup, pasted into Cloud Shell: APIs, service accounts,
                          # Workload Identity Federation, Cloud Tasks queue, budget alert
    cloudrun/             # service definitions for api, worker, grobid
  docs/costs.md           # free-tier allowances and current usage
  .github/workflows/      # ci.yml (unit + integration with service containers),
                          # eval.yml (manual full eval), deploy.yml (on merge to main)
```

## 13. Milestones (about 5 to 6 weeks solo)

Each milestone ends with something that runs, a merged PR, and an updated README.

**M0. Skeleton (2 to 3 days)**
Public GitHub repo, FastAPI app, Alembic, health checks, `POST /v1/checks` storing a PDF and running a no-op job inline (`DEV_INLINE=1`). GitHub Actions CI with ruff, mypy, pytest, and an integration job using Postgres and Redis service containers.
*Done when:* CI is green on an end-to-end test that creates a check and sees it complete. Nothing has to run on the owner's computer.

**M1. Parse and resolve (week 1 to 2)**
GROBID as a CI service container, TEI parsing into Pydantic models (unit tests use saved TEI fixtures, so they don't need GROBID), Crossref and OpenAlex clients with Redis caching and rate limiting, the entity-linking pipeline from section 6 without the LLM judge.
*Done when:* a real PDF produces a resolved reference list with confidences.

**M2. Eval harness v1 (week 2)**
Build `refs-oa-200` and `synthetic-injection`, the run and compare commands, and the first baseline numbers for resolution. Commit the baseline.
*Done when:* `make eval` prints precision, recall, latency and cost, and `make eval-compare` works.

**M3. Integrity checks (week 3)**
Retraction Watch loader, checks C1 to C5, flags in the report JSON, simple HTML report.
*Done when:* a known manuscript that cites a retracted paper produces a C1 flag with evidence links, and synthetic-injection recall is reported per check.

**M4. LLM review with DSPy (week 4)**
`CitationContextClassifier`, `ReferenceRelevanceJudge`, `ReferenceMatchJudge`, on Gemini via the AI Studio free tier. Provider switch tested with at least two models (for example Gemini Flash and Flash-Lite, both free; a paid provider only if the owner chooses to spend a few dollars). Build `retracted-cites-100` labels. Run a DSPy optimizer on the dev split and report before/after on test, including cost.
*Done when:* the PR shows a compare table: baseline vs optimized, for two providers.

**M5. Production on GCP (week 5)**
`deploy/gcp-setup.sh` for the owner to paste into Cloud Shell once. Cloud Run services (api, worker, grobid) scaled to zero, Cloud Tasks queue, Neon and Upstash connection strings in Secret Manager, deploy from GitHub Actions with Workload Identity Federation (no service account keys), tracing, webhooks with HMAC, retention purge job (Cloud Scheduler, free for up to 3 jobs), every cost guardrail from section 11.
*Done when:* a public demo URL accepts an open access PDF and returns a report; `docs/costs.md` shows the project inside every free tier; a runbook exists. First request after idle is slow (cold start of GROBID, about 30 to 60 seconds); the demo page says so.

**M6. Polish (week 6, optional)**
Author resolution improvements with ROR, calibration plots, a short write-up or blog post with the eval results, a 3-minute demo video.

**Stretch ideas:** an agentic "investigate this author" workflow that plans OpenAlex queries and writes a short dossier; BigQuery analysis of retraction patterns by field; a small TypeScript front end.

## 14. Definition of done for any change

- Tests added or updated; `make check` (ruff, mypy, pytest) passes.
- Any change to resolution, checks, prompts, or models includes an eval compare table in the PR.
- No secrets, manuscript text, or personal data in logs, fixtures, or commits. Fixtures use open access papers only.
- Docs updated: README, ADR if a significant choice was made.

---

## Appendix A. How this project maps to the job ad

| Job ad asks for | Where RefCheck shows it |
|---|---|
| Checking a manuscript for inappropriate citation practices | Checks C3 and C4, plus relevance judging in C6 |
| Authors' publication histories for retractions and integrity concerns | Check C5 and author resolution (section 6) |
| Combining bibliographic data with AI analysis of manuscripts | Open data (Crossref, OpenAlex, Retraction Watch) in place of Dimensions, plus DSPy modules |
| LLM pipelines measured for accuracy, latency and cost against benchmarks, before and after each change | Section 7: benchmark sets, `make eval-compare`, CI regression gate, compare tables in PRs |
| Services and APIs, integrations with submission platforms | Section 8: async REST API, idempotency, signed webhooks |
| Python, FastAPI, REST, SQL, Docker, public cloud | Core stack; Postgres schema; Docker images; Cloud Run on GCP |
| Desirable: Cloud Run, Vertex AI, Cloud Tasks, BigQuery, Redis, DSPy, GROBID, OpenAI and Gemini | Cloud Run, Cloud Tasks, Redis, DSPy, GROBID and Gemini used; Vertex AI, OpenAI and BigQuery are config options |
| Cost controls | Whole system runs inside free tiers, with budgets, caps and a cost report (section 11) |
| CI/CD and delivery pipelines | GitHub Actions: lint, types, tests, integration with service containers, eval gate, deploy with Workload Identity Federation |
| Taking changes through to production and owning how they behave live | Section 11: tracing, metrics, budgets, runbook, graceful degradation |
| Secure development | Section 10: confidential data handling, prompt injection defense, SSRF guard, hashed keys, scanning |
| Evaluation, monitoring and cost controls for AI features | Per-call token and cost logging, per-job budgets, provider fallback |
| Understanding model limits and data/IP risks | "No external LLM" mode, signals not verdicts, rationale on every LLM output |
| Using AI-assisted development and staying accountable | Built with Claude Code from this spec, with tests and evals as the guard rails; say so in the README |
| Experience with scholarly publishing, citation analysis, bibliometric data | 10 years at EMBL-EBI building ontology mapping and search tools; entity linking pipeline in section 6 |
