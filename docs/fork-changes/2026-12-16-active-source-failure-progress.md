# Active source progress during chunk failure

- Record ID: 2026-12-16-active-source-failure-progress
- Date / author: 2026-12-16 / Codex
- Status: verified-in-stated-scope
- Fork base revision: fc00b6d75bcbbb46dcb54a282ed5405b97f13dfd
- Upstream reference: not inspected
- Related consumer: OntoScience Library material preparation

## Reason and scope

An active extraction emitted source state failed with 5 in-flight chunks,
10 failed chunks and 13 completed chunks. Library correctly displayed the
source state while the parent Run remained running, producing conflicting
terminal and active indications for a one-source project.

## Native capability assessment

- Owner: semantic_publication_builder.py::_extract_project_sources.phase.
- Inspected callers: _native_parallel_map, ParallelismManager.iter_results,
  and the OntoScience resource-registry and Library progress consumers.
- Existing regressions: test_semantic_artifact_scheduling.py and
  test_artifact_task_recovery.py, including source interleaving and paid reuse.
- Decision: repair the existing native owner; no host state substitution.

## Approach and actual changes

Centralize source state calculation within the existing phase. Active chunks
mean running; incomplete idle work means queued while retries and other jobs
settle. Once the scheduler drains, sources with failed chunks become failed.
Completed sources remain completed independently of another source's failure.
Counts and stored results are unchanged. No schema, profile or product version
changes, migrations, model requests, new dependencies or customer-data writes.

## Verification and limitations

- Red regression: both extracting and embedding cases failed before the repair
  because active failed sources were marked failed rather than running.
- Post-fix: `.venv/bin/python -m pytest -q
  tests/test_semantic_artifact_scheduling.py tests/test_artifact_task_recovery.py`
  passed all 19 tests. Two existing recovery mocks were updated to the current
  `_embed_source_range` seam after the first run exposed their obsolete
  `_embed_texts` signature. No runtime embedding contract was changed.
- OntoScience consumer: fileProgressStage.test.ts and projectProgress.test.ts
  passed all 32 tests, including active extraction/embedding with failed chunks.
- App artifact integration and packaged acceptance: pending; editing this
  checkout does not change an already built OntoScience App.

## Upstream merge assessment

- Disposition: pending; upstream revision not reviewed.
- Overlap: semantic_publication_builder source phase progress and scheduler.
- Retain until upstream provides equivalent source-state settlement semantics;
  rerun scheduling and recovery tests after merging.

## 2026-12-16: permanent-failure draining

The live quota rejection stopped chunk dispatch but already active chunks kept
issuing later model requests, including serialized cooldown probes. Repair the
same phase owner with a phase-scoped stop event checked before relay admission
and each subsequent context batch. Admitted requests finish and persist through
the existing ExtractionRecords owner; a completed last batch can still complete
its window. No paid work is discarded, no identity or persisted revision changes.

Native owners inspected: `_RelayCooldown.admit`, `_relay_json`,
`BaseProvider.generate_typed`, `_ProjectModelProvider`, `_execute_task` and
`ParallelismManager.iter_results`. Retry waits are interruptible at their existing
owners. The first permanent error remains the Run cause; wrapped BUILD_DRAINING
errors count as interrupted work. Progress includes phase/source execution state,
in-flight/waiting/completed requests, completed context batches and actual retries.
Only settled failures become terminal; already completed sources stay complete.

Verification: the initial two draining specifications failed before implementation.
Scheduling/recovery/native extraction/native handoff tests passed 60 tests,
including real child-process recovery without repeated model calls. Additional
scheduling regressions cover wrapped interruption, canceled retry accounting and
last-batch completion. Host progress tests passed 149 tests and a subsequent
component test verifies visible failure details and remaining requests.

Integration: the first local dependency build was deliberately stopped after an
additional wrapped-error correction; it is not an accepted artifact. A fresh
inventoried artifact build is required. Published pin, App packaging and real
profile acceptance remain separate; no customer profile has been changed.

## 2026-12-17: pre-publication verification

Re-ran `.venv/bin/python -m pytest -q tests/test_semantic_artifact_scheduling.py
 tests/test_artifact_task_recovery.py`: all 25 tests passed. `git diff --check`
also passed. This verifies the focused native scheduling/recovery scope; a fresh
published artifact and OntoScience packaged acceptance are still pending.
