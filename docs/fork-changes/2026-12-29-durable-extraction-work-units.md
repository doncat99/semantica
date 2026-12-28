# Durable extraction work units

## Reason

The model extraction builder previously dispatched parser-sized windows and
only discovered unsafe output sizes after a paid request was truncated. Its
progress counter therefore described parser chunks while the actual work was a
larger, dynamically split request graph.

## Native owner inspected

`semantica/semantic_publication_builder.py` owns source-window planning,
extraction batching, adaptive splitting and progress emission. The request
contract is owned by `semantica/semantic_artifact_schema.py`.

## Implementation

Extraction windows are now deterministically planned at 4096 characters before
dispatch, preserving exact source ranges and stable digest work-unit IDs. The
native extraction owner persists a bounded identity-only work plan in the same
project extraction index as the receipts. Dynamic splits append child ranges;
the parent records the accepted child grounding identities, and restart
reconstructs them only after validating every native receipt. The builder emits
a ledger with queued, running, retrying, failed, interrupted and succeeded
states. Platform Run remains lifecycle/checkpoint ownership and does not copy a
second completion ledger.

## Verification and limitations

Focused Python tests cover deterministic planning, durable ledger validation,
native restart/recovery and repeated input identity (66 focused tests passed).
The published artifact and host pin still must be updated before this change
can be claimed by an App build.

### 2026-12-29 / Codex — recovery closeout correction

- Status correction: the first ledger implementation filtered succeeded leaves before checking whether the parent window was complete. A restart could therefore re-enter a fully completed child graph instead of atomically completing the parent.
- Repair: retain all descendant leaves for the completion check, reconstruct child completion by exact source range, order leaves by their persisted ancestry/sequence path, and write the parent completion only after every referenced receipt validates. No model call is made during this closeout path.
- Host checkpoint correction: the daemon checkpoint stores only bounded scalar progress (`completedWorkUnits`, `totalWorkUnits`, `percent`, `stage`). The durable Semantica work ledger remains the single child-state owner; IDs and full ledger rows are not copied into the platform checkpoint.
- Verification: `pytest -q tests/test_semantic_artifact_grounding_budget.py tests/triplet_store/test_extraction_records.py tests/test_semantic_artifact_scheduling.py` — 71 passed; `python -m py_compile semantica/semantic_publication_builder.py semantica/triplet_store/extraction_records.py` — pending final run; daemon recovery test — 1 passed; daemon typecheck — passed.
- Remaining delivery condition: `content/data/semantica-release.json` still pins `8059d750`; this source repair is not in the packaged App until a new immutable Semantica artifact is built, relocated/qualified, and pinned by OntoScience.
