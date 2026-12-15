# GitHub settings to switch on (browser only, about 10 minutes)

These are settings only the repo owner can change. Nothing here needs a terminal.

> On a free GitHub account, steps 2 and 3 only work once the repo is **public**
> (Settings > General > Danger Zone > Change visibility). Before going public,
> check that the `secret-scan` workflow is green on `main`, which proves the
> full history has no secrets.

## 1. Your account (do this now, works for private repos too)

1. Turn on two-factor authentication: profile picture > **Settings** > **Password and authentication** > **Enable two-factor authentication**. An authenticator app or passkey is best.
2. Profile picture > **Settings** > **Code security** > **Push protection for yourself** > **Enable**. This blocks you pushing known key formats to any public repo, anywhere on GitHub.

## 2. Secret scanning and push protection (repo is public)

1. Open the repo > **Settings** > **Advanced Security** (older layouts call it **Code security**).
2. Under **Secret Protection**, make sure **Secret scanning** is enabled, and **Push protection** is enabled. GitHub then refuses any push that contains a recognised key, and alerts you about anything already in the history.
3. On the same page, enable **Private vulnerability reporting**, **Dependency graph**, **Dependabot alerts** and **Dependabot security updates**.

## 3. Protect the `main` branch (repo is public)

1. Repo > **Settings** > **Rules** > **Rulesets** > **New ruleset** > **New branch ruleset**.
2. **Ruleset name:** `protect-main`. **Enforcement status:** Active.
3. **Target branches** > **Add target** > **Include default branch**.
4. Tick these rules:
   - **Restrict deletions**
   - **Block force pushes**
   - **Require a pull request before merging** (set required approvals to 0, since you work alone; this still forces every change through a PR)
   - **Require status checks to pass** > **Add checks** and pick `gitleaks (full history)` and `pre-commit hooks`. Later milestones add the CI test jobs here too. (Checks only show up in the list after they have run once, so do this after the first PR.)
5. Leave **Bypass list** empty and click **Create**.

## 4. GitHub Actions permissions (works for private repos too)

1. Repo > **Settings** > **Actions** > **General**.
2. **Workflow permissions:** choose **Read repository contents and packages permissions**, and untick **Allow GitHub Actions to create and approve pull requests**. Click **Save**. Workflows that need more ask for it in their own file.
3. **Approval for running fork pull request workflows from contributors:** choose **Require approval for all external contributors**. Strangers' PRs then can't run code in your Actions without you clicking approve.

## 5. Where keys go (later milestones)

Never paste a key into a file, an issue, a PR comment or a chat with Claude.

- **CI keys:** repo > **Settings** > **Secrets and variables** > **Actions** > **New repository secret**. Paste the value there; nobody, including you, can read it back, and logs mask it.
- **Production keys:** Google Cloud console > **Secret Manager**. The setup script for M5 explains this step by step.
- **Deploying to Google Cloud:** Workload Identity Federation, so no Google key file is ever created.

If a key ever leaks anywhere, revoke it at the provider straight away and make a new one. See `SECURITY.md`.
