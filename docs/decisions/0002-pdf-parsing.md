# 2. PDF parsing with GROBID

Date: 2026-12-15. Status: accepted.

## Decisions

- **GROBID 0.9.1, CRF-only image**, called with consolidation off (`consolidateHeader=0`, `consolidateCitations=0`) so all resolution happens in RefCheck and can be measured. `includeRawCitations=1` keeps the original reference string for matching and for the report; `segmentSentences=1` gives sentence-level citation contexts.
- **TEI parsed with the standard library through `defusedxml`.** TEI derives from untrusted PDFs, so entity expansion and external entities are disabled. No lxml dependency is needed for this volume.
- **Cache keyed by PDF SHA-256** in `grobid_cache`, storing the TEI and GROBID version. Re-submitting the same PDF skips GROBID.
- **Fixtures are generated in CI.** `parsing-fixtures` runs GROBID as a service container on the open access PDFs listed in `tests/fixtures/papers.toml`. Unit tests use the saved TEI and never need GROBID; integration tests run against the live container.
- Stage errors store only RefCheck's own messages or an exception type, never exception text that could echo manuscript content.
- **JATS reader as the answer key (M2).** `parsing/jats.py` turns publisher JATS XML from Europe PMC into the same `ParsedManuscript`, so GROBID output can be scored field by field and resolution can be scored against publisher reference identifiers. It reads standard `element-citation`/`mixed-citation` markup and Europe PMC's rendition (citation string plus `ext-link` identifiers and a Google Scholar link carrying the fields). Europe PMC adds some identifiers by its own matching, so the eval reports DOIs printed in the reference separately from the rest.
