# refs-oa-200

Reference resolution and parsing benchmark: 200 open access research papers with the publisher's reference list as gold.

## Composition

| | |
|---|---|
| Papers | 200 (47 `dev`, 153 `test`) |
| References | 9,337 (median 40.5 per paper, range 15 to 117) |
| References with a gold DOI | 8,115 (87%) |
| Years | 2016 to 2024, 19 to 23 papers each |
| Journals | 164, at most 2 papers each |
| Publishers (DOI prefix) | 63, at most 15 papers each |
| Licence | CC BY, all papers |

## Collection

1. Candidates: Europe PMC search `OPEN_ACCESS:y AND LICENSE:"cc by" AND HAS_PDF:y AND IN_EPMC:y AND SRC:MED`, one page of 150 per publication month, 2016 to 2024 (one month was unavailable during the build), shuffled with a fixed seed.
2. Each candidate's latest version is read from the PMC Open Access subset on AWS Open Data (`pmc-oa-opendata`), which holds the publisher JATS and the PDF.
3. A paper is kept if its JATS has 15 to 120 references, at least half with a DOI, and the journal and publisher caps allow it. A first pass balances years, a second fills any shortfall.
4. Split by a hash of the PMCID (25% `dev`).

Built with `python -m refcheck.eval.build_refs_oa` on 2026-12-15. The committed `manifest.csv` and `gold.jsonl.gz` are the dataset; rebuilding later may select different papers.

## Gold labels

`gold.jsonl.gz` holds each paper's reference list parsed from JATS by `refcheck.parsing.jats`: text, title, authors, venue, year, volume, pages and identifiers. DOIs are those in the publisher's markup. PMC adds some identifiers by its own linking, so a small share of gold DOIs come from an automated matcher rather than the authors.

## Known limitations

- PubMed-indexed papers only, so biomedicine and life sciences dominate; humanities and computer science are under-represented.
- References without a DOI (books, reports, web pages: 13%) cannot be scored for resolution.
- A gold DOI can be wrong where the author or publisher printed a wrong one; such cases count as RefCheck errors.
- Papers are published, so some cited works may now be indexed with updated metadata.

## Licence

Article metadata and reference lists are from CC BY articles; attribution is the article DOI in `manifest.csv`. PDFs are not redistributed: `manifest.csv` lists where to fetch them.
