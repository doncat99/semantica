# Fixed-window extraction ownership consolidation

- Status: source implemented and focused verification passed; published worker and packaged CFA acceptance pending.
- Fork base: e9802d58322d1002441069a6e54b0a7438379a4c.
- Upstream inspected: local upstream/main e9645391bb4c69b77ea5b841aa5653ffa0835572.

## Reason and native assessment

The production CFA run failed before a model call in the fork's location
context SQL. A 12,000-location text fixture reproduces the reader work-budget
failure. These document context/reader/publication modules are fork additions,
not upstream extraction APIs. Upstream semantic_extract.methods and
ParallelismManager remain the extraction/concurrency owners.

## Approved approach

Move paid-result adoption and recovery from grounded_window to the existing
ExtractionRecords store owner. Keep the generic strict entity/relation sequence
and bounded transport failure handling in grounded_window, without storage
arguments. Ordinary fixed windows read indexed overlapping locations directly;
only explicit structure dependencies require context expansion. Consolidate
document query ownership in semantic_document_reader. Remove superseded dynamic
context batching and replay execution rather than retaining an old executor.
Preserve existing result identities, paid receipts, document structures, fixed
4096-character planning and independently committed extraction stages. No
package, profile or persistent schema revision increment is authorized or made.

## Verification and limitations

Pending focused reader, extraction, real-process crash/recovery, native artifact
qualification and packaged CFA execution. No whole-repository test run.
Existing unrelated dependency/ONNX work is outside this change.

### 2026-12-30 implementation and evidence

- `ExtractionRecords.stage_runner` now owns accepted-response adoption, native
  receipts and stage recovery. `grounded_window` delegates only to the existing
  entity/relation methods and a caller-supplied stage callback. Model identity
  validation and entity-before-relation durable handoff remain enforced.
- Deleted `_extraction_context_batches`, `_replay_extraction_batches`, and the
  entire `semantic_document_context.py` query/session/temporary-table executor.
  The reader owns its one indexed structural-dependency query; overlap is
  materialized before table-header lookups. Ordinary text skips expansion.
- Address and hydrated-context totals have explicit row/byte budgets. Overruns
  fail explicitly, with no truncation or dynamic repartitioning. Reader budget
  failures now keep `DOCUMENT_READER_BUDGET_EXCEEDED` and failed-window identity
  through the worker protocol.
- Budget readmission only accepts fixed pending units and preserves completed
  payloads. Dynamic pending plans require the existing explicit reconciliation
  owner. The cleanup script no longer guesses unadopted extraction keys by
  replaying a historical algorithm; such cleanup is refused without exact
  persisted identities. Adopted-result and embedding retirement remain supported.
- Focused reader, fixed-window, stage-handoff and worker-error run: 63 passed.
  Final callback consumers/cache contention run: 40 passed. Earlier maintenance,
  grounding, retirement and processing-identity run: 116 passed plus one fixture
  failure; the corrected current-plan backup/reentry fixture subsequently passed.
  Two new cumulative-byte and unsafe-cleanup regressions passed. No full suite.
- The release extraction acceptance script passed separate-process crashes
  after acceptance/adoption for both stages, budget maintenance, explicit fixed
  reconciliation and fixed-window interruption/reuse. No external model calls.
- Read-only reproduction on the actual CFA failed range [178,1423] returned
  1245 characters and 9 location records. Structural metadata query: 0.0026s;
  complete window grounding: 0.0057s. No profile writes or model calls.
- Existing data identities, paid results, receipts and contract/package versions
  are unchanged. No automatic historical-ledger modification is introduced.

Auto Test: `capability-library-prepare`, primary `journey-library`, delta update
to supporting extraction/reader evidence. No baseline or hard-gate change. The
full primary owner and change-verification selection are not claimed passed;
packaged execution still requires the exact newly published artifact.

### 2026-12-30 complete-source reader qualification correction

Read-only verification of all 848 CFA fixed windows exposed two remaining
multirow table failures. Materializing only overlap still rescanned a table's
cells and nearest section for each overlapping cell. The first artifact build
was cancelled before consumption. A 2-table, 16-row, 7-column synthetic reader
regression reproduced the same budget failure before the correction.

The reader now materializes each touched table's header-only metadata once,
then joins the bounded intersections to that metadata. Native table identities,
required headers/sections/dependencies and existing SQL work limits are retained.
No persistent index, schema increment or customer-data change is needed. All
18 source-location regressions passed. A fresh complete-source read-only pass
returned 848/848 windows without failure, maximum 4095 characters and 108
evidence records per window, in 8.981s (slowest window 0.181s). No model calls
or profile writes. This proves reader qualification, not model extraction or
packaged acceptance.

## Upstream merge assessment

Adapt: retain only product-required provenance and persistence integration;
delegate extraction and concurrency to their existing upstream owners. No
alternative extraction implementation or runtime compatibility reader is added.
