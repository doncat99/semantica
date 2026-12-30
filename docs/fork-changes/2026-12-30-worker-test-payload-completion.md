# Complete native worker test-suite pruning

- Record ID: 2026-12-30-worker-test-payload-completion
- Date / author: 2026-12-30 / Codex
- Status: verified (macOS arm64 native worker; App not built)
- Fork base revision: e9802d58322d1002441069a6e54b0a7438379a4c, dirty main
- Upstream reference: installed pinned dependencies inspected; no upstream merge
- Related records: 2026-12-30-worker-transformers-model-closure

## Reason and scope

The prior report excluded existing test pruning from the incremental Transformers
savings. That did not mean those tests remained in the qualified candidate:
788,621 bytes were already removed from both measurement arms. However, a new
audit found a real policy gap: the owner recognized only directories called
`tests`, leaving `joblib/test`, `sniffio/_tests`, Accelerate suites, Torch
regression cases and five SciPy native test extensions. Correct that omission
in the builder, not after App assembly. The general Python wheel remains intact.

## Native capability assessment

- Canonical owner: `semantica/bundle.py::prune_worker_runtime`, invoked before
  audit serialization, stripping, sealing and qualification in `build_bundle`.
- Actual installed consumers inspected: Torch `jit/_trace.py`,
  `_dynamo/trace_rules.py`, `_inductor/lowering.py`, `utils/checkpoint.py`,
  `distributed/fsdp/_flat_param.py`; prior parser Python-call trace; SciPy
  statistical implementations; Accelerate test launcher and suite imports.
- Reuse that owner. A single `worker_test_suite_paths` policy supplies deletion
  candidates and is also used by the existing worker acceptance to reject
  residual test-only payload. No second pruning or runtime implementation.

## Approach and actual changes

- Retain existing `tests` directory pruning and add the reviewed `joblib/test`
  and `sniffio/_tests` paths, excluding `.dist-info` metadata/license trees.
  Do not infer that an unknown vendor's `test` namespace is unused: the existing
  preservation regression caught that overbroad initial candidate rule, which
  was corrected to explicit package paths.
- Explicitly prune reviewed Accelerate suites, Annotated Types test fixtures,
  Torch Dynamo/Inductor test fixtures, distributed RPC/NN/shard regression
  suites and a benchmark fuzz test. Preserve `fake_pg.py` and shared helpers.
- Remove the five reviewed SciPy test extension names across platform ABI
  suffixes; preserve all inference extensions and shared BLAS libraries.
- Retain real runtime modules with misleading names: SciPy statistical tests,
  Torch `test_operators` and shared `testing` APIs, NumPy/Pandas helpers.
  ONNX's model-checker/performance CLI scripts are tools, not regression suites.
- Self-test commands that require removed suites are not supported in this
  fixed worker artifact, just as NumPy/SciPy's removed test suites are not;
  arbitrary developer package/self-test tooling is not a worker capability.
- No product/schema/profile version changes, customer-data writes, dependency
  upgrades, App build, publication or consumer pin changes.

## Verification and limitations

- Red tests: two platform-layout instances fail before the fix.
- Primary support: `tests/test_bundle.py`; full native qualification owner:
  `.github/scripts/semantic_worker_acceptance.py`.
- Evidence root:
  `/Users/huangdon/Documents/OntoScience-od-dev-runtime/runs/semantica-test-prune/2026-12-30T14-17-40.928Z-947f738c`.
- Focused bundle regression: 70 passed; broader bundle/release/lock regression:
  111 passed in 42.77 seconds, using the candidate worker Python and external
  pinned pytest tooling.
- Same-input control: 1,133,209,598 bytes; candidate: 1,131,097,496 bytes.
  Additional reviewed test payload removed: 1,950,508 bytes. Net worker delta
  including regenerated audit/inventory metadata: 2,112,102 bytes. These are
  incremental to the earlier 788,621 bytes already removed in both arms and
  to the separately measured Transformers pruning; not an App-size claim.
- Candidate artifact:
  `sha256:0f5d76b96adca094abb7294e7ab8f5f20c684a732be036e57b18d81fd4fc28a2`.
  Relocated inventory verified; no reviewed test-suite candidates remain.
  The first qualification reached its final inventory gate but failed because
  the measurement harness had not regenerated the native audit after removing
  SciPy test extensions. The production `build_bundle` sequence already performs
  that audit before sealing. Corrected the harness, retained failure evidence,
  regenerated the audit and resealed. Full repeat qualification passed with
  matching artifact digest and `postRunInventoryVerified: true`.
- Native qualification covered eight document formats, scanned financial-table
  recognition (all 12 expected cells, four TableFormer forwards), actual MPS
  inference (1,971 accelerator forwards), Explorer assets, model/query/reopen,
  and isolated cross-process extraction recovery with zero external model calls.
  Evidence: `worker-acceptance.json`; `qualificationStatus: passed`.
- Other conversations are editing extraction code on main. Verification reused
  the prior qualified source/runtime snapshot and updated only this task's
  builder/acceptance inputs; it does not claim qualification of their live edits.
- Windows/Linux native runs and host change-verification not run on this host.
  Host Case delta: keep library preparation/summary contracts and their existing
  journey owners; only native supporting evidence changes. No baseline promotion.

## Upstream merge assessment

- Disposition: keep fork-specific worker artifact policy; no upstream revision
  reviewed. Likely overlap: bundle pruning and native acceptance imports.
- Preserve shared runtime imports when upgrading packages; re-audit candidates,
  run cross-platform layout tests and complete worker qualification. Never
  delete every module containing `test` by filename alone.

## Dated follow-ups

- 2026-12-30: user challenged test retention; confirmed measurement accounting
  was separate from an actual uncovered alternate-directory naming gap.
