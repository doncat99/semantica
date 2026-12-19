# Embedding channel input budget

- Reason: OpenRouter Cohere accepts short text but rejects a 13,000-character
  input with HTTP 400. The model directory reports a 512-token capacity; the
  publication builder reused extraction windows up to 12,288 characters.
- Inspected revision: `fb249e509861ccc7e81acf823a26a71d3e6c0dcd`.
- Native owner: `semantic_publication_builder._extract_project_sources`,
  `_embed_source_range`, `_embedding_owner_binding`, and
  `SQLiteVecStore.read_embedding_range_binding`. Existing relay
  `contextWindowTokens` admits the channel capacity without a schema change.
- Approach: preserve extraction windows, plan separate bounded embedding
  ranges using UTF-8 byte counts as a conservative token upper bound with a
  32-token application reservation. Preserve already accepted native vector
  ranges and pending paid results. Keep source coordinates, receipts, progress,
  cancellation and bounded parallelism. No truncation or vector averaging.
- Consumers: OntoScience model selection supplies the observed embedding
  capacity through the existing relay field. Host and native artifacts must be
  aligned before packaged acceptance. No release, schema or profile revision
  increment, user-profile write or automatic rebuild is authorized here.
- Regression evidence: planner tests cover exact text coverage, Unicode,
  independent extraction ranges and paid whole-range preservation. Native
  embedding subprocess regressions additionally check reuse after reopening
  with a smaller input budget. Scheduler/long-context tests verify independent
  stage totals and source coordinates; existing test doubles now implement the
  current lazy embedding reader signature. Persistence, residency and reference
  handoff regressions passed; the final planner/long-context run passed 20 tests.
- Live isolated evidence: the same 13,000-character Cohere input was partitioned
  into 28 requests <=480 UTF-8 bytes, all HTTP 200 with 1,024 dimensions. Native
  adoption, vector search and reopening/reuse without new calls passed. The
  probe normalized provider aliases and token usage to the existing host relay
  contract; it did not run the packaged App or full document publication.
- Limitations: unknown channel capacity remains unknown; source collection
  success is not proof of account permission or real knowledge indexing.
- Upstream assessment: keep the current publication builder owner; no second
  embedding engine or retired compatibility path is introduced.

## Integration verification

Rebased onto fork `main` at `5a749b09` before publication. The overlapping phase
changes retain the current build drain, per-source execution activity and
admitted parsed-source processing revision while using separate stage windows.
The combined run of `test_native_embedding_input_budget`,
`test_native_embedding_builder`, `test_native_embedding_residency`,
`test_semantic_artifact_long_context`, `test_native_window_reference_handoff`
and `test_semantic_artifact_scheduling` passed all 76 tests after integration.
