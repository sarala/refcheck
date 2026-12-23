# Names shared by gcp-setup.sh and deploy.sh. Needs PROJECT_ID and PROJECT_NUMBER.
# shellcheck shell=bash
export REGION=us-central1  # covered by the free tiers of Cloud Run and Cloud Storage
export BUCKET="${PROJECT_ID}-refcheck-pdfs"
export REPOSITORY="${REGION}-docker.pkg.dev/${PROJECT_ID}/refcheck"
export API_URL="https://refcheck-api-${PROJECT_NUMBER}.${REGION}.run.app"
export WORKER_URL="https://refcheck-worker-${PROJECT_NUMBER}.${REGION}.run.app"
export GROBID_URL="https://refcheck-grobid-${PROJECT_NUMBER}.${REGION}.run.app"
