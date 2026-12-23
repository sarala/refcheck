#!/usr/bin/env bash
# Opens or closes the public site. Usage: demo.sh on|off, with PROJECT_ID and PROJECT_NUMBER set.
#
# Closed means that nobody but the deploy account may call the service. Google refuses other
# requests before they reach the container, and does not bill requests refused this way.
set -euo pipefail
cd "$(dirname "$0")"
state=${1:-}
[[ $state == on || $state == off ]] || { echo "usage: demo.sh on|off"; exit 2; }
source names.sh

is_public() {
  local members
  members=$(gcloud run services get-iam-policy refcheck-api --region "$REGION" \
    --flatten='bindings[].members' --format='value(bindings.members)')
  grep -qx allUsers <<< "$members"
}

if [[ $state == on ]]; then
  want=200
  is_public || gcloud run services add-iam-policy-binding refcheck-api --region "$REGION" \
    --member=allUsers --role=roles/run.invoker --quiet >/dev/null
else
  want=403
  ! is_public || gcloud run services remove-iam-policy-binding refcheck-api --region "$REGION" \
    --member=allUsers --role=roles/run.invoker --quiet >/dev/null
fi

# The change takes a moment to spread, so check what a visitor gets.
for _ in $(seq 1 40); do
  got=$(curl -s -o /dev/null -w '%{http_code}' "$API_URL/health" || true)
  if [[ $got == "$want" ]]; then
    echo "The demo is $state: $API_URL"
    exit 0
  fi
  sleep 10
done
echo "The permission was changed, but visitors still get HTTP $got (expected $want)"
exit 1
