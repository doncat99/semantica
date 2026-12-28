# Preserve upstream ancestry through the isolation PR

- Record ID: 2026-12-28-upstream-history
- Date / author: 2026-12-28 / Codex
- Status: verified-in-stated-scope; remote PR checks pending
- Fork base: `30d9c005464aad29ac6a27c1220811f9a6850514`
- Upstream: `e9645391bb4c69b77ea5b841aa5653ffa0835572`
- Related: [original synchronization and acceptance record](2026-12-28-upstream-sync.md), PR #1
- Head: `codex/upstream-history-20261228`
- Target: `codex/upstream-sync-20261228`; never `main`

## Reason and scope

PR #1 ported changes without making upstream commits ancestors. Its merge into
the isolation branch therefore left GitHub's upstream comparison 113 commits
behind. This correction uses a real two-parent merge of upstream/main and a new
PR targeting the isolation branch. The PR must use a merge commit, not squash or
rebase, to retain that ancestry. The old patch-only head remains historical.

## Native capability assessment

Reviewed the actual upstream merge against the accepted isolation tree,
including 59 conflicted paths and automatic source changes. Existing owners
remain `ContextGraph`, withdrawal policy, temporal conflict resolution,
`HybridSearch`/SQLite filtering, native graph file locking and MCP entrypoints,
provider defaults, strict OpenAI typed parsing, and request-local provenance.
The new upstream regressions exercise these same owners; no alternate runtime,
compatibility reader, persistence contract or package version is introduced.

## Merge decisions and actual changes

- Keep fork lazy imports and deliberate retirement of alternate context owners;
  do not restore removed grounded/temporal/storage implementations or tests.
- Keep content-based identity without device/inode identity; keep locked,
  always-current graph source refresh and refusal to overwrite invalid sources.
- Keep separate withdrawal namespaces, parsed recency, SQLite predicate
  pushdown and explicit bounded-search exhaustion errors from PR #1.
- Keep strict native OpenAI parse, current service authorization, reviewed
  dependency locks and Explorer behavior. Do not restore vulnerability ignores.
  The automatic merge removes an obsolete OpenTelemetry scanner exception.
- Adapt incoming MCP freshness and Explorer tests to current error contracts,
  unconditional refresh and rollback semantics. Retain real stdio and
  cross-process journeys for both MCP entrypoints.
- Accept upstream provider-default, deduplication property-order and splitter
  coverage, documentation corrections and Gemini tests.
- Repair `split.methods.split_llm`: omit an unspecified model so each provider
  chooses its own native default; preserve explicit model selection.
- Repair `semantic_extract.providers._with_response_metadata` and native
  OpenAI parse: preserve usage through typed validation, and never interpret
  a payload's `usage`/`response_cost` as missing request-local metadata.
- Repair `_graph_file_lock.graph_file_lock`: preserve transaction OSError
  identity and always close descriptors after failed OS lock acquisition.
- Repair console MCP `_handle` resource dispatch: return a JSON-RPC internal
  error when resource reading fails instead of logging without a response.

## Verification and limitations

All commands used the existing local Python environment, isolated temporary
graphs and mocked provider responses; no paid model calls or customer writes.

- Initial incoming regression run: 39 failed, 169 passed, 12 skipped.
  Failures included the genuine owner defects above and obsolete expectations
  for optional refresh, typed fallback and error wording.
- Provenance structured usage, upstream MCP freshness and graph file lock
  suites: 106 passed, 6 skipped, 36 subtests passed.
- Deduplication order, splitter defaults and explicit model, OpenAI/Anthropic/
  Gemini, Explorer import, native typed output, provenance tracking, dependency
  lock integrity, PDF ownership, current MCP refresh, withdrawal restore,
  filtered hybrid backends and native/Explorer auth suites:
  327 passed, 10 skipped.
- Skips reflect optional integrations unavailable locally; deprecation warnings
  remain visible. These focused checks do not claim a full root-suite, remote
  CI, cross-platform or live-model pass. Remote PR checks are pending.
- No product/package/schema/profile version change, host pin update, release,
  customer migration, main-branch write or branch deletion is included.
- Previous security CI reported five third-party orjson/Pillow advisories.
  No scanner bypass is added; a new scan must be reported on its actual result.

## Upstream merge assessment

Disposition: adapt. Preserve upstream ancestry while resolving overlapping
owners to the reviewed current implementation. Future upstream merges should
review these owners directly rather than repeat patch-only synchronization.
After committing, verify upstream is an ancestor and the behind count is zero.
The target isolation branch only gains this ancestry after the new PR is merged.
