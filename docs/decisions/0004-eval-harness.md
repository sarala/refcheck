# 4. Evaluation harness

Date: 2026-12-15. Status: accepted.

## Decisions

- **Gold from publisher JATS, not hand labels.** `refs-oa-200` takes the reference list of each paper from its Europe PMC JATS XML (`parsing/jats.py`). Reference DOIs come from the publisher markup or from Europe PMC's own linking; either way they are independent of RefCheck. References without a gold DOI are reported but not scored.
- **Two modes.** `jats` feeds the gold references to the resolver with DOI, PMID and PMCID removed from the fields and the text: it measures search-based resolution alone and needs no GROBID. `grobid` parses the PDF, aligns the result to the gold list (order-preserving Needleman-Wunsch on text similarity) and measures parsing and resolution end to end, including references GROBID loses.
- **Metrics.** Precision, recall and F1 of the predicted DOI against gold; abstentions (ambiguous or unresolved) count against recall, not precision. Also: recall on references without a DOI in the input, how often an abstained reference had the right top candidate (the ceiling for the M4 judge), expected calibration error, parsing field accuracy, p50/p95 latency, API calls, cache hit rate and OpenAlex cost per paper at the paid price.
- **Frozen API cache.** Runs use a file-backed SQLite cache that never expires, kept between CI runs with `actions/cache`. Before/after runs then see identical Crossref and OpenAlex responses, so differences come from the code. `api_errors` in the summary flags a run hit by rate limits or outages.
- **Splits.** Each paper's split comes from a hash of its PMCID (25% `dev`, 75% `test`). Tuning uses `dev`; reported numbers come from `test`.
- **Code in the package.** The harness lives in `src/refcheck/eval/` so it is typed and tested with the rest; `eval/` holds data and runs.
