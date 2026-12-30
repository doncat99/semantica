# Prune Transformers model modules outside the native worker closure

- Record ID: 2026-12-30-worker-transformers-model-closure
- Date / author: 2026-12-30 / Codex
- Status: verified-in-stated-scope
- Fork base revision: e9802d58322d1002441069a6e54b0a7438379a4c
- Upstream reference: not inspected; this is a fork worker-artifact optimization
- Related issue / PR / commits / records: local call-closure audit, pending commit

## Reason and scope

The measured installed Transformers 5.25.0 package includes 565 model
directories. The fixed native worker uses Heron's RT-DETR V2 layout model,
RapidOCR and TableFormer, not arbitrary Hugging Face models. The earlier
eight-format overlay experiment identified 561 removable directories; it did
not qualify the whole worker or complex tables. This change adds canonical
build pruning and expands the existing acceptance owner before qualification.

## Native capability assessment

- Existing owner: `semantica/bundle.py::prune_worker_runtime`, called by
  `build_bundle` before dependency audit serialization, symbol stripping and
  `seal_bundle_inventory`.
- Consumers inspected: `semantic_worker.py::_dispatch`, strict
  `DocumentProcessingProfile`, `source.parse_source`, `DocumentParser`,
  `DoclingParser`, and `semantic_worker_acceptance.py`. The worker contract does
  not expose arbitrary Hugging Face model selection. The general library's
  `HuggingFaceProvider` remains supported by the full unpruned Python wheel.
- Decision: extend the existing native artifact owner, with no runtime adapter
  or alternate parser. Keep shared Transformers infrastructure plus `auto`,
  `rt_detr`, `rt_detr_v2`, and `encoder_decoder` for lazy imports.

## Approach and actual changes

- `bundle.py`: validate installed Transformers metadata/version, offline layout
  architecture/backbone and retained modules before any deletion. Remove only
  model subdirectories outside the closure. Preserve any directory with its own
  LICENSE/COPYING/NOTICE. Reuse existing per-file removal accounting.
- `tests/test_bundle.py`: POSIX/Windows layouts, preserved bytes, idempotence,
  attribution, and invalid input atomicity.
- `.github/scripts/semantic_worker_acceptance.py`: add a scanned financial table
  and require structured cells plus actual TableFormer forward calls.
- No dependency/product/schema/profile version change, no customer-data writes,
  no model download or paid model calls. No App build or consumer pin change.
- Torch and SciPy are retained; neither absence from a trace nor unused-looking
  directory names authorize further deletion.

## Verification and limitations

- Bundle unit tests: 68 passed, including all nine new test instances. The red
  specification originally produced eight failures and one existing rejection.
- Bundle/release/lock selection: 109 passed with the worker's Python and the
  pinned pytest tool installed outside the worker. The first system-Python run
  was 108 passed / one failure because that interpreter lacks `sqlite-vec`;
  no product assertion was removed to accommodate it.
- Raw evidence:
  `/Users/huangdon/Documents/OntoScience-od-dev-runtime/runs/semantica-transformers-prune/2026-12-30T13-59-31.637Z-058be71c`.
- Same-input control disables only the new Transformers rule; both arms apply
  existing generic pruning. Transformers: 54,318,638 -> 8,952,294 bytes, removing
  561 directories / 45,366,344 bytes. Including inventory/report size changes,
  worker: 1,179,068,934 -> 1,133,207,536 bytes, net 45,861,398 bytes. The
  unrelated 788,621 bytes removed by existing generic rules are excluded.
  These are logical file bytes, not compressed download size or APFS allocation.
- Verification assembly uses cached qualified CPython/native/model inputs and
  a fresh snapshot-source wheel, including freshly built Explorer assets. It
  is not a fresh native-library compilation or an App build. The initial
  assembly omitted the Explorer prerequisite; acceptance rejected it. The
  prerequisite was completed without relaxing that gate.
- Full candidate worker qualification: passed on macOS arm64/MPS. The native
  acceptance exercised DOCX, scanned PDF/PNG, PPTX, XLSX, HTML, CSV and XML;
  a financial scan produced twelve structured cells and four TableFormer
  forward calls. Parser origin/length and table-cell evidence matched the
  unpruned baseline (not a complete document-JSON equivalence proof).
  The run observed 1,971 accelerator forward calls. Explorer, worker protocol,
  model/query/reopen, pending-publication rejection, fixed 4096-character
  windows, cross-process interruption/reuse, and post-run inventory checks
  passed. External paid model calls: zero. Detailed receipts are
  `worker-acceptance.json`, `worker-python-regressions.log`, `measurement.json`.
- Exact candidate artifact digest:
  `sha256:bd907444bc6262c25d826600e3b3a9e9f3eb58ab006e5fb1f48447d74f5e9925`.
- Linux/Windows native execution: not run on this macOS host. Synthetic
  path-layout tests do not constitute those platform qualifications.
- This optimizes the fixed native worker artifact, not the general Python
  installation or every optional Semantica extra.
- Host Case delta: keep `capability-library-prepare` (`journey-library`) and
  `capability-knowledge-summary` (`journey-knowledge-summary`); their native
  worker supporting evidence is strengthened. No product contract or Case
  pass criteria changed. Native qualification is owned by
  `semantic_worker_acceptance.py`; host `change-verification` is not run because
  this task changes the external builder only and does not update the App pin.
  No host journey baseline promotion is claimed.

## Upstream merge assessment

- Disposition: keep as fork artifact policy, pending upstream review.
- Incoming upstream revision: not reviewed.
- Conflicts likely in `prune_worker_runtime` and worker acceptance.
- Re-audit whenever Transformers, Docling or layout models change. Unsupported
  versions/configurations must stop construction before mutation, never reuse
  this closure silently. Re-run parser, table and worker recovery qualification.

## Dated follow-ups

- 2026-12-30: user authorized implementation in the canonical `main` worktree;
  pre-existing unrelated edits are preserved. Verification products remain in
  the classified developer runtime, not the source tree.
