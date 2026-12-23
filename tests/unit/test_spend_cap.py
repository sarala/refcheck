"""deploy/spend_cap.py against a small stand-in for Google's billing APIs."""

import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[2] / "deploy" / "spend_cap.py"


class Google(HTTPServer):
    """New caps start without a state and become active after `polls_until_active` listings."""

    budgets: list[dict[str, Any]]
    created: int
    refuse: bool
    polls_until_active: int


class Handler(BaseHTTPRequestHandler):
    server: Google

    def log_message(self, *args: object) -> None: ...

    def _send(self, body: object, code: int = 200) -> None:
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self) -> None:
        if "/services" in self.path:
            self._send({"services": [{"name": "services/RUN", "displayName": "Cloud Run"}]})
            return
        if self.server.created:
            self.server.polls_until_active -= 1
            if self.server.polls_until_active <= 0:
                self.server.budgets[-1]["spendCap"]["outputState"] = "CONFIGURED"
        self._send({"budgets": self.server.budgets})

    def do_POST(self) -> None:
        budget = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.server.refuse:
            self._send({"error": {"message": "not allowed here"}}, 403)
            return
        self.server.created += 1
        self.server.budgets.append(budget)
        self._send(budget)


@pytest.fixture
def google() -> Iterator[Google]:
    server = Google(("127.0.0.1", 0), Handler)
    server.budgets = [{"displayName": "early-warning", "budgetFilter": {}}]
    server.created, server.refuse, server.polls_until_active = 0, False, 2
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _run(server: Google) -> subprocess.CompletedProcess[str]:
    url = f"http://127.0.0.1:{server.server_port}"
    env = {"BUDGETS_API": url, "BILLING_API": url, "TOKEN": "t", "WAIT_SECONDS": "0.01"}
    env |= {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PATH": os.environ["PATH"]}
    return subprocess.run(  # noqa: S603 (our own script)
        [sys.executable, str(SCRIPT), "0-0-0", "proj", "123", "5"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_waits_for_a_new_cap_and_does_not_create_a_second(google: Google) -> None:
    for _ in range(2):
        result = _run(google)
        assert result.returncode == 0, result.stderr
        assert "active: 5 USD" in result.stdout
    assert google.created == 1


def test_refusal_shows_googles_reason(google: Google) -> None:
    google.refuse = True
    result = _run(google)
    assert result.returncode == 1
    assert "403" in result.stderr and "not allowed here" in result.stderr


def test_a_lifted_cap_does_not_count(google: Google) -> None:
    google.budgets.append(
        {
            "displayName": "by hand",
            "budgetFilter": {"projects": ["projects/123"], "services": ["services/RUN"]},
            "spendCap": {"outputState": "AWAITING_NEXT_PERIOD"},
        }
    )
    result = _run(google)
    assert result.returncode == 1 and google.created == 0
    assert "AWAITING_NEXT_PERIOD" in result.stderr
