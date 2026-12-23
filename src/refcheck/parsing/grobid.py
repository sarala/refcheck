"""Minimal GROBID REST client."""

from collections.abc import Callable

import httpx

# Resolution happens in our code so it can be measured: GROBID consolidation stays off.
FULLTEXT_PARAMS = {
    "consolidateHeader": "0",
    "consolidateCitations": "0",
    "includeRawCitations": "1",
    "includeRawAffiliations": "1",
    "segmentSentences": "1",
}


# Answers of a busy or starting server (Cloud Run), worth another attempt.
RETRY_STATUSES = frozenset({429, 502, 503, 504})


class GrobidError(RuntimeError):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"GROBID returned HTTP {status_code}")
        self.transient = status_code in RETRY_STATUSES


def google_id_token(audience: str) -> str:
    """Identity token of the running service account, for a private Cloud Run service."""
    from google.auth.transport.requests import Request
    from google.oauth2.id_token import fetch_id_token

    token: str = fetch_id_token(Request(), audience)
    return token


class GrobidClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 120,
        token: Callable[[str], str] | None = None,
    ) -> None:
        self._token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = httpx.Timeout(timeout_seconds, connect=10)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token(self.base_url)}"} if self._token else {}

    def is_alive(self) -> bool:
        try:
            response = httpx.get(f"{self.base_url}/api/isalive", headers=self._headers(), timeout=5)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    def version(self) -> str:
        response = httpx.get(f"{self.base_url}/api/version", headers=self._headers(), timeout=30)
        response.raise_for_status()
        return response.text.strip()

    def process_fulltext(self, pdf: bytes) -> bytes:
        response = httpx.post(
            f"{self.base_url}/api/processFulltextDocument",
            files={"input": ("manuscript.pdf", pdf, "application/pdf")},
            data=FULLTEXT_PARAMS,
            headers=self._headers(),
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise GrobidError(response.status_code)
        return response.content
