#!/usr/bin/env bash
# Checks a paper through the public demo and expects its retracted reference to be flagged.
# PLOS ONE 10.1371/journal.pone.0270872 cites Wakefield et al. 1998. Usage: smoke.sh URL
# While the site is closed, ID_TOKEN must hold an identity token of an allowed account.
set -euo pipefail
url=${1:?usage: smoke.sh URL}
pdf=$(mktemp --suffix=.pdf)
curl -fsS -o "$pdf" https://pmc-oa-opendata.s3.amazonaws.com/PMC9295990.1/PMC9295990.1.pdf

auth=()
[[ -z ${ID_TOKEN:-} ]] || auth=(-H "X-Serverless-Authorization: Bearer $ID_TOKEN")
start=$SECONDS
location=$(curl -sS "${auth[@]}" -o /dev/null -w '%{redirect_url}' \
  -F "file=@$pdf;type=application/pdf" -F open_access=true "$url/demo/checks")
[[ $location == */demo/checks/* ]] || { echo "The upload was refused"; exit 1; }

page=$(mktemp)
for _ in $(seq 1 120); do
  final=$(curl -sSL "${auth[@]}" -o "$page" -w '%{url_effective}' "$location")
  if [[ $final == */report ]]; then
    grep -q "retracted reference" "$page" || { echo "The retracted reference was not flagged"; exit 1; }
    echo "Report ready after $((SECONDS - start)) s, retracted reference flagged: $final"
    exit 0
  fi
  if grep -q "could not be checked" "$page"; then
    step=$(sed -n 's|.*<li class="failed"><span>\([^<]*\)</span>.*|\1|p' "$page")
    error=$(sed -n 's|.*<code id="error">\([^<]*\)</code>.*|\1|p' "$page")
    echo "The check failed after $((SECONDS - start)) s at \"$step\": ${error:-no error recorded}"
    exit 1
  fi
  sleep 10
done
echo "No report after 20 minutes"
exit 1
