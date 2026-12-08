# Remove fixed deadline from filesystem identity verification

- Record ID: 2026-12-08-unbounded-filesystem-identity-upgrade
- Date / author: 2026-12-08 / Codex
- Status: implemented; focused checks passed; packaged integration pending
- Fork base revision: e68fa36ae9ecb7755f55c8ddf070a54c0130286b
- Upstream reference: not inspected
- Related issue / PR / commits / records: pending

## Reason and scope

The host's `knowledge-applicability` profile upgrade verifies every adopted
Semantica publication before removing obsolete filesystem identity metadata.
Its fixed 600-second verification deadline rejected a valid 3.4 GB store. This
change removes the wall-clock deadline for that explicit offline verification
and emits factual phase progress. Cancellation checks and integrity validation
remain active.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/native_maintenance.py::verify_native_installation`, `remove_filesystem_identity`, and the `--remove-filesystem-identity` CLI operation.
- Actual callers / config / exports / tests / recent removals checked: OntoScience `apps/daemon/src/knowledgehub/semantica/applicability-upgrade.ts::removePublicationFilesystemIdentities`; `tests/test_native_maintenance.py`.
- Decision: repair native owner.
- Evidence no second implementation is introduced: the existing verifier and progress callback are extended in place.

## Approach and actual changes

- Changed files and why: native maintenance emits JSONL phase events and permits this migration to disable its fixed deadline; tests assert exact denominators and unknown-total phases.
- Contract / consumer / stored-data impact and migration or deletion targets: no stored contract or data revision change. The verifier still checks every existing integrity condition.
- Model / network / dependency / cost impact: no model or network calls. Verification can run for as long as the complete store requires.
- OntoScience consumer: host streams JSONL progress through workspace IPC to ProductAccessGate. Existing artifact pin still requires integration.

## Verification and limitations

- Commands and results: `.venv/bin/python -m pytest -q tests/test_native_maintenance.py` passed 13 tests, including the simulated hours/cancellation regression. Host focused checks passed 27 daemon tests and 2 web tests, plus daemon/web TypeScript checks.
- Checks not run: real large-store migration and packaged artifact integration remain pending.
- Known risks / unresolved questions: SQLite integrity checks and some native Oxigraph iteration steps do not expose a meaningful fractional denominator. Those phases report a stage and measured counters where available, without inventing a percentage.

## Upstream merge assessment

- Disposition: pending; native behavior has not been compared with upstream.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: upstream may change native publication verification or maintenance CLI protocol.
- Conditions to retain, adapt or remove this change: retain only while this fork's native owner remains the canonical publication verifier.

## Dated follow-ups

2026-12-08: added bounded progress emission, measured counters, explicit unbounded migration, and retained cancellation. No 100 GB benchmark has been run.

2026-12-08 audit correction: `GraphSearchIndex.open_native_positions` still calls
`semantic_document_reader.admit_content`, which has a 30-second content-admission
budget. Removing the outer migration deadlines does not remove that nested
budget. Duplicate keyword hashing and migration throughput optimizations remain
open. This commit does not establish unbounded execution across every consumer.
