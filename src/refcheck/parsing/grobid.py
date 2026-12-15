"""Minimal GROBID REST client."""

import httpx

# Resolution happens in our code so it can be measured: GROBID consolidation stays off.
FULLTEXT_PARAMS = {
    "consolidateHeader": "0",
    "consolidateCitations": "0",
    "includeRawCitations": "1",
    "includeRawAffiliations": "1",
    "segmentSentences": "1",
}


class GrobidError(RuntimeError):
    pass


class GrobidClient:
    def __init__(self, base_url: str, timeout_seconds: float = 120) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = httpx.Timeout(timeout_seconds, connect=10)

    def is_alive(self) -> bool:
        try:
            response = httpx.get(f"{self.base_url}/api/isalive", timeout=5)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    def version(self) -> str:
        response = httpx.get(f"{self.base_url}/api/version", timeout=5)
        response.raise_for_status()
        return response.text.strip()

    def process_fulltext(self, pdf: bytes) -> bytes:
        response = httpx.post(
            f"{self.base_url}/api/processFulltextDocument",
            files={"input": ("manuscript.pdf", pdf, "application/pdf")},
            data=FULLTEXT_PARAMS,
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise GrobidError(f"GROBID returned HTTP {response.status_code}")
        return response.content
