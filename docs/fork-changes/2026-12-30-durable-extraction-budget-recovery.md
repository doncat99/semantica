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
