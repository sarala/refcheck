import json
import os
from pathlib import Path
from typing import Any

import pytest
import vcr

from refcheck.resolvers.settings import ResolutionConfig, load_resolution_config

CASSETTES = Path(__file__).parents[2] / "cassettes"
_DROP_RESPONSE_HEADERS = {
    "set-cookie",
    "x-api-pool",
    "x-rate-limit-limit",
    "cf-ray",
    "nel",
    "report-to",
}


# Fields the resolvers never read. Dropped to keep cassettes small and free of contact details.
_DROP_FIELDS = {
    "reference",
    "affiliation",
    "affiliations",
    "raw_affiliation_strings",
    "institutions",
    "countries",
    "raw_author_name",
    "license",
    "link",
    "assertion",
    "funder",
    "abstract",
}


def _prune(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _prune(v) for k, v in value.items() if k not in _DROP_FIELDS}
    if isinstance(value, list):
        return [_prune(v) for v in value]
    return value


def _scrub_response(response: dict[str, Any]) -> dict[str, Any]:
    headers = response.get("headers", {})
    for name in list(headers):
        if name.lower() in _DROP_RESPONSE_HEADERS:
            del headers[name]
    body = response.get("body", {}).get("string")
    if body:
        try:
            pruned = json.dumps(_prune(json.loads(body)), ensure_ascii=False)
        except ValueError:
            return response
        response["body"]["string"] = pruned.encode() if isinstance(body, bytes) else pruned
        for name in list(headers):
            if name.lower() == "content-length":
                headers[name] = [str(len(pruned.encode()))]
    return response


def recorder() -> vcr.VCR:
    """Replays cassettes; never touches the network unless VCR_RECORD_MODE is set."""
    return vcr.VCR(
        cassette_library_dir=str(CASSETTES),
        record_mode=os.environ.get("VCR_RECORD_MODE", "none"),
        filter_headers=["authorization", "cookie", "user-agent"],
        filter_query_parameters=["api_key", "mailto", "email"],
        before_record_response=_scrub_response,
        decode_compressed_response=True,
    )


@pytest.fixture(scope="session")
def fast_config() -> ResolutionConfig:
    """Production config; on replay the rate limits are lifted so tests do not sleep."""
    config = load_resolution_config("config").model_copy(deep=True)
    if os.environ.get("VCR_RECORD_MODE"):
        return config
    config.crossref.public.query_rps = config.crossref.public.lookup_rps = 1000
    config.openalex.rps = config.doi_org.rps = 1000
    return config
