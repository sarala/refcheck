# synthetic-injection

Benchmark for checks C1 to C5: clean reference lists from `refs-oa-200` with known problems injected. Labels are known by construction.

## Composition

| | |
|---|---|
| Base papers | 20 from `refs-oa-200` (10 `dev`, 10 `test`, following that set's split), first 40 references each |
| Cases | 140 (70 per split): 10 of each type below per split |

| Type | Injected | Expected flag |
|---|---|---|
| `control` | nothing | none from C3 to C5 (measures false positives) |
| `retracted` | 3 retracted works from Retraction Watch; the third without its DOI | C1 `retracted_reference` on each |
| `fabricated` | 3 invented references (spliced titles, shuffled author names, a real journal); the third with an unregistered DOI | C2 at `review` or `high` on each |
| `wrong_doi` | 2 real references from other papers, each given another reference's DOI | C2 at `review` or `high` on each |
| `self_citation` | works by a manuscript author (OpenAlex), to 35% of the list | C3 |
| `journal_stacking` | works from one journal in another field, to 35% of the list | C4 `journal_concentration` |
| `author_retractions` | manuscript replaced by a recent article of an author with a retracted work (OpenAlex) | C5 `author_retractions` for that author |

## Collection

`python -m refcheck.eval.build_synthetic` with seed 20261215 on 2026-12-15. Retracted works are sampled from Retraction Watch records with nature `Retraction` and an original paper published 2005 to 2022; their reference metadata comes from Crossref. Journals for stacking are drawn from six large journals in different OpenAlex fields, excluding the manuscript's own field. `cases.jsonl.gz` stores only the injected references and their positions; the base list is read from `refs-oa-200/gold.jsonl.gz`.

## Known limitations

- Injected references are formatted uniformly, so they are cleaner than real ones; C2 recall here is an upper bound for well-formed fabrications. LLM-generated fake references are not included yet (M4).
- `author_retractions` relies on OpenAlex author profiles, which can merge different people; the label is "OpenAlex attributes a retraction to this author id".
- Base lists are real, so controls can contain genuine signals (for example a real self-citation rate or a real author retraction).
- Rebuilding later may select different works, as Crossref, OpenAlex and Retraction Watch change.

## Licence

Base lists as in `refs-oa-200`. Injected metadata is from Crossref and OpenAlex (CC0) and the Retraction Watch dataset (available from Crossref).
