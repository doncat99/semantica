# Build-time dependency resource audit and OpenCV data pruning

- Date: 2026-12-29.
- Base inspected: `a41c652bb0890a8fbf12e16aad627b0887c2db95`.
- Status: implemented and verified in focused tests and an isolated controlled
  native fixture; no new published artifact or App claimed.

## Native ownership and scope

`semantica/bundle.py::prune_worker_runtime` owns embedded runtime pruning.
`build_bundle` calls it before symbol stripping, parser identity, full inventory
and signing. Extend this owner rather than introducing a post-package cleaner.
Existing callers and regressions are in `tests/test_bundle.py`; native worker
release acceptance remains the qualification owner.

The current macOS builder already disables OpenCV GUI/video and unnecessary
Torch build features. The installed OpenCV wheel still carries Haar cascade XML
data. Static review of Semantica and all Python sources in the isolated baseline
found no `CascadeClassifier`, `haarcascade` or `cv2.data` consumer, except the
OpenCV data module's directory declaration. Actual native acceptance exercises
image encoding/decoding, morphology and RapidOCR. Remove only the named cascade
XML files; preserve `cv2.data`, all other image/OCR resources and native code.

## Implementation plan

- Audit installed distributions through their RECORD metadata, confined to the
  bundle. Account for unowned files and shared ownership explicitly. Classify
  native binaries, Python, type stubs, metadata/licenses, build inputs and data;
  classification alone never authorizes deletion.
- Record file-level bytes, actual retained/removed status and pruning reasons.
  Measurements explicitly identify the runtime-prune stage, before symbol
  stripping and bytecode cleanup. Write deterministic compressed evidence as
  `dependency-size-audit.json.gz` before final bundle inventory; exclude this
  build report from document parser identity, just like the size reduction
  report. It remains protected by the complete artifact inventory.
- Keep type stubs and unproven candidates. Do not remove an unobserved module,
  change dependencies, model precision, supported devices or product versions.
- Tool-only `no-case`: unchanged product behavior/criteria, no profile writes,
  no new product API. No baseline promotion. No host pin change until an
  immutable artifact is published and qualified.

## Native validation scan optimization

The first native run was manually stopped while sampling showed the main
process in Python scanning code. The native validation owner
`validate_macos_headless_runtime` searched every image with one whole-binary
regex per forbidden symbol. Reuse its existing compiled boundary regexes, but
locate literal candidates with byte search and run regex `match` only at those
offsets. The forbidden symbol list, provider classification, `nm`/`otool`
checks, evidence and failure conditions remain unchanged.

On the same 143,139,008-byte `libtorch_cpu.dylib`, three representative absent
symbols took 1.73-1.75 seconds each with whole-binary regex and 0.015-0.082
seconds with candidate search; results matched. This is a local scan benchmark,
not a total build/acceptance speed claim. Boundary equivalence is tested across
every existing forbidden symbol and 64 prefix/suffix combinations.

## Verification and measured limits

- Red specification: four failures before resource/audit implementation and
  one before the binary-scan helper existed.
- **105 passed**: `tests/test_bundle.py`, `tests/test_macos_native_deps.py`,
  `tests/test_dependency_lock_integrity.py`, `tests/test_semantic_worker_release.py`.
- Tests cover POSIX/Windows layouts, exact cascade-only removal, idempotence,
  preserved OCR weights/XML/stubs/licenses, shared RECORD ownership without
  double-counting, unowned files, deterministic accounting, invalid metadata,
  external symlink rejection, audit exclusion from parser identity and unchanged
  native symbol boundaries.
- Controlled relocated fixture: baseline source
  `648da922e0f6982489686f6c5653249e253f5f4e`. Audit covers **19,448 files,
  137 distributions including Semantica (136 third-party)**. This cached baseline
  predates current locks; it is not the current 135-package fresh artifact.
  Future builds audit the packages actually installed from their exact locks,
  without a hardcoded package-count expectation.
- Exactly **17 cascade XML files / 9,763,649 bytes** removed. Compressed complete
  audit: **204,106 bytes**. Incremental resource reduction after that evidence
  overhead: **9,559,543 bytes (9.56 decimal MB)**. Excludes old pruning,
  source/manifest changes and installer compression; this is not a new App size.
  The fixture's cumulative pruning also applies earlier changes and must not be
  reported as this batch's incremental savings.
- Retain the baseline's 5,446,720 bytes of type stubs and all unproven candidates.
  File category names are observations, not automatic deletion authorization.
- Existing full native acceptance exited **0**, `qualificationStatus: passed`:
  DOCX, scanned PDF, image OCR, PPTX, XLSX, HTML, CSV and XML; Explorer UI;
  publication/query/reopen/model protocol checks; MPS inference with **1,144
  accelerator forward calls**; post-run exact inventory verified. A separate
  final inventory verification also passed. All synthetic writes were confined
  to the isolated fixture/home. No external paid model call or profile write.
- Evidence under the shared developer runtime:
  `runs/semantica-resource-audit/2026-12-29T10-23-18.051Z-6b534725/` contains
  compressed file audit, comparison, native acceptance, logs, sampler evidence,
  symbol benchmark and fixture scripts. The controlled copied runtime is
  disposable after reference checks. Immediate cleanup is deferred because
  `lsof` still reports the virtualization process holding the copied tree.
  The run uses temporary retention; do not remove an actively referenced tree.
- No new immutable wheel/native release, host pin, App build, compressed
  installer measurement, Linux/Windows execution or ONNX custom build in this
  batch. The prior slim-CPython fixture timeout is not promoted to passed by
  this baseline-Python fixture. Current native release qualification remains
  required for the full latest source/runtime/lock combination.
- Auto Test delta remains `no-case`, tool-only change. Primary qualification:
  native worker release acceptance. Supporting evidence: the 105-test selection
  and controlled native run above. Host change-verification was not run;
  baselines, product/data versions and profile revisions are unchanged.

## Upstream merge assessment

Keep the audit in the native bundle owner. Recheck OpenCV data consumers after
upstream merges; restore the required data if a supported feature starts using
it. Never broaden pruning to arbitrary XML, resources or stub files.
