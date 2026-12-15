# Security

## Keeping secrets out of this repo

No API key, password or connection string is ever committed. Several layers enforce this:

1. `.gitignore` ignores `.env` files, key files and cloud credential files.
2. `.env.example` lists every setting with empty values. It is the only env file in the repo.
3. A pre-commit hook runs [gitleaks](https://github.com/gitleaks/gitleaks) and blocks a commit that contains a secret.
4. The `secret-scan` GitHub Actions workflow runs gitleaks over the full git history on every pull request, on every push to `main` and weekly.
5. GitHub secret scanning and push protection (repo settings) block known key formats at push time.

Where real secrets live:

- **CI:** GitHub Actions secrets (Settings > Secrets and variables > Actions).
- **Production:** Google Secret Manager, read by Cloud Run at runtime.
- **Deploys:** Workload Identity Federation, so no Google service account key exists at all.

## If a secret is ever committed

Deleting it in a new commit is not enough, because it stays in git history. Revoke or rotate the key at the provider first (AI Studio, OpenAlex, Neon, Upstash, Google Cloud), then clean the history.

## Reporting a vulnerability

Please open a private security advisory on this repository rather than a public issue.
