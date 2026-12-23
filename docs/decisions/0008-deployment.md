# 8. Deployment

Date: 2026-12-23. Status: accepted.

## Decisions

- **Setup script once, deployments from GitHub Actions.** `deploy/gcp-setup.sh` creates everything that needs owner rights: accounts, permissions, queues, bucket, secrets, budget and placeholder services. The deploy account can therefore only push images and update services and jobs; it cannot read secrets, and the only permission it can change is who may call the public site.
- **Workload Identity Federation.** GitHub exchanges a short-lived token for Google credentials. The provider accepts only this repository's `main` branch. There is no key to leak or rotate.
- **One service account per part**, each with access to its own secrets, bucket and callees only.
- **Declarative services.** `deploy/cloudrun/*.yaml` is the full definition of each service; a deployment replaces it, so manual changes do not persist.
- **Order.** Jobs, then migrations, then GROBID, worker and API. A failed migration stops the deployment before any service changes.
- **GROBID from Docker Hub.** Cloud Run pulls the pinned CRF image directly, so it does not use the Artifact Registry allowance. The image is too large for the free 0.5 GB.
- **Fixed names, no Terraform.** One environment does not justify remote state. The script is safe to run again.
- **Closed by default.** Cloud Run's own access check is the switch: the `demo` workflow adds or removes public access (`allUsers`) on the API service. Refused requests never reach the container and are not billed, unlike a maintenance page or an in-app switch. The site closes by itself: before opening, the workflow creates a Cloud Tasks task that restores the closed policy at the chosen time, so a forgotten demo does not stay open and no scheduled workflow is needed. Deployments leave the setting alone and test the closed site with an identity token.
- **Google's spend cap instead of our own cut-off.** Upload caps do not limit page views, so a monthly spend cap switches Cloud Run off at $5. The usual alternative, a budget message that triggers a function with billing rights, is more code and holds a powerful permission. The trade-off is that a flood takes the demo offline until the cap is lifted or the month ends, which is preferred to a bill.
