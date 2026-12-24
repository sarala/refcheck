# Runbook

Project region is `us-central1`. `API_URL` is `https://refcheck-api-<project number>.us-central1.run.app`.

## First deployment

1. In [Cloud Shell](https://shell.cloud.google.com), clone the repository and run `bash deploy/gcp-setup.sh PROJECT_ID`.
2. Add the two repository variables it prints.
3. Run the `deploy` workflow with "Load the Retraction Watch data" and "Check a real paper" ticked.

After that every merge to `main` deploys once CI passes. Deployments never open or close the site.

## Turn the demo on or off

Actions > `demo` > Run workflow > choose `on` or `off`. When you turn it on, it closes by itself after the chosen number of hours (4 unless changed). Running it again with `on` sets a new closing time. The run waits until visitors really get the new state and then shows the address. It is off after setup.

While it is off, only the deploy account may call the service. Google refuses everyone else with HTTP 403 before the request reaches the container, and does not bill those requests. API clients are locked out too. Checks already in the queue still finish, and the daily purge and weekly data reload keep running.

## Where to look

| Question | Place |
|---|---|
| Is it up? | `API_URL/ready` (database), then the `deploy` workflow |
| What happened to one check? | Logs Explorer, `jsonPayload.check_id="<id>"` |
| Which step is slow? | Trace Explorer, spans `stage.*`, `crossref.*`, `openalex.*`, `doi_org.*`, `llm.*` |
| How many checks this month? | Neon SQL editor, `select * from daily_usage order by day desc` |

Logs hold stages, statuses, timings and error types. They never hold manuscript text, so to study a failure run the same open access PDF in the `eval` workflow or in a test.

## Problems

| Symptom | Cause and action |
|---|---|
| Check fails at "Read the PDF" with `GROBID returned HTTP ...` | GROBID could not read the file (scanned or damaged). If every paper fails, look at the `refcheck-grobid` logs. HTTP 503 followed by "Starting new instance" means the container died while reading, most likely out of memory: raise the limit in `deploy/cloudrun/grobid.yaml` and redo the sums in `config/service.toml` |
| First check after a quiet spell is slow | Cold start of GROBID, about a minute. Expected |
| Many `ambiguous` or `unresolved` references, `api_errors` in the report | Crossref is limiting requests or the OpenAlex daily budget is used up. The budget resets at midnight UTC |
| Many `unverified_doi` flags, `doi_org` errors in the report | doi.org is down or refusing requests. References are not accused of having an unregistered DOI in the meantime. Run the check again later |
| Report says "No LLM review" or shows failed LLM calls | Gemini key missing or its free daily quota used up. Reports stay rule-based until the quota resets |
| `ready` answers 503, database `error` | Neon compute hours used up (resets monthly) or a wrong connection string. Check the Neon console |
| `cache read failed` in the logs | Upstash is down or its monthly quota is used up. Checks continue without a cache, more slowly |
| The demo did not close at the set time | Look at the `refcheck-demo-off` queue in Cloud Tasks, and run the `demo` workflow with `off` |
| Every page answers 403 | The demo is off. Run the `demo` workflow |
| Nothing on the site answers | The spend cap was reached (see "Spend cap") |
| Check stays `queued` | Look at the `refcheck-checks` queue in Cloud Tasks and the worker logs. The daily job marks checks older than 3 hours as failed |
| `Could not queue the check` | The API service account lacks `cloudtasks.enqueuer`, or the queue is paused. Run `gcp-setup.sh` again |

## Roll back

Cloud Run > `refcheck-api` > Revisions > select the previous revision > Manage traffic. Do the same for `refcheck-worker`. Then revert the commit on `main`, because the next deployment overwrites this. Migrations are not rolled back, so keep them compatible with the previous release.

## Stop everything

The spend cap does this for Cloud Run at $5 a month (next section). To stop sooner, by hand:

- Pause uploads: `gcloud tasks queues pause refcheck-checks --location us-central1`, and set `checks_per_day = 0` in `config/service.toml`.
- Close the site: run the `demo` workflow with `off`.
- Certain stop: Billing > Account management > disable billing for the project.

## Spend cap

When Cloud Run reaches $5 at list price in a month, Google pauses it and the site answers with 5xx errors. Enforcement is not instant, and usage until then is billed. Google emails at 50, 80 and 100 percent. Nothing is deleted, and it reopens by itself at the start of the next month.

- **Lift it early:** Billing > Budgets & alerts > `refcheck-spend-cap` > Lift spend cap. Services can take up to an hour to return, and the cap then stays off until next month. First find the traffic in Cloud Run > `refcheck-api` > Metrics.
- **Create it by hand.** The setup script stops if it cannot create the cap, for example because the account lacks billing administrator rights: Billing > Budgets & alerts > Create budget > Spend cap enforcement. Name `refcheck-spend-cap`, this project, service Cloud Run, amount $5.

## Rotating a secret

1. Create the new value with the provider and disable the old one there.
2. In Cloud Shell: `read -rs V && printf %s "$V" | gcloud secrets versions add refcheck-gemini-api-key --data-file=-` (or another `refcheck-*` name).
3. Destroy the old version, which also keeps the project inside the 6 free secret versions: `gcloud secrets versions destroy VERSION --secret refcheck-gemini-api-key`.
4. Run the `deploy` workflow so new instances read the new value.

Rotating `refcheck-signing-secret` changes every client's webhook secret.

## API clients

The key is generated in Cloud Shell and only its hash is stored:

```
KEY=$(openssl rand -hex 32); echo "$KEY"
HASH=$(printf %s "$KEY" | sha256sum | cut -d' ' -f1)
gcloud run jobs execute refcheck-admin --region us-central1 --wait \
  --args="-m,refcheck.jobs,add-client,--name,NAME,--key-sha256,$HASH"
```

Add `,--no-llm` to keep a client's manuscripts away from LLM providers. Revoke with `--args="-m,refcheck.jobs,revoke-client,--name,NAME"`.
