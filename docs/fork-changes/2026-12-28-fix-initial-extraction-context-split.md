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

