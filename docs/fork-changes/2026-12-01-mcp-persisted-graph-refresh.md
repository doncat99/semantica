# MCP persisted graph refresh

- Record ID: 2026-12-01-mcp-persisted-graph-refresh
- Date / author: 2026-12-01 / Codex
- Status: implemented and verified
- Fork base revision: `8d6ff552ba6652d02f7170feb996a4fe4314db12`
- Upstream reference: `1e14db0af8d78890b9a1513b49bef264cbb59e9b` (PR #1994)
- Related issue / PR / commits / records: MCP persisted graph source freshness

## Reason and scope

When `SEMANTICA_KG_PATH` is configured, both MCP entry points loaded the graph
once and kept serving the in-memory instance. A graph snapshot published by a
separate process was invisible until restart, and a later MCP save could replace
that newer snapshot. Add an opt-in refresh and stale-write refusal contract;
default startup-only behavior remains unchanged.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/mcp_server/__init__.py::_get_graph`, `semantica_mcp/mcp/session.py::get_graph`, and mutation handlers in both MCP tool trees.
- Actual callers / config / exports / tests / recent removals checked: console MCP tool handlers and graph summary resource; package MCP tool handlers and resources; every `SEMANTICA_KG_PATH` save site; `tests/context/test_decision_persistence_pr967.py`; `tests/test_mcp_package_persistence.py`.
- Decision: extend both existing session owners and use one shared `semantica.context._graph_cache._PersistedGraphCache` implementation for file revision validation and candidate graph loading.
- Evidence no second implementation is introduced: both sessions call the shared cache; all graph mutations use their session's save helper, and loading remains `ContextGraph.load_from_file()`.

## Approach and actual changes

- Changed files and why: `semantica/context/_graph_cache.py` owns stable revision comparison, candidate loading, stale-write refusal and failed-save invalidation; console/package MCP sessions invoke it when enabled; mutation handlers route persistence through the session save helper; both MCP references explain opt-in operation and a publisher/client scenario; `tests/test_mcp_graph_source_refresh.py` checks both entry points.
- Contract / consumer / stored-data impact and migration or deletion targets: `SEMANTICA_KG_AUTO_RELOAD=true` with `SEMANTICA_KG_PATH` refreshes changed revisions before graph operations. Missing/invalid/changing sources refuse graph operations until repaired. A newer publication detected before save is not overwritten; the next operation reloads it. The default stays startup-only. No schema migration.
- Model / network / dependency / cost impact: no new dependency, network call, or model call; enabled mode performs file metadata checks for graph operations and loads only changed snapshots.
- Planned but not implemented: none.

## Verification and limitations

- Commands and results: `uv run --frozen pytest -q tests/test_mcp_graph_source_refresh.py` — 6 passed; `uv run --frozen pytest -q tests/test_mcp*` — 242 passed, 8 skipped, 39 subtests passed; `uv run --frozen ruff check` on changed Python owners and the new test — passed; `uv run --frozen ruff format --check` on new Python files — passed; `git diff --check` — passed.
- Checks not run and why: full repository test suite not run; this change is scoped to MCP persistence and both MCP entry points.
- Known risks / unresolved questions: revision checks are not cross-process locks; independent writers must coordinate across the check-to-save interval. Reload replaces the graph object and does not update references retained by external in-process callers. Vector-store cache lifecycle is unchanged. Existing datetime and optional Gemini deprecation warnings appeared in regression tests.

## Upstream merge assessment

- Disposition: adapt; retain the upstream opt-in contract while sharing the revision cache across both fork entry points and preserving the fork's native session/mutation owners.
- Incoming upstream revision reviewed: `1e14db0af8d78890b9a1513b49bef264cbb59e9b`.
- Overlapping native owners / likely conflicts: graph session singletons, mutation persistence and MCP reference docs.
- Conditions to retain, adapt or remove this change: keep the opt-in flag, changed-source candidate load, refusal on stale writes, failed-save invalidation and default startup-only semantics; no parallel persistence path.
- Required consumer/regression checks after merge: both MCP session loaders, both graph-mutation surfaces, repaired-source recovery and existing MCP persistence/link regressions; completed as listed above.

## Dated follow-ups
