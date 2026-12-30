# Explicit reconciliation of historical extraction scheduling

## Native assessment

Inspected main 682a2adb013789a671077269bc166e8b5e71eac5. Native
ExtractionRecords owns work plans, accepted operation receipts, atomic RDF
updates and verified backups. The publication builder uses native TextSplitter
windows through _source_windows and _planned_extraction_windows. Its fixed
executor correctly refuses unfinished dynamic trees, but explicit offline
maintenance did not yet convert those trees.

## Implementation

Extend ExtractionRecords, not the executor. Explicit selected-source
reconciliation verifies original window completions, preserves all scheduling
records covered by those windows, and replaces unfinished scheduling with the
same native fixed windows used by publication. Exact current tasks retain
attempts and admitted budgets. Normal reads never invoke maintenance. No
schema, profile or package version changes. No model transport is used.

The native maintenance CLI reuses reader digest, parser, recipe and model
admission. Conversion backs up the original plan before one atomic replacement
and verifies the result. Re-entry proposes no changes. Accepted operation data
is never rewritten. A succeeded partial batch without a verified original
window reports PARTIAL_ACCEPTED_WINDOW; it is not discarded or charged again.

## Evidence and limitations

Focused extraction recovery/fixed-window tests: 20 passed. Regression first
failed for the missing operation. Coverage includes failed backup, paid
scheduling preservation, exact ranges, idempotency and partial-paid rejection.
Installed-process release qualification additionally converts a split plan,
verifies backups and receipts, and repeats the operation in another process.
Artifact qualification and real profile application remain pending publication.

## Upstream merge assessment

Keep: this is offline maintenance at the native ledger owner, with no alternate
extraction algorithm. Reassess against future upstream durable-plan recovery.

Follow-up: re-entry also recognizes completed current fixed subwindows after
extraction has advanced. A focused regression first demonstrated that checking
only original parser windows incorrectly classified this as partial evidence.
Both original and native fixed ranges now verify their native completion;
interrupted exact current tasks retain attempts and admitted budgets too.
