# Recover historical extraction topology before budget conversion

- Record ID: 2026-12-30-extraction-topology-recovery
- Date / author: 2026-12-30 / Codex
- Status: implemented; focused source verification passed; artifact/runtime pending
- Fork base revision: f0c3d2903f4942277e0c41cda5ed5a0ff7944d39
- Upstream reference: not inspected; this is fork-owned durable extraction
- Related records: existing extraction-ledger conversion and recovery tests

## Reason and scope

Historical plans contain incorrect depths and expanded leaves. Missing model
budgets currently prevent any structural recovery. Repair topology independently
without inventing historical capacity, converting formats, or executing models.

## Native capability assessment

ExtractionRecords._work_topology_gaps, upgrade_work_plans and
_backup_work_plan own topology validation, offline conversion and durable backups.
native_maintenance.upgrade_extraction_ledger is the packaged caller. The builder
register_children/register_batch_children already persist expansion with children
in one save; historical data still needs explicit repair. Extend these native
owners; the host orchestrates only.

## Approach and actual changes

Implemented: derive depth from explicit parentId edges; demote an expanded leaf with
no completion evidence to interrupted; reject cycles, missing parents, range
coverage faults and ambiguous completion. Keep IDs, attempts, budgets, completed
units and all fact/receipt records. Inspect all plans before writing any; backup
original literals and atomically replace each changed historical literal.
No product, schema or profile revision increments. No new dependencies or paid
requests. Current-format ledgers continue through their existing strict owner.

## Verification and limitations

Focused selection in tests/triplet_store/test_extraction_records.py:
16 passed, 34 deselected. Covers topology repair independent of budgets,
completion evidence preservation, missing-parent/cycle/range/completion
rejection, all-graph preflight, interruption after verified backup followed
by separate-process CLI recovery and a second-process idempotency check,
and budget-only no-op. The process-boundary test passed after that strengthening.
No full suite ran.
native_maintenance exposes --repair-extraction-topology as an explicit offline
operation of the existing owner; ordinary reads and strict conversion remain
unchanged. Host orchestration selects this operation and validates its repair
and deferred-budget acknowledgement independently.
Packaged artifact qualification and customer-data execution have not run.
Topology recovery alone does not make missing-budget extraction executable.

2026-12-30 delivery follow-up: the existing installed extraction acceptance
script now verifies topology dry-run immutability, paid-result preservation,
verified original backup and idempotent independent CLI processes with missing
budgets. All desktop native release jobs run this owner; qualification results
will be recorded after the exact source commit's workflow completes.

## Upstream merge assessment

Pending; no incoming upstream revision reviewed. Retain only while native
historical topology needs repair; reuse any future equivalent native owner.
Recheck no-model-call, completed-result preservation and offline boundaries.
