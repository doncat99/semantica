# Split initial extraction windows rejected before model calls

- Record ID: 2026-12-28-fix-initial-extraction-context-split
- Date / author: 2026-12-28 / Codex
- Status: implemented-unverified
- Fork base revision: c33c3ab93e226bfb30af8c40ae886843e5afee55
- Upstream reference: not inspected for this defect
- Related issue / PR / commits / records: pending

## Reason and scope

Native extraction already bisects a window after a model request reports
`MODEL_CONTEXT_BUDGET_EXCEEDED`. A fixed text window that exceeds the input
budget is rejected earlier by `_extraction_context_batches` with the same code,
but the outer loop treated that planning error as terminal. This made valid
large windows fail before a request was sent. The change makes both paths use
the existing window bisection. It does not change model budgets, retry policy,
or persisted identities.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/semantic_publication_builder.py`, `_extract_window`, `_extraction_context_batches`, `_split_extraction_window`.
- Actual callers / config / exports / tests / recent removals checked: `tests/test_semantic_artifact_grounding_budget.py` and adaptive-budget commits `15099be6` and `c33c3ab9`.
- Decision: repair native owner.
- Evidence no second implementation is introduced: the existing `_split_extraction_window` is reused; no alternate pipeline or fallback is added.

## Approach and actual changes

- Changed `semantica/semantic_publication_builder.py` to route initial `MODEL_CONTEXT_BUDGET_EXCEEDED` planning errors through the existing split queue.
- Added a regression covering a fixed-context planning failure with that code.
- No contract, stored-data, migration, dependency, or model-selection changes.

## Verification and limitations

- Commands and results: not run yet; focused pytest is pending.
- Checks not run and why: full repository tests and native release build were not run.
- Known risks / unresolved questions: a new immutable native release must be built and pinned before packaged App delivery.

## Upstream merge assessment

- Disposition: keep until upstream provides equivalent behavior.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: future changes to `_extract_window` error handling may overlap.
- Conditions to retain, adapt or remove this change: remove only after an upstream implementation covers both planning and post-call context failures with the regression retained.

## Dated follow-ups

### 2026-12-28 / Codex — native release regression correction

- Status correction: the earlier extraction progress change exposed a release-only
  defect in the embedding phase. `work_unit_id` received a single-element batch
  wrapper while the extraction phase passed a source range, so all relocated
  native workers failed with `ValueError: not enough values to unpack`.
- Repair: embedding jobs now pass the canonical source range directly and all
  phase counters count one range per embedding work unit.
- Verification: `python -m py_compile semantica/semantic_publication_builder.py`
  passed. `pytest -q tests/test_native_extraction_handoff.py` produced 14 passed
  and 2 failed because the local environment lacks the required `sqlite-vec`
  package; the failures occur after the repaired work-unit dispatch and do not
  reproduce the unpacking error.
- Native Release run `52330164922` was inspected. Linux, Windows and macOS all
  failed at relocated model acceptance with the same unpacking error; the
  release publish job was skipped. A new native release remains required.

