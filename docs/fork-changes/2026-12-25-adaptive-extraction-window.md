# Adapt grounded extraction windows when model limits are hit

- Record ID: 2026-12-25-adaptive-extraction-window
- Date / author: 2026-12-25 / Codex
- Status: verified-in-stated-scope
- Fork base revision: `648da922e0f6982489686f6c5653249e253f5f4e`
- Upstream reference: not inspected in this task
- Related issue / PR / commits / records: pending

## Reason and scope

The project build can fail when a fixed text window exceeds the admitted model
input budget or when structured extraction output is cut off at the provider's
output limit. Adapt only the failing extraction work by splitting its source
window; keep accepted batches, source coordinates, strict grounding and durable
receipt identities intact. Refusals and unrelated invalid responses remain
typed failures. This change does not replay a real user profile job.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/semantic_publication_builder.py::_extract_window`, `_extract_window_context`, `_generation_content`, and `semantica/semantic_extract/grounded_window.py::extract_grounded_window`.
- Actual callers / config / exports / tests / recent removals checked: project build extraction caller; `tests/test_semantic_artifact_long_context.py`, `tests/test_semantic_artifact_grounding_budget.py`, `tests/test_semantic_artifact_native_extraction.py`, and `tests/test_semantic_model_capacity.py`.
- Decision: repair native owner.
- Evidence no second implementation is introduced: adaptive subdivision stays in the existing `_extract_window` loop and continues to call the canonical grounded extractor.

## Approach and actual changes

- Changed files and why: `semantica/semantic_publication_builder.py` now refines an oversized fixed request by splitting the source window, retries only the failing evidence batch after request-budget rejection, splits the failing source window after length truncation, and classifies refusal separately. `tests/test_semantic_artifact_grounding_budget.py` specifies input and fixed-context splitting, output truncation, refusal non-retry, typed minimum-size failure and persistent paid-work reuse.
- Contract / consumer / stored-data impact and migration or deletion targets: no external contract, schema, profile revision or migration change. Adaptive child windows use the existing native extraction owner and its exact child source ranges/grounding digests; completed child work restores through existing receipts and accepted-body cache.
- Model / network / dependency / cost impact: only retry failed work at smaller source extents; possible extra model calls for a request that already failed locally or returned a truncated result.
- Planned but not implemented: publishing a Semantica release and updating OntoScience's exact artifact pin are outside this source repair and remain pending.

## Verification and limitations

- Commands and results (include scope and evidence paths):
  - `pytest -q tests/test_semantic_artifact_grounding_budget.py tests/test_semantic_artifact_long_context.py tests/test_semantic_artifact_native_extraction.py` — 54 passed.
  - `python -m py_compile semantica/semantic_publication_builder.py` — passed.
  - `git diff --check` — passed.
  - Broader related run `pytest -q tests/test_semantic_artifact_grounding_budget.py tests/test_semantic_artifact_long_context.py tests/test_semantic_artifact_native_extraction.py tests/test_native_extraction_handoff.py tests/semantic_extract/test_structured_grounding.py` — 78 passed, 2 failed because this environment lacks the `sqlite_vec` Python package in child-process full-build tests (`test_actual_build_restarts_without_rebuy_or_checkpoint_before_publication` and `test_failed_publication_recovers_to_ready_without_repeating_paid_work`). The two failures reached embedding-store setup after extraction and do not exercise the changed owner.
- Checks not run and why: full repository suite not run; the focused source-extraction suite and relevant native handoff cases were selected for this owner change. No provider or user profile call was made.
- Known risks / unresolved questions: output truncation can occur after a paid request; smaller retries may incur additional provider cost. High structural context may still require multiple evidence batches; adaptive source ranges are grounded and independently persisted, but a full build/release with native runtime dependencies remains unverified here.

## Upstream merge assessment

- Disposition: pending.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: upstream may change `_extract_window` or generation output error codes.
- Conditions to retain, adapt or remove this change: compare upstream extraction budgeting and finish-reason classification before merge.

## Dated follow-ups

2026-12-25 / Codex: implemented and verified the focused source-extraction scope above. The release artifact boundary remains pending; current OntoScience pin is `648da922e0f6982489686f6c5653249e253f5f4e`, so this local source repair is not yet present in the packaged App.

2026-12-25 / Codex: follow-up correction — the first implementation split only
the current failed window and did not retain capacity feedback for later work.
See [adaptive model capacity learning](2026-12-25-adaptive-model-capacity.md)
for the persisted, relay-scoped follow-up and its narrower verification.
