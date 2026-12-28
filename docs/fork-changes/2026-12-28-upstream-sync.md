# Upstream synchronization through a branch-targeted PR

## Ancestry correction (2026-12-28)

PR #1 was merged into the isolation branch at `30d9c005`, but its patch-port
approach did not include upstream ancestry. GitHub therefore still reported
113 upstream commits missing. The [history correction](2026-12-28-upstream-history.md)
records the real merge, conflict decisions, additional owner repairs and
regressions. It supersedes the patch-only synchronization strategy, while
preserving this earlier implementation and acceptance history.

- Record ID: 2026-12-28-upstream-sync
- Date / author: 2026-12-28 / Codex
- Status: verified-in-stated-scope; draft PR pending the explicit limitations below
- Fork base revision: `cd561e679632dc5050223dd4667bdaf388a9bb3c`
- Upstream reference: `e9645391bb4c69b77ea5b841aa5653ffa0835572`
- Merge base: `39cf7216d2326b012436efebf8a227e82f37dd3b`
- Related records: [previous bugfix batch](2026-12-01-upstream-bugfix-sync.md), [current-path assessment](2026-12-01-upstream-current-path-bugfixes.md), [security batch](2026-12-01-upstream-security-upgrades.md)
- PR base: `codex/upstream-sync-20261228`; PR head: `codex/upstream-sync-20261228-changes`

## PR review corrections (2026-12-28)

- Inspected revision: `380a3d31303c6aa9186f25d8eb018ef2b11148bd`.
- Repaired native `ContextGraph._load_json_checked`: node and edge source
  declarations are screened in separate ID namespaces through the existing
  `WithdrawalPolicy.find_withdrawn` owner. A safe declaration cannot overwrite
  another kind's withdrawn declaration or hide its provenance history.
  Refusal details identify `entity_kind`; graph state and retractions remain
  unchanged on refusal. File digest and provenance revision checks still run
  before installation under the graph lock.
- Repaired native `ConflictResolver._resolve_by_recency`: only parsed timestamps
  participate in selection, including epoch zero. Removed raw/string comparison;
  entirely missing or invalid timestamps produce an unresolved result.
- Updated the existing snapshot and temporal-resolution regression owners.
  The edge-only withdrawal test now withdraws only the edge, proving that the
  edge check itself refuses restoration rather than relying on withdrawn nodes.
- Red evidence: 17 failed, 29 passed across the two regression files before
  source fixes. Focused verification after fixes: 118 tests and 31 subtests
  passed across snapshot withdrawal, conflict resolution, native relation access,
  native snapshot/context, artifact recovery and snapshot retirement tests.
- No public persistence/schema/product version changes, user-profile writes,
  network/model calls, host dependency updates, release or merge are included.
- Upstream assessment: these are corrections to the selectively ported snapshot
  withdrawal and recency changes; no alternative owner or legacy path is added.
- Limitations: this focused run does not establish full PR CI health. The prior
  review found an unchanged Explorer theme assertion, a CI dependency hash
  installation failure, and CodeQL findings; those are outside these two fixes.

## Continued PR acceptance corrections (2026-12-28)

- Inspected revision: `139abdab0ca1fd98dfd270e067a2c4aaf2ffe7ca`.
- Native owners: `HybridSearch.search`, `MetadataFilter.matches`, and
  `SQLiteVecStore.search`. SQLite now applies hybrid predicates in its existing
  candidate-ID subquery before KNN. A connection-local SQLite callback delegates
  to `MetadataFilter.matches`; it does not introduce a second filter evaluator.
  The callback runs under the store lock and is removed on success or failure.
  Only metadata for the candidate predicate is decoded one row at a time;
  Python does not retain the corpus vectors or a full metadata list. Existing
  dictionary filters intersect with hybrid predicates. This does not add a
  metadata index: unindexed metadata filtering still traverses scoped metadata.
- Hybrid SQLite queries request the actual top-k, avoiding the widening window
  that previously requested 8192 results against sqlite-vec's 4096 limit.
  Unsupported SQLite top-k values now raise `ValidationError` explicitly.
- Other persistent backends retain their current bounded candidate-search path.
  Its initial window is capped; exhausting the candidate limit without enough
  matches now raises `ProcessingError` with candidate, match and requested counts
  rather than reporting an incomplete search as a complete empty/partial result.
  Native predicate pushdown for those other backends is not claimed here.
- Red evidence: all five added hybrid regressions failed before source repair.
  Isolated SQLite regression data places the match at rank 10002, then closes
  and reopens the database before searching. Tests cover scalar, list, null,
  object, literal-key, range and conjunction semantics, read-only reopen and
  connection reuse after a predicate exception.
- CI dependency installation: corrected stale hashes for the existing pins
  `opentelemetry-api==1.45.2`, `opentelemetry-sdk==1.45.2` and `tornado==6.6.1`.
  Hashes were checked against official PyPI release JSON and existing uv.lock
  artifacts, without downloading distributions or disabling hash enforcement.
  Added an offline cross-lock source-distribution integrity regression; it failed
  on exactly those three packages before correction. Package versions are unchanged.
- Explorer's minimap regression now asserts the current workspace theme tokens
  instead of retired hardcoded dark colors. Product UI is unchanged.
- Added type-only declarations for lazy withdrawal exports, preserving runtime
  lazy loading while making their public types visible to static analysis.
  The intentional invalid-call regression uses pytest's callable form, preserving
  its TypeError expectation without a statically invalid direct call.
- A broader vector regression exposed a fixture using two-dimensional vectors
  with the default store dimension. The fixture now declares dimension 2, as its
  sibling tests do; production dimension validation remains enforced.
- Focused evidence: 141 Python tests passed, 11 skipped; Explorer graph-workspace
  suite passed all 162 tests. Explorer TypeScript/Vite production build passed.
  The 61 changed Python test files passed: 1966 passed, 21 skipped, 3 xpassed,
  24 subtests passed. Three non-strict XPASS remain visible rather than being
  counted as ordinary passes.
- The full vector directory run initially reported 26 failures. One was an
  import-scope regression from this correction: fixed by importing the predicate
  type only during hybrid queries, preserving a scoped SQLite backend import.
  The import-scope and SQLite owner rerun passed all 68 tests.
  The remaining 25 failures were reproduced using source modules loaded directly
  from the pre-correction `139abdab` HEAD: 25 failed, 62 passed, 4 xfailed across
  the five affected files. They involve existing default/decision embedding
  dimension mismatches, zero-vector fixtures and strict-XPASS dispatch tests.
  These are still acceptance gaps; no full-suite or remote CI pass is claimed.
- No product/schema/profile version changes, real-profile writes, model calls,
  host pins, release or merge are part of these corrections. Official metadata
  reads and PR CI inspection are the only external reads used for verification.

## Reason and scope

The user requested a new branch from current fork main and synchronization using
a pull request, explicitly targeting a branch instead of main. The published
base branch is the exact inspected origin/main revision. Neither main nor a host
dependency pin is changed. No merge commit or direct upstream merge is used:
reviewed upstream patches are applied and adapted in this change branch.

At inspection, Git ancestry reports 287 fork-only and 113 upstream-only commits.
Ancestry alone overstates missing behavior: the first 38 upstream commits
through `a71639c3` were already assessed and selectively ported in the records
above. The new patch baseline is therefore `a71639c3..e9645391` (75 commits).
The table below inventories all 113, including pending/excluded work.
Because this is a patch port without upstream merge ancestry, GitHub's
"commits behind" counter will not become zero after this PR.

## Native capability assessment

- Extraction: `semantic_extract/providers.py::OpenAIProvider` and
  `semantic_publication_builder` remain the native owners. Preserve strict
  Pydantic parsing, request recovery, grounded extraction and durable receipts.
  No instructor path replaces the native typed parser.
- Context: `ContextGraph.load_from_file`, `_PersistedGraphCache`,
  `GraphSession` and MCP session access retain their existing ownership.
  Preserve fork lazy exports, shared writer locks, read-only/source-path state
  and always-on refresh. Do not restore retired temporal/storage owners.
- Provenance: MCP now reads the configured `ProvenanceManager` store using one
  native lineage snapshot, with explicit missing/invalid/integrity states.
  Graph metadata and alternative-manager rereads are removed from this path.
- Parsing/export: existing email, CSV, RDF, Arrow and Parquet owners receive
  the upstream corrections. PDF and Docling reader ownership is unchanged.
- New OHI integration delegates RDF parsing to `OntologyIngestor`; its optional
  SDK is gated. No second ontology parser or product object system is added.
- Callers inspected include Explorer HTTP routes/session, CLI, MCP tools,
  generic extraction callers and native worker dispatch. Relevant existing
  regressions and fork change records were inspected before resolving conflicts.

## Approach and actual changes

- Harden RDF/JSON-LD remote reads, SPARQL/Cypher/SQL parameters, SSRF and robots
  handling, bounded enrichment dedup and authenticated HTTP build.
- Add extra_body forwarding while preserving the strict typed-response schema
  and nonstreaming behavior. Native service auth never accepts an environment
  key or anonymous opt-in in place of its own key.
- Port graph analytics/temporal fixes, Qdrant count/update/reopen, filtered
  vector search, pipeline override isolation and relationship seed merging.
- Port inline-content detection, CSV BOM/data-row windows, attachment/body
  separation, zero character offsets, nested confidence and chunk spans.
- Add optional provenance withdrawal screening to JSON snapshot restore and
  annotation export/import in the existing GraphSession.
- Add disposable directory-stat observations for graph-cache invalidation.
  No inode/device reads, persisted identity changes or query-time full hashes
  are introduced.
- Refresh compatible Python, Explorer and workflow pins; keep custom
  `docling-slim==2.149.0+ontoscience.1` and
  `docling-ibm-models==4.0.4+ontoscience.3` release URLs.
  General locks use the reviewed upstream LiteLLM 1.102.2,
  cryptography 50.0.2 and OHI SDK 0.18.7 versions.
- Extend PR-only CI/security/docs/CodeQL target filters to the synchronization
  branch family; main push and artifact publication triggers retain their
  existing boundaries.
- Adapt upstream tests to fork contracts: nonzero offline vector fixtures,
  explicit authenticated loopback exception in the outbound HTTP policy,
  strict typed-provider mocks and current native provenance shape.

### Contract, deletion and customer-data boundary

No product version, worker protocol, persistent-schema revision or profile
upgrade is incremented. Existing customer profiles are untouched. The optional
withdrawal check is a native owner policy, not an old/new persistence reader.
New annotation metadata travels through the current JSON import/export owner.
No release artifact, worker platform bundle or OntoScience pin is published.

Upstream performance tests referring to removed storage/temporal/concurrency
owners are not restored. Upstream eager context exports, inode/device cache
fields and generic-manager provenance fallbacks are not imported.

## Previous batch assessment (38 commits)

The December 1 bugfix record documents 19 adapted fixes, one temporal
normalization fix already owned by the fork, 14 dependency/support/CI commits,
two product behavior changes and two incidental metadata/merge commits.
The current fork contains the subsequent native Explorer replace and
MCP refresh implementations; those owners are preserved, not replaced with
upstream's unlocked or optional-refresh alternatives.
The security record documents the Python 3.11.5 floor and prior advisory fixes.
These historical claims are references to those records; this PR does not
claim a new platform-artifact validation of them.

## Verification and limitations

Local, isolated tests use temporary fixtures with
`HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`.

- All changed Python test files: **1,864 passed, 21 skipped, 3 xpassed**,
  24 passing subtests, 88.13 s. No failing test in that selection.
  Non-strict existing xfail markers account for xpasses; no pass criteria
  are relaxed here.
- Native worker/build/recovery/result-identity/Docling/provenance selection:
  **69 passed**, 11.22 s.
- Earlier focused strict output/restore/cache/annotation/build auth run:
  **74 passed**, 2.66 s; included behavior is also covered by the larger run.
- CLI/outbound policy/reasoning/PDF ownership selection after fixture repair:
  **585 passed, 3 skipped, 3 xpassed**, 57.58 s.
- Explorer `npm ci --ignore-scripts` and `npm run build`: passed.
- Explorer graph store/plugin/import-export selection: **10 passed**.
- Explorer graph-workspace: **161 passed, 1 failed**. The failing minimap
  assertion expects hardcoded `#0b1625`, while the baseline native owner
  uses `var(--ws-surface)`. Both source and test are unchanged by this PR;
  no baseline is silently promoted. The broader frontend suite is not green.
- `uvx --from uv==0.13.7 uv lock --check`: passed after regeneration.
  Main CI and open-ontologies locks are regenerated with their owner commands.
- `git diff --check`: passed during validation; repeated before commit.

### Explicit pending work / non-passes

1. Upstream `9a125648` cannot be imported as-is: Transformers 5.25.0 requires
   `huggingface-hub>=2.4,<3`, while the pinned fork Docling IBM wheel requires
   `huggingface-hub>=0.23,<2`. The actual resolver rejected this combination.
   Keep 5.17.0; a compatible Docling owner artifact and separate qualification
   are required before claiming the Transformers advisory upgrade complete.
2. `npm audit` reports four issues: parse5, jsdom and @types/jsdom (high),
   and semver (moderate). This is audit evidence after the upstream update,
   not an assertion that the updated dependencies are vulnerability-free.
   Do not automatically accept a breaking npm audit fix or upstream's new
   Python advisory waivers.
3. Full repository Python tests, actual cloud/vector service calls, live OHI,
   Linux/Windows native worker builds, Docker image scan, packaged OntoScience
   acceptance and host integration have not run. A source PR is not artifact
   qualification or deployment.
4. Shared-auth native-service and HTTP build regressions: **13 passed**,
   1.43 s, including rejection of environment/anonymous credentials for
   a native service. Final uv lock check passed with 464 resolved packages.

## Upstream merge assessment

Disposition: **adapt** compatible behavior, retain named fork owners and
**pending** the incompatible Transformers upgrade. Release-only metadata is
**dropped**; existing version is retained. New upstream advisory waivers are
not adopted. This PR must remain draft until reviewers resolve the stated
dependency/security and baseline-test gaps or explicitly scope the delivery.
No main merge or release is authorized by this record.

## Continued fixture and core-contract acceptance (2026-12-28)

The subsequent complete vector-store run resolves the 25 previously recorded
baseline failures without changing production validation or adding waivers.
Native owners inspected are `VectorStore` dimension/nonzero validation,
`EmbeddingGenerator`, and `decision_vector_methods.set_global_vector_store`.
The affected five workflow/facade/parallel test modules previously used zero
vectors for successful writes, mixed 4/128/384-dimensional fixtures, assumed an
ignored caller-supplied in-memory ID, or depended on global store leakage.
An opt-in fixture in `tests/vector_store/conftest.py` supplies deterministic
384-dimensional embeddings and restores the global store after each test.
This verifies storage and workflow behavior, not model retrieval quality.
Dispatch tests retain their strict expected failures and now reach dispatch
rather than swallowing zero-vector validation errors. Business assertions and
parallel timing budgets remain in place.

- Affected five-module selection: **85 passed, 6 xfailed**, 3.45 s.
- Complete `tests/vector_store`: **782 passed, 62 skipped, 7 xfailed,
  2 xpassed**, 9.37 s. Existing skips/expected failures are not acceptance passes.
- Remote CodeQL analysis and its alert gate now pass for `eb9643fe`.
- Remote build exposed `test_core_dependencies_count`, which still required
  22 core dependencies. Production `pyproject.toml` removed unconditional
  `grpcio`, `pyarrow`, and `scikit-learn` in `9bb3ad16`; the November sync record
  explicitly preserves that boundary. The assertion now checks the exact
  existing 19-package core, retaining set equality and count checks. No
  production dependency, version, or CI gate is relaxed.
- Before this assertion correction: **1 failed, 27 passed** locally, matching
  the remote failure. Final focused verification is recorded below.
- Core-only/PDF owner/docs-check/reasoning selection after correction:
  **408 passed, 1 skipped**, 6.03 s. A first local attempt could not find the
  tracked `docs_check.py` because this checkout is sparse; materializing that
  unchanged file resolved the environment failure. No checker bypass was added.

Upstream assessment: adapt upstream tests to the fork's existing native
contracts; do not restore removed core dependencies or bypass vector validation.
PR acceptance remains pending remote CI/security and the earlier explicit gaps.
No main merge, dependency artifact publication, or host update is performed.

Remote security run `52293052481` completed with a failing dependency-audit
gate: `orjson==3.12.0` has PYSEC-2026-4403 through PYSEC-2026-4406;
`pillow==13.0.0` has CVE-2026-137940; `transformers==5.17.0` has
CVE-2026-145808 (the report names 5.25.0 as fixed, subject to the previously
recorded Docling resolver conflict). Bandit's high-severity gate passed.
These are unresolved findings, not waived or fixed by the fixture corrections.
The two custom Docling distributions are not auditable by PyPI name; their
immutable artifact qualification remains separate.

## Full-suite collection corrections (2026-12-28)

Remote CI `52294393482` passed the previous frontend and core-only gates, then
stopped on three full-suite collection errors. Native owners inspected:
`DocumentParser` lazy format properties, each standalone format parser,
`source.source_content_revision`, and the offline paid-result rebind script.
The parser regression imported format classes from a module which deliberately
does not re-export them; imports now refer directly to their canonical owners.
The rebind script used Python-3.12-only `itertools.batched` despite the declared
3.11 floor; its two loops now use the existing bounded `islice` pattern with
the same 128-operation transaction bound. No migration is executed on customer
data and no migration revision changes. Finally, the no-extras dev/CI test
environment needs `blake3==1.0.8` for source-identity tests; this existing worker
dependency is declared in the dev group rather than adding it to the slim core
or skipping the tests. Matching lockfiles must be regenerated and verified.

Red evidence: the parser module failed collection locally with the same import
error; remote Python 3.11 independently demonstrated the unsupported stdlib
import and missing test dependency. Acceptance results follow after fixes.

Verified after the corrections: the four focused modules (parser, paid-result
rebind, source-hash cancellation and lock integrity) pass all 30 tests. The
regenerated CI requirements add only blake3 and its hashes; uv.lock adds only
the matching dev dependency. These are supporting checks, not full-suite or
security acceptance. No customer data or persisted revision was changed.

## Commit inventory

| Upstream commit | Subject | Disposition |
| --- | --- | --- |
| `e9645391` | docs(ontology): correct the reference page's SHACL and namespace examples (#2294) (#2307) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `5aa91606` | test(ingest): assert the import works instead of trusting two registries (#2293) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `bbe5da6a` | docs(reasoning): correct the last two docstring examples that cannot run (#2291) (#2292) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `8eed6c08` | docs(triplet_store): write the file with export(), not export_to_file() (#2294) (#2381) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `517ac32a` | docs(ingest): connect before ingesting in the EmailIngestor example (#2294) (#2373) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `049beb7a` | docs(context): load a pre-built graph through the graph, not AgentContext (#2294) (#2326) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `489829b5` | fix(context): include content digest in _PersistedGraphCache revision check (#2377) | Adapt cache invalidation: add directory mtime/ctime; do not restore inode/device identity or per-query whole-file hashing. |
| `d50993e6` | fix(kg): include pagerank in calculate_all_centrality (#2375) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `2d753e3c` | fix(conflicts): compare most_recent timestamps as UTC datetimes (#2383) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `faf461d3` | fix(mcp): pre-filter retrieve_context by project in sqlite and inmemory (#2402) (#2406) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `75aa5582` | fix(mcp): match node labels from metadata in search_graph (#2405) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `22cb3d53` | fix(kg): only remove target edge and compare against baseline components in identify_bridges (#2378) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `79d08aeb` | fix(parse,ingest): keep attachments and trailing inline parts out of the email body (#2362) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `d3ee01b9` | fix(split): keep SemanticChunker overlap within chunk_size (#2400) (#2401) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `60d634ee` | test(change_management): scope perf-test bounds to the code under test (#2409) | Adapt applicable performance fixtures; keep retired owner tests removed. |
| `29365cb2` | feat(explorer): carry annotations through JSON export/import (#2410) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `e2c94fe9` | fix(parse): read Excel CSV headers and count skip_rows/max_rows as data rows (#2345) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `6d2fbd37` | fix(ontology_version_manager): do not nest version IRI when reusing dict (#2333) (#2367) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `75167cd4` | fix(vector_store): return False from update_vectors when backend matches no id (#2376) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `d9e267d8` | fix(context): use _calculate_text_similarity in EntityLinker.find_by_text (#2370) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `d6c9bd9d` | fix(kg): replace NaN with 0.0 in pairwise correlation similarity (#2372) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `005db2f8` | fix(export): keep character offsets of zero in CSV and Arrow (#2240) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `7fae2608` | fix(export): read nested confidence in the Parquet exporter (#2239) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `a1a7ca30` | fix(kg): track running furthest end bound in validate_temporal_consistency (#2371) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `7abeda95` | fix(explorer): remove duplicate alignments routes (#2252) (#2280) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `9540d65b` | fix(cli): write init's LLM section where Config reads it, and stop implying the key was saved (#2224) (#2225) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `8d753288` | security(deps): bump the security-critical group across 1 directory with 2 updates (#2141) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `7e8425fb` | security(deps): bump pyarrow from 25.0.1 to 26.0.1 in the arrow-features group across 1 directory (#2117) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `98f76a7a` | security(deps): bump debugpy from 1.8.21 to 1.8.22 (#1880) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `a0378087` | deps(deps): bump pymilvus from 3.0.1 to 3.0.2 (#1959) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `fbd94d2d` | security(deps): bump google-crc32c from 1.8.0 to 1.9.1 (#1998) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `5a56f57e` | docker(deps): bump node from `2d984a1` to `5f34ae8` (#1638) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `7deccc7c` | security(deps-dev): bump @types/node in /explorer (#1886) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `0f0485ef` | security(deps-dev): bump @eslint/js from 9.39.4 to 10.0.1 in /explorer (#1618) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `0e6632b4` | security(deps): bump proto-plus from 1.28.4 to 1.29.0 (#1878) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `f74e57e3` | deps(deps): bump ollama from 0.6.2 to 0.6.5 (#1900) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `4eecec3c` | deps(deps): bump faker from 40.37.0 to 40.83.0 (#2094) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `5896c716` | security(deps): bump s3transfer from 0.19.2 to 0.19.4 (#2195) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `a93a749d` | security(deps): bump fonttools from 4.64.0 to 4.68.0 (#2197) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `0055a53b` | security(deps): bump tzdata from 2026.3 to 2026.6 (#2198) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `937b4040` | security(deps): bump distlib from 0.4.3 to 0.4.5 (#2267) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `f6c356fb` | security(deps): bump google-auth from 2.57.0 to 2.63.7 (#2268) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `d2c8aa1d` | security(deps): bump rpds-py from 2026.6.3 to 2026.9.1 (#2118) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `ade1957c` | security(deps): bump the explorer-frontend group across 1 directory with 14 updates (#2290) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `c3366014` | ci(deps): bump the github-actions group across 1 directory with 14 updates (#2390) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `f98ca0f0` | chore(deps): bump snowflake-connector-python from 5.1.0 to 5.2.0 (#2392) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `edd90bc8` | security(deps-dev): bump vite from 6.4.5 to 6.4.6 in /explorer (#2393) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `9a125648` | security(deps): bump transformers from 5.17.0 to 5.25.0 (#2397) | Pending: Transformers 5.25.0 conflicts with fork Docling huggingface-hub<2; retain 5.17.0. |
| `4787693d` | security(deps): patch docutils, litellm and base-image OS packages (#2396) | Adapt compatible dependency and OS pins; do not import new vulnerability waivers. |
| `c7a1d513` | fix(vector_store): add Qdrant count() and update(), reopen collection on reads (#2334) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `96e461ca` | docs: tighten prose in integrations and pgvector pages (#2235) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `e14a2848` | fix(pipeline): keep template overrides local (#2343) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `af4baa8d` | feat(llms): forward extra_body through OpenAI-compatible requests (#2311) | Adapt extra_body to fork native strict typed parse; reject response_format override. |
| `fd4afe08` | fix(kg): add missing _relationship_key to TemporalGraphQuery (#2360) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `21529b3d` | fix(mcp): read get_provenance from the provenance store (#2283) | Adapt native ProvenanceManager lineage snapshot; remove upstream compatibility rereads. |
| `d88c0ded` | fix(dedup): score name cosine from character pairs (#2269) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `37d8f088` | fix(parse): treat long inline content as content, not a file path (#2314) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `fa67060f` | fix(kg): score community modularity with the null model (#2318) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `c26d1098` | fix(seed): apply merge_strategy to relationships in integrate_with_extracted (#2315) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `c76a7c7a` | fix(vector-store): widen filtered hybrid search until k results match (#2266) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `946c9aa8` | feat(ingest): add OHI catalog ontology ingestor (#2322) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `eb6daea6` | feat(context): add opt-in withdrawal check to snapshot restore (#2323) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `187670fd` | fix(kg): use the Adamic-Adar score of one over log degree (#2270) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `e1afb5ef` | fix(split): track character spans directly in SemanticChunker (#2321) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `fef1bd31` | docs(security): list exact affected version ranges for each advisory (#2359) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `9424084e` | docs(security): list published advisories with their fixed versions (#2357) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `dd2a918d` | chore(release): prepare v0.8.0 (#2356) | Drop release metadata: keep current fork version 0.8.0; no release requested. |
| `3ca6c352` | fix(explorer): patch cross-spawn, dompurify, minimatch and ws advisories (#2355) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `a158f41f` | test(security): fail on raw outbound HTTP that bypasses the SSRF guard (#2354) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `e78b2743` | fix(security): stop rdflib from fetching remote JSON-LD contexts and SPARQL SERVICE endpoints (#2352) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `f0598040` | fix(security): close remaining Cypher/SQL/SPARQL interpolation gaps (#2351) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `66afea45` | fix(security): guard robots.txt fetches and classify IPv6-embedded IPv4 (#2350) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `861b44f9` | fix(explorer): bound the work done by POST /api/enrich/dedup (#2349) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `c42876a9` | fix(server): require API-key auth on POST /build (#2348) | Adapt shared HTTP auth; preserve native-service key authority. |
| `362a3085` | fix(deps): bump filelock to 4.3.3 and patch libzstd1 in the runtime image (#2346) | Adapt current upstream delta to native fork owners; see scope and verification. |
| `a71639c3` | fix(normalize): keep the minus sign in normalize_quantity (#2306) | Already addressed/adapted in fork; see prior batch assessment below. |
| `bc0261a2` | docs(llms): refresh Gemini integration model examples (#2308) | Already addressed/adapted in fork; see prior batch assessment below. |
| `084a6d44` | fix(llms): record token counts for structured and typed calls (#2241) | Already addressed/adapted in fork; see prior batch assessment below. |
| `6859d520` | fix(mcp): make abductive_reasoning accept strings and rules and return JSON (#2265) | Already addressed/adapted in fork; see prior batch assessment below. |
| `01664d7b` | fix(llms): default Anthropic and Gemini to models their APIs still serve (#2301) | Already addressed/adapted in fork; see prior batch assessment below. |
| `6ab8cfc0` | fix(split): honour chunk_overlap=0 and the split config defaults (#2284) | Already addressed/adapted in fork; see prior batch assessment below. |
| `11dd4f17` | fix(deduplication): merge keep_last and ordered property rules in input order (#2296) | Already addressed/adapted in fork; see prior batch assessment below. |
| `b3efeb5f` | fix(graph_store): let execute_query honour the caller's config (#2271) (#2297) | Already addressed/adapted in fork; see prior batch assessment below. |
| `fe41a320` | fix(llms): default OpenAI calls to a model OpenAI still serves (#2289) | Already addressed/adapted in fork; see prior batch assessment below. |
| `67041995` | fix(llms): name the OpenAI default model in one place | Already addressed/adapted in fork; see prior batch assessment below. |
| `5709e86a` | Merge branch 'main' into fix/openai-served-default-model | Already addressed/adapted in fork; see prior batch assessment below. |
| `9f5796bb` | Revise project title and description in README.md | Already addressed/adapted in fork; see prior batch assessment below. |
| `fe339593` | docs(llms): name gpt-4o-mini as the OpenAI default | Already addressed/adapted in fork; see prior batch assessment below. |
| `d57e97f8` | fix(llms): default OpenAI calls to a model OpenAI still serves | Already addressed/adapted in fork; see prior batch assessment below. |
| `63eabcc2` | fix(deps): override semgrep's wcmatch pin to clear GHSA-53pm-wgxf-c6qf (#2287) | Already addressed/adapted in fork; see prior batch assessment below. |
| `050abbe1` | docs(deps): stop using 454 for both the pattern match count and the target count | Already addressed/adapted in fork; see prior batch assessment below. |
| `78dae001` | docs(deps): correct the wcmatch override rationale to measured numbers | Already addressed/adapted in fork; see prior batch assessment below. |
| `e22bdd24` | fix(deps): override semgrep's wcmatch pin to clear GHSA-53pm-wgxf-c6qf | Already addressed/adapted in fork; see prior batch assessment below. |
| `4d83266c` | fix(deps): bump soupsieve to 4.1.1 in the Checkov and benchmark lockfiles (#2281) | Already addressed/adapted in fork; see prior batch assessment below. |
| `61c6675b` | ci: pin the build job to ubuntu-24.04 so Playwright can install Chromium (#2282) | Already addressed/adapted in fork; see prior batch assessment below. |
| `066505cf` | docs(reasoning): correct three module docstring examples that cannot run (#2247) (#2248) | Already addressed/adapted in fork; see prior batch assessment below. |
| `592aed03` | fix(ingest): export the six ingestors that were missing from the package (#2249) (#2250) | Already addressed/adapted in fork; see prior batch assessment below. |
| `78061fa8` | fix(reasoning): export DeductiveReasoner and AbductiveReasoner from the package (#2243) (#2244) | Already addressed/adapted in fork; see prior batch assessment below. |
| `23fc5bb8` | fix(context): normalize epoch to UTC and reject unparseable dates in state_at (#2204) (#2262) | Already addressed/adapted in fork; see prior batch assessment below. |
| `3ebdb951` | fix(explorer): add mode=replace to POST /api/import so removed source… (#2237) | Already addressed/adapted in fork; see prior batch assessment below. |
| `8432c869` | fix(reasoning): instantiate ReteEngine conclusions with matched bindings (#2234) | Already addressed/adapted in fork; see prior batch assessment below. |
| `6c9378e5` | fix(agno): forward entities and relations to GraphBuilder in the schema it reads (#2233) | Already addressed/adapted in fork; see prior batch assessment below. |
| `6d128323` | fix(triplet_store): keep literal datatype and language in get_triplets (#2232) | Already addressed/adapted in fork; see prior batch assessment below. |
| `86220757` | fix(graph_store): name FalkorDB and Neptune property parameters by position (#2230) | Already addressed/adapted in fork; see prior batch assessment below. |
| `58097eb7` | fix(deps): raise the Python floor to 3.11.5 and clear the soupsieve advisories (#2261) | Already addressed/adapted in fork; see prior batch assessment below. |
| `33e1381e` | test(matrix): read both entries of the Install Matrix from the raw list | Already addressed/adapted in fork; see prior batch assessment below. |
| `b87ff61f` | docs: restate the 3.11.5 floor everywhere it is declared | Already addressed/adapted in fork; see prior batch assessment below. |
| `f191b5a8` | fix(deps): bump soupsieve to 4.1.1 and tornado to 6.6.1 | Already addressed/adapted in fork; see prior batch assessment below. |
| `8d410b5e` | fix(python): require 3.11.5 instead of 3.11 | Already addressed/adapted in fork; see prior batch assessment below. |
| `1e14db0a` | feat(mcp): add opt-in persisted graph file refresh (#1994) | Already addressed/adapted in fork; see prior batch assessment below. |
| `ee3bb932` | fix(security): clear open code scanning and Dependabot alerts (#2242) | Already addressed/adapted in fork; see prior batch assessment below. |
| `c9ac9c6f` | chore(security): drop the opentelemetry-api advisory acceptance | Already addressed/adapted in fork; see prior batch assessment below. |
| `d0f1dd8f` | fix(security): clear open code scanning and Dependabot alerts | Already addressed/adapted in fork; see prior batch assessment below. |

## 2026-12-28: Hub 2 dependency qualification and native test alignment

The native owners inspected at af4344b2 were `OpenAIProvider.generate_typed`,
`VectorStore.store_vectors`, `AgentMemory.store`, and `DoclingParser`.
OpenAI uses the SDK strict `parse` method, not Instructor; vector admission
requires matching dimensions and positive finite norms. Preserve those owners.

The user approved exactly two fork package increments: IBM models
4.0.4+ontoscience.3 to .4 and docling-slim 2.149.0+ontoscience.1 to .2.
Published immutable GitHub wheels:

- IBM source 82a9e6d5caa0b21372273cd9f8aabac1726ad4b2;
  SHA256 e11b98a2bba97b1a84aaa57664f35fa676333fec7e1c0c312a619f6b6eb99e76.
- Docling source ef390ba0a199eba6c933eb7d63895c004a273a50;
  SHA256 df686f3a8e0000a9f795d08e4b04164c6788a0370b8d47225496053f4c19bf79.

Correcting the earlier pending Transformers assessment: these artifacts remove
the old Hub <2 constraints. Both Semantica extras now bind those same wheels.
Embeddings and the native worker require Transformers >=5.25.0,<6. CI and all
seven worker locks must resolve that version with Hub 2.4.0 and Tokenizers
0.23.3. CI/universal locks also update Sentence Transformers and Fastembed to
versions that support Hub 2. No resolver override or security waiver is added.
The upstream Docling meta-package version, App and persisted data do not change.

Tests now share one opt-in offline embedding fixture at `tests/conftest.py`.
Context and erasure tests use valid 384-dimensional nonzero embeddings. Typed
OpenAI tests exercise successful SDK parse responses and actual transport
failures; exception-swallowing assertions and obsolete Instructor mocks are
removed. The native typed owner restores the existing verbose confirmation
contract without logging prompts, model output or credentials.

Focused evidence: 100 tests and 3 subtests passed across typed OpenAI, context
retrieval and erasure. IBM wheel passed 30 offline native tests under
Transformers 5.25.0/Hub 2.4.0; all 25 Python modules match source. Docling wheel
passed 7 native PDF cases; all 331 Python modules match source. Docling
`make validate` passed. Semantica `uv lock --check` also passed using the native
release's uv 0.10.10. These are supporting checks, not full native bundle,
cross-platform execution or complete security acceptance. No host consumer pin,
customer data or paid model call was changed. Product Acceptance Case delta:
no-case (dependency qualification and existing regression repair).

### Continued acceptance and corrections

The first broader local replay stopped at 20 failures after 9,501 passes,
178 skips, 8 expected failures and 3 unexpected passes. It used the published
Docling/IBM wheels and a probe path carrying the new Transformers/Hub stack;
it was not a clean installation of the complete Linux CI environment.

Additional native owners inspected: `BaseProvider.generate_typed`,
`split.methods.split_by_tokens`, `_PersistedGraphCache`, `graph_file_lock`,
`semantic_document_reader` and `_publish_native_topics`. The corrections are:

- Remove collection-time dependency mocks from retry tests. Restoring
  `sys.modules` did not undo mocked objects already retained by native modules.
- Exercise BaseProvider's raw JSON/schema repair and OpenAI's native SDK parse
  independently. Replace retired structured/plain fallback assertions with
  successful parse, refusal, truncation, invalid schema and no-second-path
  regressions. Keep transport failures observable.
- Give relation, warning, structural evidence and graph-cache fixtures their
  current required fields. Seed graph caches after the permanent file lock
  exists, matching the real transaction order. Keep persistence rollback and
  unrelated-edge preservation assertions.
- Explicitly distinguish bounded selected-evidence verification from complete
  carrier admission: unrelated carrier appends leave accepted ranges readable,
  while explicit digest admission rejects the changed carrier. Selected-body
  mutation and relocation/restart regressions remain mandatory.
- Fix `split_by_tokens` referencing an uninitialized tokenizer after loading
  failed. Use the requested native encoding/tokenizer for both encode and
  decode. Remove silent word approximations and unrelated default encodings;
  unsupported or unavailable tokenizers raise `ProcessingError`. The new
  regression first reproduced two failures before the source correction.
- Restore the native release publication condition requiring complete
  qualification, in addition to the target-group condition. A single-platform
  qualification must not publish a complete release. Retain the actual
  self-hosted ARM64 CUDA runner and add missing release metadata to its fixture.
- Align the existing CI Typesafe SDK pin with uv's 0.7.2 and regenerate its
  hashes. All seven platform locks resolve; ARM64 CUDA is independently
  resolved without a self-constraint, as its contract requires.

Focused results at this checkpoint: release/import/lock integrity selection
37 passed; token splitting, lock/Typesafe integrity and extraction warning
selection 16 passed; fatal Python lint and `uv lock --check` passed. An earlier
combined regression run had 134 passes, 6 skips and one warning-fixture failure;
that fixture now consumes the current `warnings` batch, and its focused rerun
passes. A complete replay and current advisory scan are still running.

PyMuPDF investigation: the repository declares >=1.28.2,<1.29 and its generated
CI/native locks specify 1.28.2. GitHub does not impose that version. The local
unconstrained environment has 2.0: on the same synthetic line-grid PDF, its
default layout mode finds no table, while `use_layout=False` extracts all four
cells. This proves a changed default, not that 2.0 is unusable. The declared
dependency remains unchanged in this PR; adopting 2.0 needs its own complete
PDFParser/Docling/native qualification. No version-dispatched parser is added.

Evidence is under the ignored developer-runtime run
`runs/semantica-pr-acceptance/2026-12-28T12-29-35.119Z-1886e1b5/`.
These checks do not establish complete PR, cross-platform bundle, security or
packaged App acceptance. No main merge, host pin or customer-data write occurs.

### Explorer advisory remediation and acceptance refresh

The native Explorer test environment is owned by `explorer/package.json` and
its npm lock. The current audit reproduced four findings: jsdom and its types
retained vulnerable parse5 7.3.0, and Babel retained semver 6.3.1. Upgrade the
test-only jsdom owner to 28.1.0 and its types to 30.0.0, resolving parse5 8.1.1;
update semver within its existing major to 6.3.2. jsdom 28 supports the existing
Node 20 CI line from 20.19 onward; the newer jsdom 31 would require a different
Node baseline and is not selected. No runtime UI owner, product version,
persisted contract, override or vulnerability waiver is introduced.

After this change, `npm audit --json` reports zero vulnerabilities, all 162
graph-workspace tests pass, and `npm run build` passes (local Node 26.15.1).
The earlier minimap gap is stale: the current test already verifies workspace
theme tokens and passes; no further assertion change was necessary.

The Python pinned-list advisory scan still reports five unique advisories
across orjson 3.12.0 and Pillow 13.0.0 (nine entries including aliases).
The PyPI metadata probe also reports the current orjson 3.13.0 and Pillow
13.0.0 affected, with no published fixed version identified. The independently
published Docling URL wheels cannot be audited by that scanner. These remain
explicit security evidence gaps; this PR does not downgrade dependencies,
ignore advisory IDs or weaken the existing security gate. The full local
Python replay and remote CI are still pending at this checkpoint.

The current source also passes the Bandit 1.9.4 HIGH-severity gate
(`bandit -r semantica/ -lll -q`, exit 0). This does not waive the dependency
advisories or establish complete security acceptance.

### Full replay corrections and bounded test-process ownership

The completed local replay produced 12,834 passes, 29 failures, 251 skips,
20 xfails and 4 non-strict xpasses. The remote pinned Python 3.11 full-suite
step reached 95% before its 20-minute deadline, without a complete summary.
These are failures of acceptance, not a passing baseline.

Inspection of the current native owners found one real SDK defect:
`OpenAIProvider.generate_typed` passed `stream=False` to the native SDK's
non-streaming `Completions.parse`, which rejects that argument before transport.
The real SDK/MockTransport regression reproduced all five failures before the
source repair; remove only that unsupported argument, retaining strict native
schema validation, refusal/truncation handling and no semantic fallback.

The canonical `build_child` test fixture also leaked OPENAI_API_KEY and
urllib's global transport into subsequent tests. Scope both patches around the
actual build with automatic exception restoration. New success/error lifecycle
regressions verify restoration; actual paid-result restart tests still run.

Update stale native regression consumers for lazy name hydration, current relay
and extraction signatures, explicit completion input and adjudicated native
merging. Repair the retirement fixture's grounding digest to match its actual
producer. Preserve DTO weak-reference release, bounded topology, retirement
protection, complete capacity accounting and paid-result reuse checks.
Timestamp changes now explicitly preserve unchanged source reads; actual selected
body mutations and invalid window extents still reject. No production validity
check is relaxed. With the exact locked python-docx 1.2.0 installed in the local
probe only, the corrected selection passes 166 tests; fresh-process fact and
identity projection selection passes all 21 tests.

The long-lived full-suite parent retains optional model libraries; production
isolated-task accounting deliberately includes parent RSS. The four late
projection failures disappear in a fresh process. Keep the production 1 GiB
budget and memory accounting. The existing full-suite CI owner now executes
root modules in batches of 24 and each package directory in a fresh exec
process, with separate root/package steps. No suite is removed, windows-only
deselections and strict known-failure markers are retained, nonzero process
codes fail acceptance, and later groups still run for diagnostics. Two runner
regressions verify exact module coverage without duplication and failure
propagation. A complete replay of this process layout remains pending.

These are source/tool/test corrections, with no product or persisted-contract
version change and no customer-data writes. The prior dependency advisories
remain unresolved; no security waiver or main merge is introduced.

The first bounded root group passes 1,287 tests with four stale xpasses.
A strict-CI focused replay confirms five obsolete expected-failure entries:
Arrow and vector-store progress plus three CLI multi-format output checks now
pass. Remove those entries so they gate normally; retain every other existing
expected failure. Add explicit failure/error/xpass summaries to each runner
group. The complete bounded replay and clean Linux results remain pending.

### Reload readiness, native SDK consumers and parser-process cleanup

At inspected revision `02b933bf`, Explorer's native
`GraphWorkspace.applyGraphReadySummary` deduplicated successful graph loads by
counts, layout flags and rounded elapsed milliseconds. A later load with the
same values was discarded after readiness had been reset, leaving search
suggestions disabled. Deduplicate the same summary object only, and avoid
restoring a cached summary while a new fetch is active. The existing browser
lifecycle regression fixes `performance.now()` to make equal durations
deterministic: it fails before the source fix, then passes after it. All 162
workspace tests and the production Explorer build pass locally. No alternate
graph owner or UI redesign is introduced.

Update the remaining typed OpenAI test doubles to the SDK's actual parse
signature (no `stream` argument). Strengthen the real SDK/MockTransport
regression to check that the wire request still has `stream: false`, even when
the caller requests streaming through either option. The semantic extraction
selection passes 512 tests with nine skips. CI's package-suite diagnostic step
now requires a successful pinned dependency installation, so an earlier frontend
failure cannot launch pytest in an unprepared environment.

The bounded local replay completed all root groups with zero process failures;
package replay found the three stale typed-SDK assertions above and a native
parser-process exit crash. All 196 parser assertions passed before the latter
SIGSEGV. File/individual-test bisection isolated
`test_pillow_warning_does_not_escape`: its unrestricted warnings-as-errors
filter interacts with loaded PyMuPDF SWIG state and crashes at Python
finalization. This is reproducible with native module state, not a failed PDF
result assertion. Scope that test's filter to the actual contract,
`Image.DecompressionBombWarning`; do not change PDF dependencies, suppress exit
codes, or weaken parser bounds. The complete parse group plus reader-ownership
gate now passes 218 tests and 50 subtests and exits normally. This local probe
uses the locked PyMuPDF 1.28.2, not the unrelated base-environment 2.0 install.

The two other local non-strict xpasses (export and optional Weaviate) are not
removed merely because this macOS environment differs from pinned Linux CI.
Clean Linux full-suite acceptance and the unresolved dependency security scan
remain outstanding. Keep the PR draft, targeting the review branch; no main
merge, App pin, product version or user-data change is authorized by this work.

### Pinned Linux corrections and structural import ownership

The pinned Linux runs at `02b933bf` and `92761cd4` failed acceptance. Inspecting
their complete logs identified native memory failures, CLI filenames wrapped by
Rich, a Darwin-only fixture invoking `otool` on Linux, current Docling table
footnotes, and one obsolete strict export xfail. These failures supersede any
earlier inference from local-only success; no complete Linux pass is claimed.

The native structural path (`parse.document_reader.source_text_windows` through
`split`) eagerly imported optional model chunkers and their spaCy/Transformers
dependencies. A cold-process regression rejecting those imports fails before
the repair. Reuse the parse package's lazy-export pattern in `split`; move the
existing unchanged `Chunk` dataclass into its dependency-free `split.types`
owner and update all internal consumers. Public exports and the splitter alias
remain available, with one dataclass implementation. Explicit model chunker
imports retain their dependencies. The cold-process regression now passes.

The existing full-suite runner now isolates each root module and each native
triplet-store projection module; optional backend tests must not pollute the
parent RSS counted against a native task. Other package directories still run
together. Exact-once collection and nonzero-exit propagation remain tested.
Production memory accounting and the 1 GiB budget are unchanged, as are CI's
step deadlines and strict known-failure policy.

The native CLI `_ok` owner uses Rich soft wrapping to avoid inserting line
breaks into exported filenames; its three output-format regressions now force
a narrow 48-column terminal. Mock the native binary inspection in the Darwin
fixture, and update the Docling 2.106.0 serializer probe to require its actual
footnotes exactly once in full and subset output. Remove only the export xfail
confirmed obsolete in pinned Linux; retain the environment-sensitive Weaviate
marker. No alternate production implementation is introduced.

Focused split/import/CLI/bundle/serializer/runner/export verification passes
259 tests using the pinned Docling core in the local probe. Every module from
the previous Linux memory-failure selection also passes in a fresh process,
including worker/build and both triplet-store projections. Evidence is under
the host runtime run `semantica-pr-acceptance/2026-12-28T12-29-35.119Z-1886e1b5`
(`linux-owner-corrections.log`, `native-memory-isolation-recheck.log`, and
`linux-92761cd4-failed.log`). These are macOS results, not clean Linux acceptance.

Upstream integration remains review-branch-only. No App pin, product/schema
version or customer data changes. The existing dependency advisories remain
unresolved and the PR stays draft pending clean CI and security acceptance.

### Bound isolated full-suite elapsed time with exhaustive CI shards

The Linux run at `764080bb` reaches the existing 20-minute root-suite limit
before completing its 202 isolated modules. Per-module process startup makes
serial root execution too slow; increasing deadlines or returning to polluted
long-lived native parents would not address both constraints. Keep the native
memory repair and per-module isolation. Extend the existing runner with validated
deterministic shard selection and split root groups across four independent
GitHub runners, with package groups in a fifth runner. Each retains the same
20-minute test deadline. All other existing validation steps remain enabled.

Keep a single `build` aggregate check requiring the complete validation matrix
to succeed, with fail-fast disabled so another failed shard does not hide
diagnostics. Regression tests prove every group appears exactly once, shard
indices are validated, the workflow lists all shards, and the aggregate cannot
pass on a failed/cancelled matrix. Five new runner specifications failed before
implementation; the final runner/workflow selection passes eight tests locally.
Clean Linux acceptance remains pending; no security exception, production budget,
test selection, App version or customer data change accompanies this correction.

The shared canonical checkout was concurrently switched to `main` by another
development flow. Preserve that checkout and its publication-builder work;
continue this PR in the linked `semantica-pr-1` worktree on its existing review
branch. The local wheel built before that switch contains all 463 tracked Python
modules matching `764080bb`, including Explorer static assets; the independent
Linux requirements re-resolutions and universal lock check also pass. Optional
integration probes are only four passes and 45 skips locally. The new security
scan confirms the same five unresolved orjson/Pillow advisories.

### Correct the remaining eager spaCy import in native community workers

The Linux failures at `4e672983` show that process isolation alone did not
repair native community memory use. A cold-process regression reproduces the
remaining import chain: publication builder -> semantic extraction ->
`ner_extractor` / `methods` -> spaCy and its optional model runtime. The
builder uses pattern NER; community detection does not need that runtime.

Repair these existing extraction owners in place: probe spaCy availability
without executing it, and load it only when the existing ML, dependency or
similarity operation requests it. Preserve the native model cache, module
identity checks, call locks, injected test runtimes and missing-install errors.
No algorithms, production memory budgets or acceptance criteria change.

The new community regression failed before the repair and passes afterward,
including actual two-node community execution with optional model imports
rejected. Import/cache/NER checks pass 19 tests; extraction and capacity checks
pass 511 with 9 optional skips; build/query/projection callers pass 79 tests.
Additional specifications cover first-use loading and missing runtime errors.
These are local macOS results; clean pinned Linux CI remains required. The
security advisories remain unresolved. No App pin, version or user data changes.

### Isolate vector API imports from embedding model runtimes

Pinned Linux at `20f770e5` passes root shard 1, including the previously failing
projection lifecycle and worker release paths. Root shard 2 exposes one more
eager import through the vector API: `vector_store` -> `EmbeddingGenerator` ->
`TextEmbedder` -> Sentence Transformers. Extend the cold regression to import
the real vector API before executing community detection; it fails on that
exact runtime import before repair.

Keep `TextEmbedder` as the native model owner and defer Sentence Transformers
and FastEmbed imports to the corresponding existing model initialization branch.
Preserve model selection, switching, injected constructors and error handling.
This changes import timing, not embedding algorithms or production budgets.
The expanded cold regression rejects Torch, spaCy, Transformers, Sentence
Transformers and FastEmbed during vector API import and community execution.

The same shard also exposes `test_import.py` as an import-time script with no
test functions, which returns pytest exit code 5 in isolation and swallows
import exceptions. Convert it to a real test asserting both public imports.
Do not accept exit code 5 or omit the module in the suite runner.

Cold imports, embedding/model-switching, kernel owner, import smoke and suite
runner verification pass 70 tests locally. Linux acceptance remains pending;
the latest security report still contains five unresolved orjson/Pillow
advisories with no listed fixed versions. No security waiver is introduced.

The Linux root shard 0 also passes. Root shard 3 now passes the 10,000-node
community capacity and native lifecycle/body-budget paths; its only errors
occur after the native-query module imports the same eager vector API. Native
query plus capacity replay passes 18 tests locally after the embedding import
repair. Extend the cold regression to cover the actual context-retrieval and
hybrid-ranker imports as well, before executing community detection.
