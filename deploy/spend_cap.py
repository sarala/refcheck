"""Makes sure an active spend cap covers Cloud Run in this project. Run by gcp-setup.sh.

Usage: spend_cap.py BILLING_ACCOUNT PROJECT_ID PROJECT_NUMBER USD, with TOKEN set to an access
token. Exits with 1 and the reason if there is no active cap. Standard library only.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

BUDGETS_API = os.environ.get("BUDGETS_API", "https://billingbudgets.googleapis.com")
BILLING_API = os.environ.get("BILLING_API", "https://cloudbilling.googleapis.com")
NAME = "refcheck-spend-cap"
WAIT_SECONDS = float(os.environ.get("WAIT_SECONDS", "10"))
ATTEMPTS = 12

Json = dict[str, Any]


def call(url: str, project: str, body: Json | None = None) -> Json:
    request = urllib.request.Request(  # noqa: S310 (fixed https hosts)
        url,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Authorization": f"Bearer {os.environ['TOKEN']}",
            "Content-Type": "application/json",
            "x-goog-user-project": project,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            result: Json = json.load(response)
            return result
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Google answered {exc.code}: {exc.read().decode()[:2000]}") from exc


def pages(url: str, key: str, project: str) -> list[Json]:
    items: list[Json] = []
    token = ""
    while True:
        page = call(f"{url}&pageToken={token}" if token else url, project)
        items += page.get(key, [])
        token = page.get("nextPageToken", "")
        if not token:
            return items


def main() -> None:
    account, project, number, usd = sys.argv[1:]
    budgets_url = f"{BUDGETS_API}/v1/billingAccounts/{account}/budgets"
    services = pages(f"{BILLING_API}/v1/services?pageSize=5000", "services", project)
    cloud_run = next(s["name"] for s in services if s["displayName"] == "Cloud Run")
    ours = [f"projects/{number}"], [f"projects/{project}"]

    def existing() -> list[Json]:
        return [
            b
            for b in pages(f"{budgets_url}?pageSize=100", "budgets", project)
            if "spendCap" in b
            and b.get("budgetFilter", {}).get("projects") in ours
            and b["budgetFilter"].get("services") == [cloud_run]
        ]

    caps = existing()
    if not caps:
        body = {
            "displayName": NAME,
            "budgetFilter": {
                "projects": [f"projects/{number}"],
                "services": [cloud_run],
                "creditTypesTreatment": "EXCLUDE_ALL_CREDITS",
                "calendarPeriod": "MONTH",
            },
            "amount": {"specifiedAmount": {"currencyCode": "USD", "units": usd}},
            "thresholdRules": [{"thresholdPercent": p} for p in (0.5, 0.8, 1.0)],
            "notificationsRule": {"enableProjectLevelRecipients": True},
            "spendCap": {"inputState": "CONFIGURED"},
        }
        caps = [call(budgets_url, project, body)]
        print("Created the spend cap, waiting for Google to activate it")

    # The new cap can take a while to become active and to appear in the list.
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(WAIT_SECONDS)
            caps = existing() or caps
        for cap in caps:
            if cap.get("spendCap", {}).get("outputState") == "CONFIGURED":
                amount = cap["amount"].get("specifiedAmount", {})
                print(f"The spend cap is active: {amount.get('units', '0')} USD a month")
                return
    states = [{"name": c.get("displayName"), "spendCap": c.get("spendCap")} for c in caps]
    raise SystemExit(f"The spend cap exists but is not active: {json.dumps(states)}")


if __name__ == "__main__":
    main()
