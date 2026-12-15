# Security

## Secrets

No credentials are stored in this repository.

- `.gitignore` excludes env files, key files and cloud credential files. `.env.example` holds placeholders only.
- A [gitleaks](https://github.com/gitleaks/gitleaks) pre-commit hook blocks commits containing secrets.
- The `secret-scan` workflow runs gitleaks over the full history on every pull request, on pushes to `main`, and weekly.
- GitHub secret scanning and push protection are enabled.
- CI secrets live in GitHub Actions secrets; runtime secrets in Google Secret Manager. Deploys authenticate with Workload Identity Federation, so no service account keys exist.

If a secret is committed, revoke it at the provider first, then clean the history.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting rather than a public issue.
