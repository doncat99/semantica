# Explorer session snapshot replacement

- Record ID: 2026-12-01-explorer-session-replace
- Date / author: 2026-12-01 / Codex
- Status: implemented and verified
- Fork base revision: a854f03724acf0684a0cbd74318a3bdc252779af
- Upstream reference: upstream commit `3ebdb951df7f3499bd6ffdd2e3c8c27468903b9b` (PR #2237)
- Related issue / PR / commits / records: upstream issue #1817; related to `2026-11-20-explorer-ui-upstream-alignment.md`

## Reason and scope

Re-importing a revised graph snapshot through Explorer currently only adds data,
so entities and relationships removed from the source remain in the running
session. Provide a user-visible, explicit replacement workflow. The replacement
scope is the in-memory Explorer session only: it does not edit the source file,
an OntoScience adopted publication, or other KnowledgeHub material. Empty or
unloadable snapshots must not clear the current session.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/explorer/session.py::GraphSession.add_nodes_and_edges`, `semantica/explorer/routes/export_import.py::import_file`, and `explorer/src/workspaces/ImportExportWorkspace/ImportExportWorkspace.tsx`.
- Actual callers / config / exports / tests / recent removals checked: `/api/import` JSON and CSV branches; `GraphSession` mutation bridge and search-index refresh; `GraphWorkspace` handling of `REMOVE_EDGE` and `REMOVE_NODE`; `tests/explorer/test_explorer_api.py`; standalone Explorer package scripts and tests.
- Decision: adapt upstream's native `GraphSession` and `/api/import` implementation; add the missing user-facing mode selection and confirmation in the standalone Explorer owner.
- Evidence no second implementation is introduced: replacement remains an operation on the current `GraphSession` and its existing `ContextGraph`; the UI calls the same `/api/import` endpoint.

## Approach and actual changes

- Changed files and why: `semantica/explorer/session.py` owns validated session replacement, cache/index refresh, annotation cleanup, count reporting and removal/reload events; `semantica/explorer/routes/export_import.py` exposes explicit `mode=add|replace`; `semantica/explorer/schemas.py` publishes response counts; `semantica/context/context_graph.py` clears stale analytics cache; the Import & Export workspace adds mode selection, replacement confirmation and result counts; backend and frontend regression tests cover the contract; `docs/reference/explorer.md` documents it.
- Contract / consumer / stored-data impact and migration or deletion targets: explicit `mode=replace` rebuilds only the running in-memory graph session; default `mode=add` retains additive behavior. No persisted schema or source file changes.
- Model / network / dependency / cost impact: none beyond the existing upload request.
- Planned but not implemented: none.

## Verification and limitations

- Commands and results: `pytest -q tests/explorer/test_explorer_api.py tests/explorer/test_import_replace.py` — 145 passed; `npm run test:import-export` — 2 passed; `npm run build` — passed; `npx eslint src/workspaces/ImportExportWorkspace/ImportExportWorkspace.tsx tests/importExportWorkspace.replace.test.tsx` — passed; `git diff --check` — passed.
- Checks not run and why: full Python test suite not run because this is an Explorer-scoped change; full Explorer lint was run and currently fails on 59 errors and 17 warnings across unrelated existing files (including existing `no-explicit-any`, unused variables and React effect rules). The changed UI and test files pass targeted ESLint.
- Known risks / unresolved questions: replacement is intentionally in-memory and lost when the Explorer process restarts; it does not update the source graph file or OntoScience publication. Upstream `3ebdb951` did not provide UI controls; this fork adds a confirmation-gated workflow to the standalone Explorer. OntoScience Knowledge Map remains read-only and does not expose this operation.

## Upstream merge assessment

- Disposition: adapt; preserve default-add semantics, add a safe explicit UI workflow, and keep the existing fork WebSocket graph-removal consumer.
- Incoming upstream revision reviewed: `3ebdb951df7f3499bd6ffdd2e3c8c27468903b9b`.
- Overlapping native owners / likely conflicts: `GraphSession`, `ContextGraph.clear`, `/api/import`, import response schema, and realtime graph removal events.
- Conditions to retain, adapt or remove this change: retain one `GraphSession.replace_nodes_and_edges` implementation and the explicit UI mode; default Add behavior remains unchanged.
- Required consumer/regression checks after merge: completed. API behavior/failure safety, search/index refresh, annotation cleanup, realtime removals, CSV replacement, UI confirmation and request mode, build and focused tests passed as recorded above.

## Dated follow-ups

