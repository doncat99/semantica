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
