# Upstream bugfix synchronization batch

- Record ID: 2026-12-01-upstream-bugfix-sync
- Date / author: 2026-12-01 / Codex
- Status: implemented-verified (focused checks)
- Fork base revision: a7835017
- Upstream reference: upstream/main at fetch on 2026-12-01, including 38 commits
- Related issue / PR / commits / records: upstream fixes #2230, #2232, #2233, #2234, #2241, #2243, #2244, #2247, #2248, #2249, #2250, #2265, #2271, #2284, #2289, #2296, #2301, #2306, #2308

## Reason and scope

The previous synchronization report incorrectly treated the splitter fix as the only completed bugfix and overstated its relevance to OntoScience. This batch repairs upstream defects in current native owners. Explorer `replace` and MCP graph-file refresh are excluded because they change product behavior and remain in the upgrade discussion. Dependency and security updates also remain in the upgrade discussion. Model defaults, API exports, literal metadata, token accounting, and Agno input forwarding are bugfixes and are included here, even where they are generic Semantica library paths rather than OntoScience's currently pinned worker path.

## Native capability assessment

- Existing owner and inspected files/symbols: `TextSplitter`; `MergeStrategyManager._merge_properties`; `AmazonNeptuneStore` and `FalkorDBStore` write methods; `semantica.cli.kg_query`; `NumberNormalizer.normalize_quantity`; `ReteEngine`; `semantica_mcp` abductive reasoning handler; package lazy exports in `semantica.ingest` and `semantica.reasoning`; `AgnoKnowledgeGraph._ingest_text`; LLM provider defaults and provenance; RDF `get_triplets` implementations; reasoning module docstring examples.
- Actual callers / config / exports / tests / recent removals checked: OntoScience uses `extract_grounded_window` in its production worker path, not generic `TextSplitter`; the worker protocol does not expose these generic CLI, MCP, graph-store, or package-level APIs. The Agno integration is present in this fork and its package extra is declared. A top-level package marker ensures `integrations.agno` resolves to this checkout rather than an unrelated installed package. The fixed source does not by itself change the pinned OntoScience artifact.
- Decision: repair native owners.
- Evidence no second implementation is introduced: changes remain in the existing library owners; regression tests exercise those owners and exported interfaces.

## Approach and actual changes

- Changed files and why: retain zero-overlap splitter defaults; preserve ordered merge semantics; prevent graph property names colliding with bind parameters; route configured graph queries through the configured store; preserve signed quantities; instantiate Rete conclusions with matched bindings; make MCP abductive input/output usable and JSON serializable; export existing ingest and reasoning owners; preserve request token/cost usage through structured and typed LLM calls; use current provider defaults consistently; retain RDF literal datatype/language; pass Agno's extracted dataclasses under the `GraphBuilder` input key it consumes; ensure local integration package resolution; correct reasoning examples to use defined inputs and existing APIs; remove retired model names from examples.
- Contract / consumer / stored-data impact and migration or deletion targets: library API and behavior fixes only; no persisted data format changes.
- Model / network / dependency / cost impact: no model calls were made in tests. Updated provider defaults change which upstream model is called when callers omit a model, so resulting provider availability and cost depend on those providers.
- Planned but not implemented: Explorer import replacement, MCP graph-file refresh, and dependency/security/CI baseline updates remain in the upgrade review. No applicable code bugfix from this upstream batch remains unimplemented.

## Verification and limitations

- Commands and results: consolidated targeted pytest run and `git diff --check` results are recorded in the dated follow-up below.
- Checks not run and why: full repository suite is not a gate for this focused upstream sync; affected module suites and direct reasoning-example smoke checks were run.
- Known risks / unresolved questions: product qualification requires building and testing the exact native artifact and updating its pin in a separate integration delivery.

## Upstream merge assessment

- Disposition: adapt; preserve only fixes to existing owners and keep product behavior changes out of this batch.
- Incoming upstream revision reviewed: upstream/main fetched 2026-12-01, 38 commits ahead at inspection.
- Overlapping native owners / likely conflicts: several fixes overlap the same files as this batch and require regression review after applying.
- Conditions to retain, adapt or remove this change: retain if focused regressions and existing owner tests pass; do not claim OntoScience runtime integration until its pinned artifact is qualified.
- Required consumer/regression checks after merge: run affected module tests, then the broader supported tests after the complete bugfix batch.

## Dated follow-ups

- 2026-12-01 / Codex: corrected the earlier claim that the generic splitter fix repaired OntoScience's production worker path. Current worker uses `extract_grounded_window`; the splitter change is a Semantica library bugfix only. Implemented and verified this batch's additional owners: structured/typed LLM token and cost accounting, current provider defaults, Agno GraphBuilder input, triplet literal metadata, and runnable reasoning/model examples. The fork already normalizes epoch inputs to UTC and rejects invalid ISO values through `normalize_temporal_input`; upstream #2262 targets `state_at`, which the fork deliberately removed, so no legacy API was restored. Explorer import replacement and MCP graph-file refresh remain behavior/upgrade candidates; Python/dependency/security/CI updates remain upgrade candidates. Focused verification: 1,120 passed, 24 skipped across graph_store, deduplication, normalize, reasoning, RDF store, Agno, provenance, LLM, MCP and splitter suites; reasoning examples passed a direct smoke run; `compileall` and `git diff --check` passed.

### Upstream commit disposition at reviewed revision

- Adapted and implemented: 19 upstream commits covering graph parameter binding, RDF literal fidelity, Agno GraphBuilder input, Rete conclusions, package exports, reasoning examples, LLM defaults and usage metadata, graph query configuration, ordered merge behavior, splitter defaults, MCP abductive handling, and signed-number normalization.
- Already covered by the fork's current owner: 1 commit (`23fc5bb8`, temporal input normalization). Its `state_at` API was removed; `normalize_temporal_input` already converts epoch input to UTC and rejects invalid ISO values.
- Upgrade/product review: 2 commits (`1e14db0a` MCP persisted graph-file refresh; `3ebdb951` Explorer import replacement).
- Dependency, security, Python-floor, CI and test-matrix updates deferred to the upgrade pass: 14 commits (`d0f1dd8f`, `c9ac9c6f`, `ee3bb932`, `8d410b5e`, `f191b5a8`, `b87ff61f`, `33e1381e`, `58097eb7`, `61c6675b`, `4d83266c`, `e22bdd24`, `78dae001`, `050abbe1`, `63eabcc2`).
- Incidental upstream metadata/merge commits with no fork behavior to port: 2 commits (`9f5796bb`, `5709e86a`).
