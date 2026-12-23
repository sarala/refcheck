# Costs

Target: zero ongoing cost. Every service stays inside a free tier.

| Service | Used from | Free allowance | Current use |
|---|---|---|---|
| GitHub Actions | M0 | Unlimited minutes on public repos (2,000 a month while private) | CI on each PR |
| Crossref REST API | M1 | Free, no key. Polite pool with `mailto`: 10 lookups/s, 3 queries/s, 3 concurrent | About one query per reference, cached 30 days |
| Europe PMC REST API | M2 | Free, no key | Benchmark set build only (search and JATS full text) |
| GitHub Actions cache | M2 | 10 GB per repository | Eval API and GROBID cache |
| OpenAlex API | M1 | Free key with $1/day budget. Lookups free, list (filter) $0.0001, search $0.001 per call | About one search per reference ($0.05 for a 50-reference paper), capped at 150 per job, cached 30 days. M3 adds one free lookup per matched reference and one list call per job |
| doi.org REST API | after M5 | Free, no key | One lookup per cited DOI that neither Crossref nor OpenAlex has, cached 1 day |
| Retraction Watch data | M3 | Free CSV from Crossref (gitlab.com/crossref/retraction-watch-data) | About 70 MB in Postgres once loaded (Neon free plan), and in the eval cache |
| Gemini API (Google AI Studio) | M4 | Free tier: limits per model and per day, shown in AI Studio. Google may use the data, so open access papers only | At most 60 calls per manuscript, answers cached 30 days. Rates in `config/llm.toml` stay under the free tier; at the limit the report falls back to rules only |
| Cloud Run | M5 | 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests a month | At most 176,400 vCPU-seconds if all 140 monthly checks ran into every timeout once (1,260 each), and 277,200 GiB-seconds (1,980 each). Page views of the API come on top |
| Cloud Run jobs | M5 | 240,000 vCPU-seconds and 450,000 GiB-seconds a month | Daily purge and weekly Retraction Watch reload, a few minutes each |
| Cloud Tasks | M5 | 1 million operations a month | A few per check |
| Cloud Scheduler | M5 | 3 jobs per billing account | 2 |
| Cloud Storage | M5 | 5 GB in US regions | At most 1.4 GB (10 checks a day, 20 MB, 7 days) |
| Artifact Registry | M5 | 0.5 GB | Two images of about 170 MB that share most layers. Vulnerability scanning is billed per image, so its API stays off |
| Secret Manager | M5 | 6 active secret versions | 5 |
| Cloud Logging and Trace | M5 | 50 GiB of logs per project, 2.5 million spans a month | Well below 1% |
| Network egress | M5 | 1 GiB a month within North America | Mostly the weekly Retraction Watch reload into Neon, about 70 MB each |
| Neon Postgres | M5 | 1 GB storage, 100 compute-hours and 5 GB transfer a month | Retraction Watch tables plus 7 days of results. Suspends when idle |
| Upstash Redis | M5 | 500,000 commands a month, 256 MB | A few hundred commands per check |

Google Cloud allowances are per billing account, so other projects on the same account share them. Sources: the providers' pricing pages, December 2026.

## What limits spending

- `config/service.toml` caps checks per day and per month. The caps are counted in the database.
- Every service scales to zero and runs at most one instance. The checks queue runs one check at a time.
- The site is closed to the public unless the `demo` workflow opens it, for at most 24 hours at a time. Requests refused by Cloud Run's access check are not billed.
- A Google Cloud spend cap switches Cloud Run off for the rest of the month at $5. It counts list prices before the free tier, whose allowance is worth about $6 (CPU $4.32, memory $0.90, requests $0.80), so it triggers around the point where charges would begin. Checks alone stay under it: the 140-check worst case is $4.93.
- A $5 monthly budget on the whole project emails at 50, 90 and 100 percent. It only warns.

**Remaining exposure:** only while the demo is on. A flood of page views uses up requests faster than CPU time, and the free requests are worth only $0.80, so such a month could cost up to about $4 before the cap triggers. Google bills usage that arrives before enforcement takes effect and publishes no delay for Cloud Run; with one instance, a flood costs roughly $1 an hour (estimate).
