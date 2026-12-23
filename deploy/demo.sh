#!/usr/bin/env bash
# Opens or closes the public site. Usage: demo.sh on [HOURS] | demo.sh off
# with PROJECT_ID and PROJECT_NUMBER set. It closes by itself after HOURS (default 4).
#
# Closed means that nobody but the deploy account may call the service. Google refuses other
# requests before they reach the container, and does not bill requests refused this way.
set -euo pipefail
cd "$(dirname "$0")"
state=${1:-}
hours=${2:-4}
[[ ($state == on || $state == off) && $hours =~ ^[1-9][0-9]?$ ]] ||
  { echo "usage: demo.sh on [HOURS] | demo.sh off"; exit 2; }
source names.sh
QUEUE=refcheck-demo-off

policy() { gcloud run services get-iam-policy refcheck-api --region "$REGION" --format=json; }
is_public() { [[ $(policy) == *'"allUsers"'* ]]; }
pending() { gcloud tasks list --queue="$QUEUE" --location="$REGION" --format='value(name.basename())'; }

# A task that sets the service's access policy without public access, at the closing time.
schedule_off() {
  local body
  body=$(mktemp)
  policy | python3 -c '
import json, sys
bindings = json.load(sys.stdin).get("bindings", [])
for b in bindings:
    b["members"] = [m for m in b["members"] if m != "allUsers"]
print(json.dumps({"policy": {"bindings": [b for b in bindings if b["members"]]}}))' > "$body"
  gcloud tasks create-http-task --queue="$QUEUE" --location="$REGION" --quiet \
    --schedule-time="$(date -u -d "+$hours hours" +%Y-%m-%dT%H:%M:%SZ)" --method=POST \
    --url="https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/services/refcheck-api:setIamPolicy" \
    --header="Content-Type: application/json" --body-file="$body" \
    --oauth-service-account-email="refcheck-switch@$PROJECT_ID.iam.gserviceaccount.com" >/dev/null
}

old=$(pending)
if [[ $state == on ]]; then
  want=200
  schedule_off  # first: if this fails, the site stays closed
  is_public || gcloud run services add-iam-policy-binding refcheck-api --region "$REGION" \
    --member=allUsers --role=roles/run.invoker --quiet >/dev/null
else
  want=403
  ! is_public || gcloud run services remove-iam-policy-binding refcheck-api --region "$REGION" \
    --member=allUsers --role=roles/run.invoker --quiet >/dev/null
fi
# Closing times of earlier runs no longer apply.
for task in $old; do
  gcloud tasks delete "$task" --queue="$QUEUE" --location="$REGION" --quiet
done

# The change takes a moment to spread, so check what a visitor gets.
for _ in $(seq 1 40); do
  got=$(curl -s -o /dev/null -w '%{http_code}' "$API_URL/health" || true)
  if [[ $got == "$want" ]]; then
    echo "The demo is $state: $API_URL"
    [[ $state == off ]] || echo "It closes by itself at $(date -u -d "+$hours hours" '+%H:%M UTC on %d %B')."
    exit 0
  fi
  sleep 10
done
echo "The permission was changed, but visitors still get HTTP $got (expected $want)"
exit 1
