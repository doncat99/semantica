# Upstream bugfix synchronization batch

- Record ID: 2026-12-01-upstream-bugfix-sync
- Date / author: 2026-12-01 / Codex
- Status: implemented-unverified
- Fork base revision: a7835017
- Upstream reference: upstream/main at fetch on 2026-12-01, including 38 commits
- Related issue / PR / commits / records: upstream fixes #2230, #2234, #2243, #2244, #2249, #2250, #2265, #2271, #2284, #2296, #2306

## Reason and scope

The previous synchronization report incorrectly treated the splitter fix as the only completed bugfix and overstated its relevance to OntoScience. This batch repairs additional upstream library defects in the current native owners. Explorer `replace` and MCP graph-file refresh are excluded because they change product behavior and remain in the upgrade discussion. Dependency, model-default, API-surface, and other general bugfix candidates are assessed separately in follow-ups.

## Native capability assessment

- Existing owner and inspected files/symbols: `TextSplitter`; `MergeStrategyManager._merge_properties`; `AmazonNeptuneStore` and `FalkorDBStore` write methods; `semantica.cli.kg_query`; `NumberNormalizer.normalize_quantity`; `ReteEngine`; `semantica_mcp` abductive reasoning handler; package lazy exports in `semantica.ingest` and `semantica.reasoning`.
- Actual callers / config / exports / tests / recent removals checked: OntoScience uses `extract_grounded_window` in its production worker path, not generic `TextSplitter`; the worker protocol does not expose these generic CLI, MCP, graph-store, or package-level APIs. The fixed source does not by itself change the pinned OntoScience artifact.
- Decision: repair native owners.
- Evidence no second implementation is introduced: changes remain in the existing library owners; regression tests exercise those owners and exported interfaces.

## Approach and actual changes

- Changed files and why: retain zero-overlap splitter defaults; preserve ordered merge semantics; prevent graph property names colliding with bind parameters; route configured graph queries through the configured store; preserve signed quantities; instantiate Rete conclusions with matched bindings; make MCP abductive input/output usable and JSON serializable; export existing ingest and reasoning owners.
- Contract / consumer / stored-data impact and migration or deletion targets: library API and behavior fixes only; no persisted data format changes.
- Model / network / dependency / cost impact: none in the fork test scope.
- Planned but not implemented: further general-library bugfixes are tracked in the dated follow-up below.

## Verification and limitations

- Commands and results: targeted pytest run covering the changed owners and new regressions: 160 passed, 3 subtests passed; `git diff --check` clean.
- Checks not run and why: full repository suite is deferred until remaining upstream bugfixes are applied.
- Known risks / unresolved questions: none for the tested owner paths; product qualification requires building and testing the exact native artifact and updating its pin in a separate integration delivery.

## Upstream merge assessment

- Disposition: adapt; preserve only fixes to existing owners and keep product behavior changes out of this batch.
- Incoming upstream revision reviewed: upstream/main fetched 2026-12-01, 38 commits ahead at inspection.
- Overlapping native owners / likely conflicts: several fixes overlap the same files as this batch and require regression review after applying.
- Conditions to retain, adapt or remove this change: retain if focused regressions and existing owner tests pass; do not claim OntoScience runtime integration until its pinned artifact is qualified.
- Required consumer/regression checks after merge: run affected module tests, then the broader supported tests after the complete bugfix batch.

## Dated follow-ups

- 2026-12-01 / Codex: corrected the earlier claim that the generic splitter fix repaired OntoScience's production worker path. Current worker uses `extract_grounded_window`; the splitter change is a Semantica library bugfix only. Upstream bugfix candidates still being audited include structured/typed LLM usage accounting, stale provider model defaults, temporal normalization, Agno graph-builder input, and triplet literal metadata.
