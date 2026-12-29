# Preserve refined extraction batches and recovery identity

- Record ID: `2026-12-29-preserve-refined-extraction-batches`
- Date / author: 2026-12-29 / Codex
- Status: verified-in-stated-scope
- Fork base revision: `2f4bfa807fe396896348abe1572d168fa3384096`
- Upstream reference: `origin/main` at `22d23f15cc4b5d9131c0ca8bcf7a649d7fde6ba6`
- Related issue / PR / commits / records: App Run `a507addd-eaf6-4f54-b4a8-82c73330ddb9`; packaged Semantica artifact `22d23f15cc4b5d9131c0ca8bcf7a649d7fde6ba6`

## Reason and scope

The packaged worker failed an adaptive `MODEL_CONTEXT_BUDGET_EXCEEDED` refinement with `IndexError` in `_extract_window`. `_extraction_context_batches` yields each child as a list of evidence records. The caller indexed `first[1]` and `second[1]` as though each child were a pair. A one-record child crashed, and a larger child would select only its second record before registering recovery work.

Repair the existing Semantica extraction scheduler. Preserve every parent evidence record across refinement and keep the durable child-batch ledger and resumed extraction aligned with the exact child batches. This change does not alter model prompts, source identity, persisted business revisions or the native extraction owner.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/semantic_publication_builder.py::_extraction_context_batches`, `_extract_window`, `register_batch_children`, and `ExtractionRecords.work_plan`.
- Actual callers / config / exports / tests / recent removals checked: `build_semantic_artifacts` reaches `_extract_project_sources`, which invokes `_extract_window`; `tests/test_semantic_artifact_grounding_budget.py` owns request-budget refinement and `tests/triplet_store/test_extraction_records.py` owns durable work-plan persistence.
- Decision: repair native owner.
- Evidence no second implementation is introduced: refinement continues to call `_extraction_context_batches` and `register_batch_children`; no alternate planner or ledger was added.

## Approach and actual changes

- Changed `semantica/semantic_publication_builder.py` to keep refined child batches intact, verify that the children still cover all parent evidence, verify that every child reduces request size, then persist and schedule those same child batches.
- Added regressions for one-record child batches and durable recovery after reopening the native store. The resume assertion verifies that completed child batches are reused without rerunning extraction.
- No contract/schema migration, dependency, prompt, model-call policy or runtime fallback was added.
- No existing user data or customer material was read or modified by the tests.

## Verification and limitations

- The new one-record refinement regression failed against the pre-fix `main` code at `first[1]` with `IndexError`, then passed after the fix.
- `.venv/bin/python -m pytest -q tests/test_semantic_artifact_grounding_budget.py tests/triplet_store/test_extraction_records.py tests/test_semantic_worker_release.py tests/test_semantic_worker_validation_diagnostics.py` — 98 passed.
- `python -m compileall -q semantica/semantic_publication_builder.py tests/test_semantic_artifact_grounding_budget.py` — passed.
- `ruff check semantica/semantic_publication_builder.py tests/test_semantic_artifact_grounding_budget.py` — blocked by 25 existing lint findings elsewhere in these files; no finding points to the changed extraction-refinement lines.
- The selected long-context test `test_long_extraction_visits_tail_and_preserves_absolute_repeated_mentions` still fails its existing receipt-count assertion (`27 != 2 * 21`). It failed identically on a temporary clean worktree at base revision `2f4bfa80`, before this change. The temporary worktree was removed. This result is not claimed as passing or caused by this change.
- Full native release publication, relocated packaged worker acceptance and App-level verification have not run yet.

## Upstream merge assessment

- Disposition: keep.
- Incoming upstream revision reviewed: `origin/main` at `22d23f15cc4b5d9131c0ca8bcf7a649d7fde6ba6` contains the same `first[1]` / `second[1]` refinement code and has no correction.
- The repair stays in Semantica's existing native extraction scheduler and must remain in the fork until the upstream owner adopts an equivalent batch-shape and evidence-preservation contract.
- Required consumer/regression checks after merge: rerun the budget-refinement and durable work-plan tests, publish the exact worker revision, verify the package pin and packaged manifest revision match, then run relocated native acceptance.
