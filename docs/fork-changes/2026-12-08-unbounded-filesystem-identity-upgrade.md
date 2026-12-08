# Remove fixed deadline from filesystem identity verification

- Record ID: 2026-12-08-unbounded-filesystem-identity-upgrade
- Date / author: 2026-12-08 / Codex
- Status: implemented; focused checks passed; packaged integration pending
- Fork base revision: e68fa36ae9ecb7755f55c8ddf070a54c0130286b
- Upstream reference: not inspected
- Related issue / PR / commits / records: pending

## Reason and scope

The host's `knowledge-applicability` profile upgrade verifies every adopted
Semantica publication before removing obsolete filesystem identity metadata.
Its fixed 600-second verification deadline rejected a valid 3.4 GB store. This
change removes the wall-clock deadline for that explicit offline verification
and emits factual phase progress. Cancellation checks and integrity validation
remain active.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/native_maintenance.py::verify_native_installation`, `remove_filesystem_identity`, and the `--remove-filesystem-identity` CLI operation.
- Actual callers / config / exports / tests / recent removals checked: OntoScience `apps/daemon/src/knowledgehub/semantica/applicability-upgrade.ts::removePublicationFilesystemIdentities`; `tests/test_native_maintenance.py`.
- Decision: repair native owner.
- Evidence no second implementation is introduced: the existing verifier and progress callback are extended in place.

## Approach and actual changes

- Changed files and why: native maintenance emits JSONL phase events and permits this migration to disable its fixed deadline; tests assert exact denominators and unknown-total phases.
- Contract / consumer / stored-data impact and migration or deletion targets: no stored contract or data revision change. The verifier still checks every existing integrity condition.
- Model / network / dependency / cost impact: no model or network calls. Verification can run for as long as the complete store requires.
- OntoScience consumer: host streams JSONL progress through workspace IPC to ProductAccessGate. Existing artifact pin still requires integration.

## Verification and limitations

- Commands and results: `.venv/bin/python -m pytest -q tests/test_native_maintenance.py` passed 13 tests, including the simulated hours/cancellation regression. Host focused checks passed 27 daemon tests and 2 web tests, plus daemon/web TypeScript checks.
- Checks not run: real large-store migration and packaged artifact integration remain pending.
- Known risks / unresolved questions: SQLite integrity checks and some native Oxigraph iteration steps do not expose a meaningful fractional denominator. Those phases report a stage and measured counters where available, without inventing a percentage.

## Upstream merge assessment

- Disposition: pending; native behavior has not been compared with upstream.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: upstream may change native publication verification or maintenance CLI protocol.
- Conditions to retain, adapt or remove this change: retain only while this fork's native owner remains the canonical publication verifier.

## Dated follow-ups

2026-12-08: added bounded progress emission, measured counters, explicit unbounded migration, and retained cancellation. No 100 GB benchmark has been run.

2026-12-08 audit correction: `GraphSearchIndex.open_native_positions` still calls
`semantic_document_reader.admit_content`, which has a 30-second content-admission
budget. Removing the outer migration deadlines does not remove that nested
budget. Duplicate keyword hashing and migration throughput optimizations remain
open. This commit does not establish unbounded execution across every consumer.


## 2026-12-08 throughput repair

Inspected base is `32d1e06a`. Existing owners repaired in place are
`semantic_document_reader.admit_content`, `GraphSearchIndex.open_native_positions`,
`PublicationRecords.page/query_window`, and `native_maintenance`.
The nested keyword admission now receives the migration cancellation check and
remaining deadline or None. Its single digest pass reports actual bytes and
retains file-handle/stat race protection. Normal query admission keeps its
existing default budget. The duplicate manual hash loop is deleted.

Accepted operations are grouped within 128-row pages by exact source binding
and admitted through the existing batch API. Published source operation lists
also use that batch API. Each accepted operation still receives its facts audit.
Publication record pages reuse the existing streaming query cursor and clear
it when verification exits. Cleanup shares the verification store lifetime.
Vector bodies use one SQL statement per accepted operation, streaming each
vector. Source bindings use a 128-entry/256KiB operation-local cache, and
operation counts a 128-entry cache with 4KiB keys. Evidence associations use
a scoped LEFT JOIN and bounded 64-row batches, deduplicate record IDs per source
within the batch, and retain full native record reads in two-record windows.
No persistent indexes, revisions, recipes or paid results change.

The host removes the redundant saved-reader validation at the end of upgrade;
the existing mandatory owner.validate remains the postcondition authority.

Regression evidence is 70 passing tests across native maintenance, publication,
keyword, document reader, source admission and vector audit. New regressions
first reproduced the nested deadline, then prove unbounded admission, single
store opening and streaming/keyset pagination equivalence. Host tests passed
23 tests and production TypeScript checks passed.

Same small fixture cProfile counters changed verify_operations 8 to 2 and
SPARQL queries 16 to 12. Facts counts and audit calls remain unchanged.
Elapsed samples were about 39ms before and 37ms after; these small single
samples do not establish a throughput speedup. Real large-store timing, peak
memory and cancellation latency benchmarks remain pending. No concurrency
was introduced. Packaged artifact integration remains pending. Upstream merge
assessment is unchanged; changes extend existing fork-specific owners.


Final supplementary consumer checks passed 13 tests with one failure in
`test_native_vector_restart_and_existing_filter_limitation`. It expects the
previously documented global-KNN post-filter defect (empty p2 result); current
SQLiteVecStore returns the correct p2 vector. The vector store source is
unchanged by this repair. This assertion remains unresolved and was not weakened.
Total focused passing checks across both Python selections are 83, with this
one supplementary failure. Real large-store throughput and packaged acceptance
remain pending.


2026-12-08 resolution of supplementary filter assertion: renamed the existing
test to `test_native_vector_restart_and_project_filter_isolation` and replaced
the historical defect expectation with the current scoped-neighbor contract.
Assertions require p2/v2 when the unfiltered nearest vector is p1/v1, symmetric
p1/v1 isolation, matching result metadata and an empty unknown-project result,
all after a process restart. No production vector search code changed.
Re-running native persistence audit, native admission and vector incremental
builder passed all 14 tests. The earlier supplementary failure is resolved;
combined focused Python selections now total 84 passing tests.


### 2026-12-08 second migration performance repair

Existing owners remain PublicationRecords, ExtractionRecords and
native_maintenance. Accepted operations now batch mixed-source bindings,
reuse validated completion metadata during full facts audits and stream each
completion row within its individual 256KiB bound. Returned operation handles
remain bounded to 128. A regression reproduced aggregate receipt rejection
for individually valid long bindings before the streaming fix.

The offline verifier holds the existing publication lock and exclusive store
lifetime. It validates publication state at entry and exit, reusing that fence
inside this scope. Exception cleanup clears both the scoped reference and
streaming cursor. Normal reads keep their current fence validation. Shared
record decoding now checks membership once per bounded batch, while association
audits consume full records individually without retaining all bodies.
Obsolete per-source accepted-operation grouping, repeated completion reads and
per-link full record read calls are removed. Integrity digests, all accepted
facts audits and exact source/Project bindings remain required.

Focused checks passed 163 tests across maintenance, extraction, classification,
publication, paid rebind and body budgets. A second selection passed 87 tests
across maintenance, publication audit, keyword/document admission, vector audit,
persistence and vector builders. These selections overlap in maintenance tests.
New scope tests cover exceptional exit, nested scope rejection and changed
publication state. Diff whitespace checks passed.

Sequential isolated cProfile runs compare committed baseline against current
source using the same no-network fixture and two iterations per size.
32 sources averaged 0.793s before and 0.416s after. 128 sources averaged
3.648s before and 1.740s after, a 52.3% reduction in measured elapsed time.
At 128 sources, verify_operations calls fall 1024 to 132, status reads 1110 to 3,
full publication read calls 404 to 20, membership checks 3328 to 152, SPARQL
queries 1309 to 525 and quad-pattern calls 81971 to 34949. Both paths audit
512 accepted operations and return equal counts for 2560 published records,
129 canonical records, 128 vectors and 384 associations. Fixture generation,
cProfile overhead and warm filesystem state limit throughput interpretation.
Peak RSS includes fixture generation and is not a migration-only memory result.

Evidence lives in sibling runtime migration-performance/baseline-final.jsonl,
optimized-final.jsonl and profile_scale.py. Case delta keeps
journey-account-lifecycle and its existing primary owner
(e2e/specs/account/main.spec.ts), with these performance checks as supporting
evidence. No acceptance baseline or hard gate changed. change-verification
account-lifecycle attempt auto-test-f8ac3e5e-7c71-4196-be3e-0d1cf70af4a8 blocked
before execution because the T3 runtime source/manifest pins are missing.
Immutable Semantica artifact integration, packaged App acceptance, real 3.4GB
and 100GB throughput, migration-only peak memory and large-store cancellation
latency remain gaps. Source changes are local and uncommitted. No release or
persistent contract revision increments are part of this repair.


### 2026-12-08 third migration performance repair

Inspected native owners remain native_maintenance.verify_native_installation
and PublicationRecords.page/validate_records. Accepted operations retain their
single complete admission and facts audit. Published source references now
verify operationIdentity plus exact source/material/representation directly
under the same offline lock and stable publication scope. Missing referenced
operations and wrong source bindings still fail. This removes the second
receipt admission without retaining an unbounded operation cache.

Publication page validation consumes the existing full-record validation stream,
returns a count and cursor, and releases each body independently. Public record
pages retain their normal response path. Per-record byte limits, full membership
checks, source scope, cancellation and cursor cleanup remain required. No schema,
profile revision or package version changes were introduced.

The combined affected selection passed 236 tests in 55.94 seconds. New tests
first reproduced repeated receipt admission and aggregate page decoding, then
passed after the repair. Regressions additionally reject missing published
operations, wrong material bindings, oversized records and foreign source scope.
Diff whitespace checks passed. Existing fork-specific owners are extended in
place; upstream merge assessment remains unchanged.

The sequential no-network cProfile fixture with 128 sources and 512 operations
measured 1.46655 and 1.45348 seconds, averaging 1.460s versus the preceding
1.740s (16.1% lower) and original committed baseline 3.648s (60.0% lower).
verify_operations calls decrease 132 to 4 and SPARQL queries 525 to 269.
Full facts audits remain 512. Source, record, vector and association counts match.
Quad-pattern calls increase 34949 to 36485 due to direct scoped identity checks.
32-source elapsed samples are 0.32623 and 0.31816 seconds.
Evidence is sibling runtime migration-performance/optimized-round3.jsonl,
optimized-round3.stderr and profile_scale.py. These synthetic warm-filesystem
samples do not establish large-store disk throughput or migration-only memory.

Case delta keeps journey-account-lifecycle and its primary owner
 e2e/specs/account/main.spec.ts, adding supporting performance evidence.
Baseline and hard gates remain unchanged. The previous change-verification
attempt remains blocked by missing T3 runtime source/manifest pins. Immutable
artifact integration, packaged acceptance, real 3.4GB/100GB timing and large-store
memory/cancellation measurements remain gaps. Current changes are local and
uncommitted.


### 2026-12-08 two independent 128-source stores concurrency experiment

An isolated sibling-runtime harness builds two independent native stores,
each with 128 sources, 512 accepted operations, 2560 records, 128 vectors and
384 associations. Each fixture directory occupies about 40MB. Fresh spawned
verifier processes run serially or with a two-process bound. Three repetitions
per mode alternate order. Build time is excluded; wall time includes verifier
process startup. cProfile is disabled for both modes.

Serial wall times are 2.8543, 2.7374 and 2.8266 seconds (mean 2.8061).
Two-process times are 1.4618, 1.4192 and 1.5320 seconds (mean 1.4710),
47.6% lower elapsed time and 1.91x throughput. Sampled aggregate verifier RSS
peaks are 83.1MiB serial and 166.7MiB concurrent, excluding the harness parent.
All twelve verifier executions report verified with equal counts and 307 real
progress callbacks each. Workers hold separate store locks. Input-block counters
are zero, consistent with a warm filesystem-cache experiment. Disk throughput,
large-store behavior and cancellation responsiveness were not measured here.

Evidence is migration-performance/concurrency_128.py, concurrency-128.jsonl
and concurrency-128.stderr under the sibling developer runtime. Temporary
fixture stores are removed on normal exit. This is an experiment through the
existing native verifier; production migration scheduling remains serial.
No package/persistent revisions or real user data were changed.


### 2026-12-08 concurrency scaling to four and eight processes

A fixed set of eight independent 128-source stores was verified at concurrency
1/2/4/8, three repetitions per mode in alternating order. Mean total wall times
are 11.190s, 5.837s, 3.486s and 2.956s respectively. Sampled aggregate worker RSS
peaks are 82.9, 166.8, 337.6 and 675.8MiB. All 96 verifier executions return
verified with equal counts. Eight processes reduce elapsed time by 15.2% versus
four with approximately twice the worker memory. Eight-process samples vary
from 2.589s to 3.186s. Evidence is sibling runtime migration-performance files
concurrency_scale_128.py, concurrency-scale-128.jsonl and the empty stderr file.

These are warm-cache synthetic fixture directories of approximately 40MB each.
Fixture construction is excluded and verifier startup included. A separate local
bundle build process was observed during this experiment, so this is not an
exclusive idle-host benchmark. Production migration scheduling remains serial.
Same-store concurrency, large-store disk throughput and cancellation acceptance
remain unverified. Temporary fixtures were cleaned on normal exit.


### 2026-12-08 production migration concurrency integration

The existing removePublicationFilesystemIdentities owner now schedules at most
four independent project stores. The canonical per-project hash directory keeps
native store locks and index installations disjoint. Rowid traversal claims one
bounded 32KiB receipt synchronously before yielding, preventing duplicate work
without loading the account's publications. The verified immutable bundle is
resolved once. Host receipt updates remain synchronous compare-and-swap writes
after native acknowledgement. Completed projects remain idempotently reusable
on retry.

The first failure aborts sibling subprocesses and stops further scheduling.
The owner drains all running tasks before returning the original failure or
external cancellation, preventing background work after database cleanup.
Abort listeners are removed in finally. Progress carries project-qualified
native phase counters plus verified-publications completed/total from actual
finished receipts, without combining incompatible byte/row denominators.
Existing startup readiness and postconditions remain mandatory.

Initial focused host regressions passed 15 tests, including a nine-project
fixture proving a peak of four workers, unique store scheduling and exact
monotonic completion counts. Failure and external-abort tests prove scheduling
stops and sibling signals are cancelled. Daemon production TypeScript passed.
Semantica's combined affected regression remains 236 passing, with supporting
real subprocess concurrency experiments recorded above. Case owner remains
journey-account-lifecycle; baseline and hard gates are unchanged. Integrated
change-verification remains blocked by missing T3 runtime pins. Immutable
Semantica artifact integration, packaged acceptance and real large-store
throughput/cancellation measurements remain gaps. No package/product or
persisted-contract/profile revision increment accompanies this scheduling change.

Final host selection passed all 32 tests across native maintenance, knowledge applicability and profile upgrade owners.
