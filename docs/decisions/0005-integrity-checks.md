# 5. Integrity checks

Date: 2026-12-15. Status: accepted.

## Decisions

- **Three retraction sources, recorded separately.** For each matched reference the `enrich` stage reads Crossref `updated-by` (publisher notices and Retraction Watch records), the Retraction Watch CSV loaded into Postgres, and OpenAlex `is_retracted`. C1 lists which sources agree; confidence drops when only one source, or only OpenAlex without a notice, reports the retraction.
- **Retraction Watch in Postgres.** `python -m refcheck.resolvers.retraction_watch` replaces the `retraction_watch` tables from the daily CSV in one transaction (about 75,000 records, about 70 MB). Author names are indexed as folded `first-forename surname` keys; initials-only names are not indexed. A scheduled reload is added with the deployment (M5).
- **Author identity from the manuscript's own record.** Published manuscripts have a DOI, and their OpenAlex record lists author ids. Parsed authors are linked to it by ORCID, full name, then surname and initial. Without a DOI, one OpenAlex title search is tried. Full author disambiguation (ROR, coauthors, topics) is deferred.
- **C5 match levels.** OpenAlex author id: `review`. Name match with a second manuscript author on the same Retraction Watch record: `review`, lower confidence. Name only: `info`, and only for authors without an OpenAlex id, because common names produce many false matches (seen on the controls of the synthetic set).
- **Checks are pure.** `checks/` reads typed stage outputs and config only, so the eval harness runs them without a database. Each returns flags and the measured shares, so thresholds can be tuned on clean lists.
- **Severity rules in code, thresholds in config.** `config/checks.toml` holds shares, minimum counts and confidence factors, with a version stored in each report. Concentration on a journal or author outside the manuscript's OpenAlex field raises severity one level.
- **C2 trusts verified identifiers.** A DOI that its own lookup verified is never flagged, even if the record redirects (Zenodo concept DOIs). A DOI cannot be confirmed when the parsed reference has no title, which happens when GROBID splits a reference; these are `info`, not mismatches.
- **Synthetic-injection set.** Real metadata injected into refs-oa-200 reference lists, one injection type per case, with controls. Recall is per injected reference (C1, C2) or per case (C3 to C5). See `eval/datasets/synthetic-injection/DATASHEET.md`.
- **HTML report with Jinja2.** Autoescaped template; manuscript-derived text is never marked safe. Jinja2 is a new runtime dependency (BSD).

## Consequences

- Each job makes one free OpenAlex lookup per matched reference, one Crossref lookup per DOI (shared with resolution through the cache) and one OpenAlex list call ($0.0001) for author retractions.
- Self-citation uses a fixed threshold. Field baselines (SPEC section 5) need a labelled sample per field and are left for later.
