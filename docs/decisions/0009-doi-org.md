# 9. Confirm unregistered DOIs at doi.org

Date: 2026-12-23. Status: accepted.

## Context

C2 reported a cited DOI as "not registered" when it was in neither Crossref nor OpenAlex. Other agencies (DataCite, mEDRA, JaLC and more) also register DOIs, and OpenAlex does not cover all of them, so a genuine reference could be flagged as fabricated.

## Decision

A DOI in neither index is looked up in the doi.org REST API (`/api/handles/<doi>`), which knows every registered DOI. The flag follows the answer:

| doi.org | No match by search | Matched by search |
|---|---|---|
| Not registered | `fabricated_doi`, high | `doi_not_registered`, review |
| Registered | `unindexed_doi`, info | `unindexed_doi`, info |
| No answer | `unverified_doi`, info | `unverified_doi`, info |

- Only the API's own "handle not found" response counts as not registered. Any other error means no answer.
- Answers are cached for one day, so a newly registered DOI is not reported as missing for long.
- doi.org is not asked when Crossref or OpenAlex fails; the DOI stays unverified, as before.

The record found for a cited identifier is now always kept among the stored candidates. It could be cut from the list when a search returned many better ones, and C2 then reported a DOI of a different work as "not registered".

## Consequences

- A fake reference that borrows a real DOI missing from both indexes gets `info`, not `high`. Reading the title from the registration agency would close this gap.
- No new dependency and no cost.
