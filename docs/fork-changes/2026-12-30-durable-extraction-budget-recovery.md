# Durable extraction budget recovery

- Record ID: 2026-12-30-durable-extraction-budget-recovery
- Date / author: 2026-12-30 / Codex
- Status: verified-in-stated-scope
- Fork base revision: 5d4db56e115baf180cbff24ecefb6b296753ac9a
- Upstream reference: not inspected
- Related issue / PR / commits / records: pending

## Reason and scope

Nested extraction units could omit their actual context budget. Resume then
replanned against a mutable adaptive budget and could fail to match the saved
batch digest. Persist the budget used to create each batch and propagate it
through evidence and source-range splitting.

## Native capability assessment

- Existing owner: semantica/semantic_publication_builder.py::_extract_window.
- Callers and tests inspected: its native extraction scheduler, batch_work,
  register_children, register_batch_children, resolve_batch, and the adaptive
  interruption tests in tests/test_semantic_artifact_grounding_budget.py.
  ExtractionRecords.work_plan already stores contextBudget and rejects identity
  changes; its writer and consumers remain unchanged.
- Decision: repair the native owner; no second scheduler or ledger is introduced.

## Approach and actual changes

- Each queued item carries its actual budget alongside the window and batch.
  Initial planning selects once; initial parents, evidence children and source
  descendants retain that value. Batch state writes use the batch identity.
- Resume uses only persisted budgets. Incomplete units missing a required
  budget return EXTRACTION_WORK_PLAN_UNRESOLVABLE without a paid call.
- Existing completed windows remain reusable. No schema revision, migration,
  product version, customer-data mutation or dependency change is introduced.
- The regression runs interruption and recovery in separate Python processes
  with a persistent native store. Adaptive budget changes from 1000 to 1;
  batch digests and budgets remain identical and completed requests do not repeat.
- Model / network / cost impact: the regression stubs extraction, with no model
  or network requests.
- Planned but not implemented: released artifact and packaged App validation.

## Verification and limitations

- Red specification reproduced missing contextBudget before the source fix.
- Command: .venv/bin/pytest -q tests/test_semantic_artifact_grounding_budget.py tests/triplet_store/test_extraction_records.py
- Result: 58 passed (focused extraction and native-ledger regressions), including
  two-level evidence splitting across separate processes and rejection of a
  missing budget before replanning or calling the extractor.
- Full repository tests not run, following the scoped test requirement.
- Real customer profiles were not modified. Old incomplete plans without the
  necessary budget cannot be reconstructed safely; no guessed repair is added.
- Source tests do not establish artifact publication or App acceptance.

## Upstream merge assessment

- Disposition: keep the native repair pending review of any incoming upstream.
- Incoming upstream revision reviewed: not inspected.
- Overlap: extraction scheduler and work-plan recovery in the publication builder.
- Retain exact budget propagation and digest matching if this owner is merged.
- Required checks: both focused modules and artifact-level restart acceptance.

## Dated follow-ups

- 2026-12-30: Implemented budget propagation and separate-process restart
  regression; artifact publication and packaged acceptance remain outstanding.
- 2026-12-30: Native release acceptance exposed the outer source scheduler's
  root-plan producer, which still omitted contextBudget. Reproduced with the
  full native build/reopen test, fixed that producer, and added an assertion
  that every newly queued root has its actual positive budget before persistence.
  The full-build/reopen regression and the two focused extraction/ledger modules
  passed together: 59 tests in 4.74 seconds. Native artifact acceptance remains
  required before packaging.

### 2026-12-30 — systemic audit correction and bounded implementation

Inspected base: 07f82d5deb758de7d98943422f32c8ae98bbcf0b. Earlier focused
success did not prove this capability repaired. The latest packaged failure
uses that revision and is not an old-artifact issue. This follow-up is only
verified in the source-level scopes below, not released or App-qualified.

Native owners remain ExtractionRecords.work_plan, _extract_window,
_iter_grounded_window_results and the existing publication pipeline. No second
scheduler, store, provider or compatibility reader was added.

Implemented without changing serialized ledger fields or versions:

- work_plan writes require the writer's expected baseline for existing-unit
  changes. Under the existing publication lock, only changed units are merged;
  unchanged stale units cannot overwrite another thread. A competing change to
  the same unit fails before any store update. The source scheduler and window
  scheduler both supply their acquired baseline. This does not fix the
  source-wide serialization/performance limitation.
- Root closeout derives the complete ordered descendant-leaf result set from
  the ledger. It includes already successful work from earlier processes,
  checks terminal coverage and native completion receipts before root success,
  and removes the invocation-local accepted_units zip as completion authority.
- Grounded assembly reads child source extents using each contribution's exact
  original range, and yields that range for entity/relation/evidence offsets.
- Missing root budgets and missing child completion expose safe reason/work
  unit identity diagnostics, with no source text or credentials.
- Existing test observers accept the native owner's expected-baseline argument;
  the old truthy-contributions assertion now requires all four unique results.

Red specifications demonstrated queued overwriting expanded, partial restart
returning three references for four accepted calls, and rejection of valid
child ranges. Focused verification after repair:

- 86 passed: tests/triplet_store/test_extraction_records.py,
  tests/test_semantic_artifact_grounding_budget.py,
  tests/test_semantic_artifact_native_extraction.py, and
  tests/test_native_build_pipeline.py::test_pending_native_generation_activates_and_reads_back_after_reopen.
- 5 passed in the preceding targeted run: eight stale concurrent writers,
  nonempty split assembly with/without interruption, actual build crash before
  publication, and failed publication recovering to ready without rebuy.
- Nonempty split checks retain native typed extraction, grounding, accepted
  handoff, facts and receipts; only generation and the injected parent
  truncation are fixtures. They check exact source offsets, four entities,
  two relations, four unique receipts, restart readback and no repeated calls.
- No whole-repository suite, customer-data writes or online model calls.
- git diff --check passed. Source qualification is not immutable-artifact or
  packaged App acceptance; those remain pending.

Remaining blockers, deliberately not presented as repaired:

1. Whole-source JSON workPlan still has a 256 KiB limit and is rewritten on each
   change. The required per-unit persistent contract and explicit offline
   conversion are subject to the host's exact version/data approval gate.
2. Existing incomplete plans missing budgets remain unresolvable. No budget is
   guessed, no old plan is deleted, and no paid work is automatically replayed.
3. Complete prompt/schema/request budget planning, plan-scoped progress,
   aggregate refinement/cost boundaries, and worker-to-host acceptance still
   need the coherent executable-plan contract; they are not closed by these
   source corrections.

Upstream assessment: incoming upstream not reviewed; retain the native-owner
repair only with concurrent-writer, restart completeness, original offsets,
receipt and final-publication regressions when resolving future merges.

### 2026-12-30 — approved per-unit ledger and capacity buffer (source only)

The user explicitly approved workPlanRevision unregistered -> 1 and host
knowledgehub-extraction-ledger currentRevision 0 -> 1 for implementation and
isolated acceptance. No actual customer-profile conversion is authorized.
This supersedes the earlier statement that the current work needs no contract
revision. Ordinary reads now use individually addressed work units in the same
native extraction-index; old JSON decoding exists only in offline maintenance.
Unit writes compare changed records with their baseline, retain immutable
successful units, and atomically register parent expansion with its children.
The initial/recovery traversal is bounded; active windows read their subtree.

The canonical capacity owner is _model_request_budget in the existing
publication builder. Policy: reserve model output once, then reserve ceil(10%
of the remaining input capacity) as uncertainty headroom. Keep one input token
for otherwise valid tiny capacities; the complete envelope must still pass.
The remainder covers the whole serialized request: prompt, schema, text,
evidence and JSON envelope. UTF-8 bytes remain a conservative token upper
bound, not measured provider tokens. This margin reduces boundary risk; it does
not guarantee output completeness or correct advertised provider capacity.

New roots and every descendant persist requestBudget with context capacity,
output reservation, capacity buffer and usable input ceiling. Children inherit
it, writes validate its arithmetic and forbid changing it in place. The
existing contextBudget remains the content-planning budget, not a second output
reservation. Exact entity request sizing runs before the first model call;
relay admission reads the same persisted ceiling through execution context.
Recovery does not recompute the margin from a changed policy/adaptive cache.
A changed model capacity or inconsistent child budget is an explicit gap before
calls. Historical units without provable request capacity report
MISSING_REQUEST_BUDGET; conversion must not fabricate that information.

Source evidence: 96 passed using
.venv/bin/pytest -q tests/test_semantic_artifact_grounding_budget.py tests/triplet_store/test_extraction_records.py tests/test_semantic_artifact_native_extraction.py tests/test_native_build_pipeline.py::test_build_executes_real_native_dependency_stages
in 51 seconds. New red specs failed before implementation: absent capacity
owner and an oversized envelope reaching the network stub. Passing regressions
cover full-envelope planning without lost evidence, buffer-space rejection
before network, frozen relay admission, budget arithmetic/immutability and
separate-process recovery with policy recomputation explicitly forbidden.
No whole-repository suite, network/model requests or customer writes occurred.

Delivery remains incomplete: immutable artifact/pin and packaged process-boundary
acceptance are pending. Full conversion backup/manifest/graph validation,
aggregate request/depth/cost bounds, plan-scoped progress and comprehensive
relation-stage recovery still require completion; these checks are not claimed
by the 96 source tests. Native-first/upstream merge assessment remains unchanged.


### Completion follow-up — structural bounds and installed acceptance

Native owners inspected at ac7c119b: ExtractionRecords, _extract_window,
_relay_uncached and extract_grounded_window.run_stage. Reused their existing
Oxigraph ledger, CAS updates and SQLite accepted handoff; no second scheduler
or knowledge store was introduced. Readiness now verifies current member
counts/addresses/parent indexes and topology as well as old plans. Offline
conversion writes and fsyncs an identity-bound original manifest before atomic
replacement; its directory/count are acknowledged, and all converted graphs
are validated before readiness succeeds. Missing historical budgets still block
only the affected readiness upgrade without guessing or discarding paid work.

Each original window has a cumulative 256 request reservation budget, eight
per unit, 512 units and depth 16. Both entity and relation sends consume these
persisted reservations before transport; restart does not reset them. These
are explicit resource ceilings, not recall truncation: exhaustion returns a
typed failure with completed results retained. At most 256 times the frozen
output-token allowance is reserved per window; actual provider cost is not
inferred from this bound. Crash after reservation may conservatively consume a
slot without an upstream call, avoiding unaccounted retry loops. Initial unit
registration and adaptive expansion share the same limits.

Progress metadata binds counters to project, source/recipe identity, model and
stage through workPlanId. Changed phases cannot be compared as one denominator.
The existing native accepted handoff already recovers both entity and relation
stages after process exit without repeating accepted calls. Its fixture is now
shared with the relocated artifact qualification script, which runs isolated
fresh processes for after-accept and after-adopt interruption in both stages.
A relation-stage capacity/output failure is attributed explicitly and preserves
the accepted entity binding; it does not repartition the whole window and pay
for its entities again. Such a relation remains a typed failure requiring an
explicit retry/adequate model, not fabricated completeness or silently omitted
cross-batch relations. Automatic relation repartitioning is not claimed.

Focused source evidence before this follow-up: 139 passed in 26.63 seconds.
Further focused checks and immutable artifact/App qualification are recorded by
the host delivery receipt; publication alone is not product acceptance.
Upstream merge: retain these native-owner invariants and shared acceptance when
resolving changes to extraction, maintenance or request transport.
