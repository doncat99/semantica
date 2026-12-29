# Refresh ONNX Runtime release locks

- Record ID: 2026-12-29-onnxruntime-refresh
- Date / author: 2026-12-29 / Codex
- Status: verified-in-stated-scope
- Fork base revision: e9bdb7ee
- Upstream reference: semantica-agi/semantica e9645391bb4c69b77ea5b841aa5653ffa0835572
- Related history: 627be3ccbf7c5d01dde49599030b67d7d41f4803

## Reason and scope

The macOS worker lock retained ONNX Runtime 1.23.2. The user explicitly
requested an upgrade to the latest stable release. Official GitHub and PyPI
metadata inspected on 2026-12-29 report 1.32.0 for CPU/CUDA packages; the
separately published DirectML package remains at 1.24.4.

The historical macOS downgrade from 1.30.0 to 1.23.2 was introduced by
627be3cc during a platform-aware lock refresh. That commit does not document
the reason. Current upstream declares >=1.20.1, locks 1.30.0 in uv.lock,
and pins 1.29.0 in requirements-ci.txt; it does not require our macOS pin.

The old macOS resolver command reproduces a platform mismatch: without an
explicit deployment target uv resolves for macOS 13, excluding the official
1.32.0 macOS 14 wheels. The native NumPy wheel and macOS dependency builder
already target macOS 14. Aligning resolution to that existing target succeeds;
this establishes the current resolver failure, not an undocumented historical
operator's intent.

## Native capability assessment

- Native dependency owners: pyproject.toml, uv.lock and the seven platform/profile
  locks under .github/requirements.
- Consumers: .github/scripts/semantic_worker_release.py::build_bundle and
  semantica/parse/docling_parser.py::DoclingParser through Docling/RapidOCR.
- Existing acceptance: tests/test_semantic_worker_release.py,
  tests/test_bundle.py and .github/scripts/semantic_worker_acceptance.py.
- Decision: refresh the existing dependency owners. No new inference engine,
  adapter or build implementation is introduced.

## Approach and actual changes

- Raise CPU/CUDA dependency floors to 1.32.0 and DirectML to 1.24.4.
- Refresh the existing release and universal locks using their native resolvers.
- Document MACOSX_DEPLOYMENT_TARGET=14.0 in the macOS lock header and requirements
  guide. The macOS lock drops now-unneeded coloredlogs and humanfriendly.
- Use CI's uv 0.13.7 for the universal lock to avoid unrelated marker rewrites.
- The Linux ARM64 CUDA lock already has 1.32.0, and the DirectML lock already
  has its latest release 1.24.4, so both remain unchanged after resolution.
- Retain each platform's existing acceleration profile.
- No product version, schema, model bytes or customer profile changes.
- This dependency-only change has no new Auto Test Case; existing native worker
  acceptance remains the product evidence owner.

## Verification and limitations

- Existing owner regressions: `.venv/bin/python -m pytest -q
  tests/test_semantic_worker_release.py tests/test_bundle.py
  tests/test_macos_native_deps.py`: 97 passed.
- `uv tool run --from uv==0.13.7 uv lock --check`: passed (463 packages).
- All seven platform/profile locks resolved with their existing pinned
  dependencies; only targeted ONNX updates and obsolete dependency removal.
- macOS offline qualification compared unchanged detection, classification and
  recognition ONNX models across two shapes/batches each, using ORT_ENABLE_ALL.
  Detection/classification matched exactly; recognition maximum absolute
  difference was 3.248453140258789e-06 (rtol=1e-4, atol=1e-5).
- RapidOCR end-to-end recognition passed on upright and 180-degree Chinese
  images and returned identical text on both runtimes. Socket connections were
  denied. Candidate NumPy/flatbuffers/packaging/protobuf match the macOS lock.
- Existing baseline payload was read-only; candidate ONNX Runtime was installed
  in a separate virtual environment inheriting its other dependencies.
- Raw evidence: OntoScience-od-dev-runtime/runs/semantica-onnx-slim/
  2026-12-29T11-22-43.758Z-828c189f/{ort-1.23.2,ort-1.32.0}/report.json
  and verify_ort_upgrade.py. This is focused OCR qualification, not a complete
  freshly assembled native artifact acceptance.
- Cross-platform resolution does not establish execution on Windows/Linux or
  GPU hardware. Those hardware qualification jobs have not run in this change.
- `git diff --check`: passed.
- Publishing a qualified native artifact and updating the host pin are separate
  steps; source lock edits alone do not update an installed App.

## Upstream merge assessment

- Disposition: keep the platform locks and native release owner; adapt dependency
  floors if a later upstream refresh overlaps this change.
- Reviewed upstream e9645391bb4c69b77ea5b841aa5653ffa0835572 dependency files only.
- Re-run lock resolution and native OCR/acceleration acceptance after merging.
