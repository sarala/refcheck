"""Build parsing fixtures: GROBID TEI from each fixture PDF.

Usage: python scripts/make_tei_fixtures.py --grobid http://localhost:8070 --out fixtures-out
"""

import argparse
import sys
import tomllib
from pathlib import Path

import httpx

from refcheck.parsing.grobid import GrobidClient

USER_AGENT = "refcheck-fixtures/0.1 (+https://github.com/sarala/refcheck)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--grobid", required=True)
    parser.add_argument("--manifest", default="tests/fixtures/papers.toml")
    parser.add_argument("--out", default="fixtures-out")
    args = parser.parse_args()

    papers = tomllib.loads(Path(args.manifest).read_text())["paper"]
    out = Path(args.out)
    (out / "tei").mkdir(parents=True, exist_ok=True)
    grobid = GrobidClient(args.grobid, timeout_seconds=180)
    failures = 0
    with httpx.Client(
        follow_redirects=True, timeout=60, headers={"User-Agent": USER_AGENT}
    ) as http:
        for paper in papers:
            response = http.get(paper["pdf_url"])
            if response.status_code != 200 or not response.content.startswith(b"%PDF-"):
                print(
                    f"FAIL download {paper['slug']}: HTTP {response.status_code}", file=sys.stderr
                )
                failures += 1
                continue
            tei = grobid.process_fulltext(response.content)
            (out / "tei" / f"{paper['slug']}.tei.xml").write_bytes(tei)
            print(f"ok {paper['slug']}: {len(response.content)} bytes PDF, {len(tei)} bytes TEI")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
