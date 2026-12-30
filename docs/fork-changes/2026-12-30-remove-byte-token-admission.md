# Remove byte-based model token admission

- Record ID: 2026-12-30-remove-byte-token-admission
- Date / author: 2026-12-30 / Codex
- Status: verified-in-stated-scope
- Fork base revision: 3b227f867cf0937e7f1824da60a86a7ee20af07b
- Upstream reference: local upstream/main e9645391bb4c69b77ea5b841aa5653ffa0835572
- Related commit: 52fa9451 introduced the relay byte/token comparison.

## Reason and scope

The fork relay compared serialized UTF-8 JSON bytes with an input token
budget. This falsely rejected requests before transport, including Chinese
content and schema overhead. No tokenizer established that token count.
This correction removes that relay admission; it does not certify the
ongoing fixed-window extraction refactor.

## Native capability assessment

- Native owner: semantic_extract/methods.py entity/relation extraction and
  split/splitter.py TextSplitter. The inspected upstream uses character
  thresholds, not this relay JSON-byte comparison.
- Fork transport owner: semantic_publication_builder.py::_relay_uncached.
  Its existing HTTP error decoder preserves typed gateway failures.
- Decision: remove the unsupported fork admission and reuse transport error
  handling. No tokenizer, replacement byte cap or second admission owner added.

## Approach and actual changes

- Removed the relay byte/token comparison for generation operations.
- Removed the unqualified byte cap from the in-progress fixed-window draft.
  The draft ledger retains model budget metadata; it is not a byte limit.
- Updated obsolete relay rejection tests and added coverage proving Chinese
  JSON/schema requests reach mocked transport and real gateway error fields
  survive decoding.
- No schema/product version changes, customer data writes or paid calls.
- Other request planners and the incomplete native fixed-window consolidation
  are outside this scoped verification; no claim that all budgeting is fixed.

## Verification and limitations

Command: `.venv/bin/python -m pytest -q tests/test_semantic_model_capacity.py tests/test_semantic_artifact_grounding_budget.py -k "json_bytes or gateway_context_error or large_valid_request or embedding_is_not or relay_does_not" --tb=short`

- Before source correction: capacity module reproduced four failures.
- After correction: 8 passed, 37 deselected. All transport is mocked.
- Full suite not run. Native artifact rebuild and App acceptance not run.
- Ongoing fixed-window work remains unqualified and must be completed before
  publishing this combined working tree.

## Upstream merge assessment

- Disposition: keep deletion; the inspected upstream has no equivalent relay
  gate to preserve. Recheck extraction entry points and transport error
  propagation after merging upstream changes.

## 2026-12-30 follow-up

The fixed-window consolidation is now source-verified in
2026-12-30-native-fixed-window-extraction.md. Its native execution and recovery
checks replace the superseded adaptive execution specifications. This does not
retroactively establish artifact or packaged App acceptance for this record.
