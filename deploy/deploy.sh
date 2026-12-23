#!/usr/bin/env bash
# Rolls out one image: jobs and migrations first, then the services. Run by deploy.yml with
# PROJECT_ID, PROJECT_NUMBER, IMAGE and CROSSREF_MAILTO set.
set -euo pipefail
cd "$(dirname "$0")"
source names.sh
: "${IMAGE:?}" "${CROSSREF_MAILTO:=}"
export IMAGE CROSSREF_MAILTO

out=$(mktemp -d)
# Fills in ${NAME} from the environment and fails if one is missing.
render() {
  python3 -c 'import os, string, sys
print(string.Template(sys.stdin.read()).substitute(os.environ))' \
    < "cloudrun/$1.yaml" > "$out/${2:-$1}.yaml"
}

job() {
  JOB=$1 JOB_COMMAND=$2 JOB_ARGS=$3 JOB_MEMORY=$4 render job "$1"
  gcloud run jobs replace "$out/$1.yaml" --region "$REGION" --quiet
}
job refcheck-migrate alembic "upgrade, head" 512Mi
job refcheck-admin python "-m, refcheck.jobs, purge" 512Mi
job refcheck-retractions python "-m, refcheck.jobs, load-retractions" 2Gi

gcloud run jobs execute refcheck-migrate --region "$REGION" --wait --quiet

for service in grobid worker api; do
  render "$service"
  gcloud run services replace "$out/$service.yaml" --region "$REGION" --quiet
done
echo "Deployed $API_URL"
