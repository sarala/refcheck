# relevance-pairs

212 manuscript and cited-work pairs for `ReferenceRelevanceJudge` (92 `dev`, 120 `test`), built by `src/refcheck/eval/build_relevance.py` from `refs-oa-200`.

- **`relevant`**: a reference from the paper's own list.
- **`unrelated`**: a reference from the list of a paper in another OpenAlex domain (physical, social, or life and health sciences together). Each paper gives one pair of each kind.
- **Splits** follow `refs-oa-200`: all usable `dev` papers and 60 `test` papers.
- **Stored fields**: OpenAlex ids and titles (CC0). Abstracts are fetched from OpenAlex when the set is run, because many cited works are not open access.

## Limitations

- Labels come from construction, not from reading. An author's own reference can be off-topic, and a cross-domain reference can be loosely relevant.
- `unrelated` pairs are far apart by design, so the set measures whether obvious mismatches are caught, not fine judgements. `tangential` has no gold label and is scored as related; its share among own references is reported.
- Works without an OpenAlex topic are left out.
