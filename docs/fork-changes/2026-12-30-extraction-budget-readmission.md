# Replay-verified extraction budget readmission

Inspected base: 9562135e. Native owners are ExtractionRecords (ledger, CAS,
backup and offline conversion), semantic_publication_builder (evidence batching
and execution admission), and native_maintenance (installed offline entry point).
Consumers are OntoScience's maintenance adapter and extraction worker.

Plan: separate lossless storage conversion from selected-operation budget
readiness. Reconstruct saved evidence using its persisted budget without
re-running current prompt admission. Explicit offline readmission binds an
immutable source reader and generation recipe to one selected ledger; replay
must prove every unfinished batch before writes. Correct the historical
first[1]/second[1] record-versus-batch defect only on exact replay evidence.
Preserve completed results, receipts, attempts and unrelated plans. Missing
historical request limits are newly admitted future capacity, never represented
as recovered historical observations. No schema/product/profile increment.

Implemented in ExtractionRecords, semantic_publication_builder and
native_maintenance, with the release acceptance harness and focused native
regressions updated together. Storage conversion retains missing optional
budgets; execution admission remains strict for unfinished selected work.
Completed work is reused before operational budget checks. Evidence replay
delegates to the native batch owner without applying today's prompt envelope.

Verification: 29 focused tests passed (64 deselected); after strengthening the
completed-payload invariant, five affected readmission/restart tests passed.
The source-installed process scenario proved dry-run immutability, verified
backup, idempotency, receipt preservation and zero external model calls. The
same scenario is now part of immutable native release qualification.

Read-only replay of the exact CFA selection produced zero gaps, 126 proven
evidence repairs and 993 retained units from 994 original units; one unused
zero-attempt placeholder aliases an actual execution unit. This is inspection
evidence, not a customer write or completed extraction. The implementation
rejects any change to a succeeded unit's entire payload before writing.

No upstream merge is included. This repairs fork-owned extraction recovery;
future upstream merges must retain the native ledger/replay ownership and
separate-process acceptance. Immutable artifact qualification, customer
maintenance and full App verification remain pending at this source commit.

Pre-publication follow-up: actual CFA inspection showed append order differs
from the indexed reader's canonical order. A reversed-order regression reproduced
a false postcondition failure after an otherwise correct write. Postconditions
now compare exact identity-to-payload maps, preserving every field without
treating storage enumeration order as business identity. No customer write had
occurred; the superseded artifact build was canceled before maintenance.
