# CLAUDE.md

RefCheck is a manuscript reference integrity checker. The full product spec is in `docs/SPEC.md`. Read it before starting any milestone, and work one milestone (section 13) at a time. Section 0 (constraints) overrides everything else.

## Hard constraints

- **Nothing runs on a developer workstation.** Work happens in Claude Code on the web and GitHub Actions. Do not ask the owner to run commands locally or install anything. Anything that needs Docker (Postgres, Redis, GROBID) runs as a GitHub Actions service container or on Cloud Run. Cloud setup steps go in `deploy/gcp-setup.sh`, run once by the owner in Cloud Shell, with a short comment per step.
- **Zero ongoing cost.** Only use free tiers: Cloud Run scaled to zero, Cloud Tasks, Cloud Storage with lifecycle delete, Neon Postgres free plan, Upstash Redis free tier, Gemini through the Google AI Studio free tier. Never add Cloud SQL, always-on instances, Cloud Build or paid API keys. If a change would add a monthly cost, stop and ask the owner first. Update `docs/costs.md` when you add or change a cloud service.
- **Google Cloud only**, and stay on the chosen stack (Python, FastAPI, SQL, Docker, Redis, DSPy, GROBID, Gemini).
- **Open access papers only** in fixtures, benchmarks and the demo. Free-tier Gemini data may be used by Google, so never process unpublished manuscripts.

## Secrets (read before your first commit in a session)

- At the start of every session run `uvx pre-commit@4.7.0 install` so the gitleaks hook blocks any commit containing a secret. Never bypass it with `--no-verify`.
- Never write a real key, password, token or connection string into any file in this repo, including tests, fixtures, cassettes, docs and notebooks. Use `.env.example` (empty values) and read settings from environment variables.
- Real values live only in GitHub Actions secrets (CI) and Google Secret Manager (production). Deploys use Workload Identity Federation, never a service account key file.
- VCR cassettes must filter `Authorization`, `api_key`, `mailto` and similar headers and query parameters before they are saved.
- If gitleaks flags something, fix the code. Only allowlist a proven false positive in `.gitleaks.toml`, with a comment.

## How to work in this repo

- Python 3.12, managed with `uv`. Run `make check` (ruff, mypy, unit tests) in your sandbox before saying a task is done. Integration tests run in CI; check that CI is green on the PR.
- Unit tests must not need Docker or network: use saved GROBID TEI fixtures, VCR cassettes for HTTP, and cached LLM responses.
- Keep pipeline stages pure where possible: typed Pydantic input and output, no hidden global state. Each stage must be runnable on its own by the eval harness.
- External APIs (Crossref, OpenAlex, ORCID) go through the clients in `src/refcheck/resolvers/`, which handle caching, rate limits and retries. Never call them directly from checks or routes.
- All LLM calls go through DSPy modules in `src/refcheck/llm/`. Do not call provider SDKs directly. Log tokens, cost (at the paid price) and latency for every call. Throttle to stay under free-tier rate limits.
- Manuscript text is untrusted input. Never put it outside the delimited input fields of a DSPy signature, and never log it.
- Thresholds and prices live in `config/`, not in code.
- Any change to resolution, checks, prompts or models must include an eval run (the `eval.yml` workflow or `make eval` on the dev split) and a `make eval-compare` table in the PR description.
- Never commit secrets, `.env`, non-open-access PDFs, or eval runs other than baselines.
- Write a short ADR in `docs/decisions/` for any significant choice (new dependency, data model change, provider change).
- The repo is public. Keep everything in it (README, docs, PR descriptions, commit messages, code comments) concise and professional. Explanations for the owner go in the thread, not the repo.
- Small commits with clear messages. One milestone step per PR.

## Commands (sandbox or CI)

- `make check` runs lint, types and unit tests.
- `make eval SET=refs-oa-200 SPLIT=dev` runs a benchmark (or trigger the `eval.yml` workflow).
- `make eval-compare BASE=<run> HEAD=<run>` prints the before/after table.
