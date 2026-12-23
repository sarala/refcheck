# 8. Deployment

Date: 2026-12-23. Status: accepted.

## Decisions

- **Setup script once, deployments from GitHub Actions.** `deploy/gcp-setup.sh` creates everything that needs owner rights: accounts, permissions, queues, bucket, secrets, budget and placeholder services. The deploy account can therefore only push images and update services and jobs; it cannot change permissions or read secrets.
- **Workload Identity Federation.** GitHub exchanges a short-lived token for Google credentials. The provider accepts only this repository's `main` branch. There is no key to leak or rotate.
- **One service account per part**, each with access to its own secrets, bucket and callees only.
- **Declarative services.** `deploy/cloudrun/*.yaml` is the full definition of each service; a deployment replaces it, so manual changes do not persist.
- **Order.** Jobs, then migrations, then GROBID, worker and API. A failed migration stops the deployment before any service changes.
- **GROBID from Docker Hub.** Cloud Run pulls the pinned CRF image directly, so it does not use the Artifact Registry allowance. The image is too large for the free 0.5 GB.
- **Fixed names, no Terraform.** One environment does not justify remote state. The script is safe to run again.
- **Alert only.** The budget alert warns but does not cut billing. An automatic cut-off needs an extra service with billing rights; see the remaining exposure in `docs/costs.md`.
