#!/usr/bin/env bash
# One-time Google Cloud setup for RefCheck, run by the project owner in Cloud Shell:
#
#   bash deploy/gcp-setup.sh PROJECT_ID
#
# Safe to run again: existing resources are kept. Secrets are typed at a hidden prompt and go
# straight to Secret Manager. To replace one, see "Rotating a secret" in docs/runbook.md.
set -euo pipefail

PROJECT_ID=${1:?usage: gcp-setup.sh PROJECT_ID}
GITHUB_REPO=sarala/refcheck
BUDGET_USD=5
SPEND_CAP_USD=5

step() { printf '\n==> %s\n' "$*"; }
# New service accounts and permissions take a few seconds to be visible everywhere.
retry() {
  for _ in 1 2 3 4 5 6; do "$@" >/dev/null 2>&1 && return; sleep 10; done
  "$@" >/dev/null
}
sa() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }

step "Select the project"
gcloud config set project "$PROJECT_ID" --quiet
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
BILLING_ACCOUNT=$(gcloud billing projects describe "$PROJECT_ID" \
  --format='value(billingAccountName.basename())')
[[ -n $BILLING_ACCOUNT ]] || { echo "Link a billing account to $PROJECT_ID first."; exit 1; }
source "$(dirname "$0")/names.sh"

# Container scanning (billed per image), Cloud Build and Cloud SQL stay off on purpose.
step "Turn on the Google Cloud services RefCheck uses"
gcloud services enable \
  run.googleapis.com cloudtasks.googleapis.com cloudscheduler.googleapis.com \
  storage.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  cloudtrace.googleapis.com logging.googleapis.com \
  cloudbilling.googleapis.com billingbudgets.googleapis.com

# First, so that the alert and the cap exist before anything can cost money. The alert counts
# usage after the free tier.
step "Create a \$${BUDGET_USD} monthly budget with email alerts"
budgets=$(gcloud billing budgets list --billing-account="$BILLING_ACCOUNT" \
  --format='value(displayName)')
if ! grep -qx refcheck <<< "$budgets"; then
  gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" \
    --display-name=refcheck --budget-amount="${BUDGET_USD}USD" \
    --filter-projects="projects/$PROJECT_NUMBER" \
    --credit-types-treatment=include-specified-credits --filter-credit-types=FREE_TIER \
    --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0
fi

# Stops Cloud Run for the rest of the month at the cap. It counts list prices before the free
# tier, whose allowance is worth about $6. Without a confirmed cap the script stops here,
# before anything is public. gcloud has no command for spend caps yet.
step "Create a \$${SPEND_CAP_USD} monthly spend cap that switches Cloud Run off"
api() {
  curl -sS --fail-with-body -H "Authorization: Bearer $(gcloud auth print-access-token)" \
    -H "x-goog-user-project: $PROJECT_ID" -H "Content-Type: application/json" "$@"
}
budgets_url="https://billingbudgets.googleapis.com/v1/billingAccounts/$BILLING_ACCOUNT/budgets"
cap_active() {
  api "$budgets_url?pageSize=100" | PROJECT="projects/$PROJECT_NUMBER" python3 -c '
import json, os, sys
caps = [b for b in json.load(sys.stdin).get("budgets", [])
        if b.get("spendCap", {}).get("inputState") == "CONFIGURED"
        and b["displayName"] == "refcheck-spend-cap"
        and b["budgetFilter"].get("projects") == [os.environ["PROJECT"]]]
sys.exit(not caps)'
}
stop_without_cap() {
  printf '\nSTOPPED: there is no active spend cap, so nothing was put online.\n'
  printf 'See "Spend cap" in docs/runbook.md, then run this script again.\n'
  exit 1
}
if ! cap_active; then
  run_service=$(api "https://cloudbilling.googleapis.com/v1/services?pageSize=5000" |
    python3 -c 'import json, sys
print(next(s["name"] for s in json.load(sys.stdin)["services"] if s["displayName"] == "Cloud Run"))')
  api "$budgets_url" -d @- <<JSON || stop_without_cap
{
  "displayName": "refcheck-spend-cap",
  "budgetFilter": {
    "projects": ["projects/$PROJECT_NUMBER"],
    "services": ["$run_service"],
    "creditTypesTreatment": "EXCLUDE_ALL_CREDITS",
    "calendarPeriod": "MONTH"
  },
  "amount": {"specifiedAmount": {"currencyCode": "USD", "units": "$SPEND_CAP_USD"}},
  "thresholdRules": [
    {"thresholdPercent": 0.5}, {"thresholdPercent": 0.8}, {"thresholdPercent": 1.0}
  ],
  "notificationsRule": {"enableProjectLevelRecipients": true},
  "spendCap": {"inputState": "CONFIGURED"}
}
JSON
  cap_active || stop_without_cap
fi
echo "The spend cap is active"

# One identity per part, so that each can do only its own job.
step "Create service accounts"
for name in api worker grobid jobs invoker deploy switch; do
  gcloud iam service-accounts describe "$(sa refcheck-$name)" >/dev/null 2>&1 ||
    gcloud iam service-accounts create "refcheck-$name" --display-name="RefCheck $name"
done

step "Create the private bucket for uploaded PDFs, emptied after 7 days"
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 ||
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0
lifecycle=$(mktemp)
echo '{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 7}}]}' > "$lifecycle"
gcloud storage buckets update "gs://$BUCKET" --lifecycle-file="$lifecycle"
for name in api jobs; do
  retry gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
    --member="serviceAccount:$(sa refcheck-$name)" --role=roles/storage.objectUser
done
retry gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
  --member="serviceAccount:$(sa refcheck-worker)" --role=roles/storage.objectViewer

step "Create the image repository, keeping the last 2 images"
gcloud artifacts repositories describe refcheck --location="$REGION" >/dev/null 2>&1 ||
  gcloud artifacts repositories create refcheck --location="$REGION" --repository-format=docker
policy=$(mktemp)
cat > "$policy" <<'JSON'
[
  {"name": "keep-last-2", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 2}},
  {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"olderThan": "86400s"}}
]
JSON
gcloud artifacts repositories set-cleanup-policies refcheck --location="$REGION" \
  --policy="$policy" --no-dry-run

# Limits: one check at a time. Attempts must match [tasks] in config/service.toml.
step "Create the job queues"
queue() {
  local name=$1 verb=create
  shift
  gcloud tasks queues describe "$name" --location="$REGION" >/dev/null 2>&1 && verb=update
  gcloud tasks queues "$verb" "$name" --location="$REGION" "$@"
}
queue refcheck-checks --max-concurrent-dispatches=1 --max-dispatches-per-second=1 \
  --max-attempts=2 --min-backoff=30s --max-backoff=60s
queue refcheck-webhooks --max-concurrent-dispatches=1 --max-dispatches-per-second=1 \
  --max-attempts=5 --min-backoff=30s --max-backoff=3600s
# Holds the closing time of the demo. Many attempts, because a missed one leaves the site open.
queue refcheck-demo-off --max-concurrent-dispatches=1 --max-dispatches-per-second=1 \
  --max-attempts=100 --min-backoff=30s --max-backoff=600s

step "Store the secrets"
has_secret() {
  [[ -n $(gcloud secrets versions list "$1" --filter=state=ENABLED --format='value(name)' \
    2>/dev/null) ]]
}
store() {
  gcloud secrets describe "$1" >/dev/null 2>&1 ||
    gcloud secrets create "$1" --replication-policy=automatic
  gcloud secrets versions add "$1" --data-file=- >/dev/null
  echo "Saved $1"
}
ask() {  # secret name, prompt, pattern the value must match
  has_secret "$1" && { echo "$1 is already set"; return; }
  local value
  while true; do
    read -rsp "$2: " value && echo
    # Consoles show the address inside a command or in quotes: keep only the address.
    value=$(grep -oE "$3" <<< "$value" | head -1 || true)
    [[ -n $value ]] && break
    echo "That does not look right. Copy the whole value and try again."
  done
  case $1 in
    refcheck-database-url) value=${value/-pooler./.} ;;     # direct connection, not the pooler
    refcheck-redis-url) value=${value/#redis:/rediss:} ;;   # always encrypted
  esac
  printf %s "$value" | store "$1"
}
ask refcheck-database-url "Neon connection string" "postgres(ql)?://[^ '\"]+"
ask refcheck-redis-url "Upstash Redis URL" "rediss?://[^ '\"]+"
ask refcheck-gemini-api-key "Gemini API key" "[A-Za-z0-9_.-]{20,}"
ask refcheck-openalex-api-key "OpenAlex API key" "[A-Za-z0-9_.-]{10,}"
has_secret refcheck-signing-secret || openssl rand -hex 32 | tr -d '\n' | store refcheck-signing-secret

grant_secret() {
  retry gcloud secrets add-iam-policy-binding "refcheck-$1" \
    --member="serviceAccount:$(sa "refcheck-$2")" --role=roles/secretmanager.secretAccessor
}
for name in database-url signing-secret; do grant_secret "$name" api; done
for name in database-url redis-url gemini-api-key openalex-api-key signing-secret; do
  grant_secret "$name" worker
done
grant_secret database-url jobs

# Placeholders, so that permissions can be set here and the deploy account needs no right to
# change them. The first deployment replaces the images. All of them start closed to the
# public; the "demo" workflow opens and closes the site.
step "Create the Cloud Run services and jobs"
for name in api worker grobid; do
  gcloud run services describe "refcheck-$name" --region="$REGION" >/dev/null 2>&1 && continue
  retry gcloud run deploy "refcheck-$name" --region="$REGION" --quiet --no-allow-unauthenticated \
    --image=us-docker.pkg.dev/cloudrun/container/hello \
    --service-account="$(sa refcheck-$name)" --min-instances=0 --max-instances=1
done
for name in migrate admin retractions; do
  gcloud run jobs describe "refcheck-$name" --region="$REGION" >/dev/null 2>&1 ||
    retry gcloud run jobs create "refcheck-$name" --region="$REGION" --quiet \
      --image=us-docker.pkg.dev/cloudrun/container/job --service-account="$(sa refcheck-jobs)"
done

step "Set who may call what"
invoke() {  # kind, name, caller
  retry gcloud run "$1" add-iam-policy-binding "refcheck-$2" --region="$REGION" \
    --member="serviceAccount:$(sa "refcheck-$3")" --role=roles/run.invoker
}
invoke services worker invoker
invoke services grobid worker
invoke services api deploy  # lets a deployment test the site while it is closed
invoke jobs admin invoker
invoke jobs retractions invoker
act_as() {  # account to use, account that uses it
  retry gcloud iam service-accounts add-iam-policy-binding "$(sa "refcheck-$1")" \
    --member="serviceAccount:$(sa "refcheck-$2")" --role=roles/iam.serviceAccountUser
}
project_role() {
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" --condition=None \
    --member="serviceAccount:$(sa "refcheck-$1")" --role="$2"
}
for name in api worker; do
  project_role "$name" roles/cloudtasks.enqueuer
  act_as invoker "$name"
done
project_role worker roles/cloudtrace.agent

step "Schedule the daily clean-up and the weekly Retraction Watch reload"
schedule() {
  local verb=create
  gcloud scheduler jobs describe "$1" --location="$REGION" >/dev/null 2>&1 && verb=update
  retry gcloud scheduler jobs "$verb" http "$1" --location="$REGION" --schedule="$2" \
    --time-zone=Etc/UTC --http-method=POST \
    --uri="https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/$1:run" \
    --oauth-service-account-email="$(sa refcheck-invoker)"
}
schedule refcheck-admin "20 3 * * *"
schedule refcheck-retractions "40 3 * * 0"

# GitHub proves its identity with a short-lived token, so no key is stored there. Only
# workflows on the main branch of this repository are accepted.
step "Let GitHub Actions deploy without a password"
gcloud iam workload-identity-pools describe github --location=global >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools create github --location=global --display-name=GitHub
gcloud iam workload-identity-pools providers describe refcheck --location=global \
  --workload-identity-pool=github >/dev/null 2>&1 ||
  retry gcloud iam workload-identity-pools providers create-oidc refcheck --location=global \
    --workload-identity-pool=github \
    --issuer-uri=https://token.actions.githubusercontent.com \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
    --attribute-condition="assertion.repository == '$GITHUB_REPO' && assertion.ref == 'refs/heads/main'"
POOL="projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github"
retry gcloud iam service-accounts add-iam-policy-binding "$(sa refcheck-deploy)" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/$POOL/attribute.repository/$GITHUB_REPO"
project_role deploy roles/run.developer
retry gcloud artifacts repositories add-iam-policy-binding refcheck --location="$REGION" \
  --member="serviceAccount:$(sa refcheck-deploy)" --role=roles/artifactregistry.writer
for name in api worker grobid jobs; do act_as "$name" deploy; done
# The on/off switch: these accounts may change who can call the site. The deploy account opens
# and closes it, the switch account closes it at the set time.
gcloud iam roles describe refcheckDemoSwitch --project="$PROJECT_ID" >/dev/null 2>&1 ||
  gcloud iam roles create refcheckDemoSwitch --project="$PROJECT_ID" --quiet \
    --title="RefCheck demo switch" \
    --permissions=run.services.getIamPolicy,run.services.setIamPolicy >/dev/null
for name in deploy switch; do
  retry gcloud run services add-iam-policy-binding refcheck-api --region="$REGION" \
    --member="serviceAccount:$(sa refcheck-$name)" \
    --role="projects/$PROJECT_ID/roles/refcheckDemoSwitch"
done
act_as switch deploy
for role in enqueuer taskDeleter viewer; do
  retry gcloud tasks queues add-iam-policy-binding refcheck-demo-off --location="$REGION" \
    --member="serviceAccount:$(sa refcheck-deploy)" --role="roles/cloudtasks.$role"
done

cat <<DONE

Setup finished. Add these two repository variables (not secrets) at
https://github.com/$GITHUB_REPO/settings/variables/actions

  GCP_PROJECT_ID      $PROJECT_ID
  GCP_PROJECT_NUMBER  $PROJECT_NUMBER

Then run the "deploy" workflow. The site stays closed to the public until you run the "demo"
workflow with "on". Its address is $API_URL
DONE
