# Costs

Target: zero ongoing cost. Every service stays inside a free tier.

| Service | Used from | Free allowance | Current use |
|---|---|---|---|
| GitHub Actions | M0 | Unlimited minutes on public repos (2,000 a month while private) | CI on each PR |
| Crossref REST API | M1 | Free, no key. Polite pool with `mailto`: 10 lookups/s, 3 queries/s, 3 concurrent | About one query per reference, cached 30 days |
| Europe PMC REST API | M2 | Free, no key | Benchmark set build only (search and JATS full text) |
| GitHub Actions cache | M2 | 10 GB per repository | Eval API and GROBID cache |
| OpenAlex API | M1 | Free key with $1/day budget. Lookups free, search $0.001 per call | About one search per reference ($0.05 for a 50-reference paper), capped at 150 per job, cached 30 days |

Later milestones add Cloud Run, Cloud Tasks, Cloud Storage, Neon, Upstash and Gemini (see SPEC section 4).
