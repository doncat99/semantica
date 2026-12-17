# Linux ARM64 CUDA semantic worker

- Record ID: 2026-12-15-linux-arm64-cuda-worker
- Date / author: 2026-12-15 / Codex
- Status: verified local ARM64 bundle; target GPU qualification pending
- Fork base revision: 0a65dcf0fefad36325efef0755562960037e1370
- Upstream reference: fork main at the inspected base revision
- Related issue / PR / commits / records: pending

## Reason and scope

Prepare a relocatable Linux ARM64 CUDA worker for Spark-class ARM64 GPU nodes
without requiring access to the target host during artifact construction. Add
an independently resolved CUDA dependency lock and reuse the existing native
worker release/bundle assembly, pinned CPython input, and model inventory.
This does not establish GPU inference on a physical Spark host or publish a
release artifact.

## Native capability assessment

- Existing owner and inspected files/symbols: `.github/scripts/semantic_worker_release.py::release_matrix` and `build_bundle`; `.github/scripts/semantic_worker_native.py::prepare`; `semantica/bundle.py::build_bundle` and `validate_acceleration_profile`.
- Actual callers / config / exports / tests / recent removals checked: `.github/workflows/semantic-worker-native.yml`; `.github/semantic-worker-release.json`; `.github/requirements/semantic-worker-native.json`; `tests/test_semantic_worker_release.py`; `tests/test_semantic_worker_native_download.py`; `tests/test_bundle.py`.
- Decision: extend the existing native worker release and bundle owner.
- Evidence no second implementation is introduced: the ARM64 target is added to the existing target/profile matrix, lock selection, Python preparation and bundle command. The same locked models and bundle assembler are used.

## Approach and actual changes

- Changed files and why: release target configuration, hosted ARM runner selection, pinned ARM64 CPython input, target command choices, an independent ARM64 CUDA lock, regression tests and this record.
- Contract / consumer / stored-data impact and migration or deletion targets: adds the `linux-arm64` native artifact target. No OntoScience pin, persisted contract or customer data is modified.
- Model / network / dependency / cost impact: adds an independent ARM64 `semantic-worker-cuda` lock and builds the same pinned model payload; dependency installation and model download occur during native bundle construction.
- Implemented: standalone lock generation, full Linux ARM64 bundle construction, archive export and relocated offline installed-artifact acceptance.

## Verification and limitations

- Commands and results: the focused release/native-download/bundle suite passes 84 tests. The canonical bundle command generated artifact `sha256:22e85c5fbcae77ecd5f8d2a16ceb8956463b224c9567a5199708360a1e468b1e` with 39,710 inventoried files. The exported archive passes existing installed-artifact acceptance after extraction into a fresh ARM64 Debian container with networking disabled. `git diff --check` passes.
- Checks not run and why: physical Spark GPU inference requires the target hardware and driver.
- Known risks / unresolved questions: build-host qualification does not prove the target Spark GPU driver/runtime compatibility or physical-device inference.

## Upstream merge assessment

- Disposition: pending; fork-specific release target support should remain only while the host has a supported ARM64 CUDA worker use case.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: release target matrix and packaging configuration.
- Conditions to retain, adapt or remove this change: retain if the ARM64 CUDA lock resolves, bundle relocates, and installed artifact acceptance passes.

## Dated follow-ups

### 2026-12-15 ARM64 lock and bundle construction

- Generated the lock inside an `aarch64` Linux container with pinned `uv 0.10.10`, Python 3.12 resolution, `--python-platform aarch64-manylinux_2_34`, `--torch-backend cu130`, and `--only-binary :all:`. The final resolution uses no x64 constraint. A regression verifies the independent generation command.
- The explicit manylinux baseline is required for ARM64 ONNX Runtime GPU wheels. The construction host uses glibc 2.36. Minimum supported glibc is constrained to 2.34 by resolution, while runtime acceptance is performed on 2.36.
- Selected packages include Torch `2.14.1+cu130`, torchvision `0.29.1+cu130`, ONNX Runtime GPU `1.32.0`, and the existing hash-pinned Docling fork wheels.
- Used the existing release `wheel`, native input `prepare`, model inventory verification, and release `bundle` commands. The unchanged Semantica library payload matches the inspected base revision. The release recipe/configuration/lock changes remain local and uncommitted. The artifact records the base commit and exact wheel digest, with the dirty recipe inputs preserved alongside local evidence.
- Reused all nine existing locked model files after hash verification. No paid model calls are part of construction.
- Linux Python extraction exposed case-sensitive terminfo symlink collisions on a macOS bind mount. Native input extraction and bundle assembly were moved to the container's Linux filesystem. The complete payload was preserved and exported as a tar archive.
- Local evidence directory is `OntoScience-od-release/semantica-linux-arm64-cuda-20261215`, a sibling of the host checkout. It contains the lock, wheel, source patch/input digests, manifest, package inventory, focused test report, archive and checksums. Raw evidence remains outside Git.
- Archive `semantica-linux-arm64-cuda-22e85c5fbcae-local.tar.gz` has SHA-256 `212499d28825f1c723aa0f31682ce319cd1de7a9f909da616551d8b713e4e1bc`. Its manifest has SHA-256 `811602b9c32dd194cff0f53d2a0feef44bb93abb3a60adf3a1032aab22ae1dc5`.
- The independently released Office capability has no approved ARM64 input. The core worker retains its existing explicit `office-runtime-unavailable` behavior for legacy Office formats, and requesting optional ARM64 Office input fails before downloads.
- OntoScience acceptance disposition is `no-case` for this external build-target/tooling change. Its product source and runtime pins are untouched. The primary owners are the existing Semantica release/native-download/bundle tests and installed artifact acceptance. No product baseline changes apply.

### 2026-12-15 relocated installed-artifact acceptance completed

- Build environment is ARM64 `python:3.12-slim-bookworm`, immutable image digest `sha256:34386ef0cb081344d7ec1c103ba398e6e9f64e9ab3a1509accc92a4e24a07258`. The payload uses the independently pinned CPython 3.12.11 distribution.
- A fresh ARM64 `debian:bookworm-slim` container, image digest `sha256:7c7b2c966bc9ee8cedfeef67e0e279108992c77681fa595db4a9d65c06ccc587`, received the archive and the two existing acceptance scripts. It had no host source checkout, installed system Python, dependency cache or network access.
- Extracted the archive into `/opt/semantica`, then ran its own interpreter with `-I -B /validation/semantic_worker_acceptance.py /opt/semantica /evidence/linux-arm64-cuda-acceptance.json`, `DOCLING_DEVICE=cpu`, `ORT_DISABLE_TELEMETRY=1`, and `PYTHONDONTWRITEBYTECODE=1`. Process exit status is zero.
- Real parsing passed for DOCX, scanned PDF, PNG, PPTX, XLSX, HTML, CSV and XML, including Chinese OCR using bundled models. Explorer UI/API checks, fresh build/query workers, keyword/semantic queries, source ranges, seven interleaved streams and native store close/reopen passed. Model API behavior used the harness's loopback-only deterministic server. External model calls were impossible in the network-disabled container.
- The report confirms 34,443 parser dependency files, parser dependency closure and unchanged full bundle inventory after execution. CUDA Torch and ONNX CUDA provider checks passed. Execution used CPU, with `gpuInferenceValidated: false`, and establishes no physical Spark GPU qualification.
- Archive size is 4,149,616,073 bytes, approximately 3.9 GiB compressed. The unpacked payload is approximately 6.9 GiB.
- Supporting evidence includes `focused-tests.log`, `focused-tests.xml`, `linux-arm64-cuda-acceptance.json`, its log, `linux-arm64-cuda-manifest.json`, `linux-arm64-cuda-release.json`, `source-inputs.sha256`, and `SHA256SUMS` in the local evidence directory.
- The native inventory, offline execution and focused regression gates passed. OntoScience `change-verification` and product Case runs were not started because the host checkout has no changes and no runtime pin adoption. Product baseline decision is unchanged. CI hosted-runner execution and physical GPU compatibility remain unverified.

### 2026-12-15 default Actions release integration

- Inspected OntoScience `engineering/scripts/prepare-semantica-release.ts::prepareSemanticaRelease`. The normal `make release` path dispatches this workflow with `qualification_target=all` and `gpu_profiles=false` when the selected fork revision has no published release. The initial ARM64 addition was gated behind `include_gpu`, so that dispatch still selected only three CPU bundles.
- Added an explicit default acceleration to each target in the existing release configuration. The canonical matrix now selects Darwin ARM64 CPU, Linux x64 CPU, Windows x64 CPU and Linux ARM64 CUDA by default. Optional x64 CUDA and DirectML selection still produces seven total variants. ARM64-only qualification selects CUDA on `ubuntu-24.04-arm` with either value of the optional GPU input.
- Updated the workflow input description. The existing native job performs the ARM64 bundle construction, relocation acceptance, archive and manifest creation, artifact upload and release publication. The published ARM64 archive is named `semantica-linux-arm64-cuda-<commit12>.tar.gz` with matching `linux-arm64-cuda-manifest.json` and `linux-arm64-cuda-acceptance.json`.
- Added the default-four and ARM64-without-opt-in regressions first. They reproduced the missing default artifact. After the owner fix, the existing release/native-download/bundle suite passes 85 tests. Matrix CLI checks cover the default four, ARM64-only selection and all seven variants.
- OntoScience App packaging continues to select its existing desktop platform artifact. The new worker artifact is published alongside those platform artifacts for execution-node use. No host runtime pin, product/package version, persisted contract or customer data was changed. This build-tooling change remains `no-case`, with the native regression suite as its primary verification owner and no baseline adjustment.
- Changes remain local and uncommitted. GitHub Actions execution, remote publication and physical Spark GPU inference remain pending.

### 2026-12-17 macOS cache-key follow-up

- Added [macOS worker cache key record](2026-12-17-macos-worker-cache-keys.md). The existing workflow hashed its complete YAML file into both macOS cache keys, so the unrelated ARM64 CUDA workflow edit invalidated the scientific-wheel cache. The cache keys now follow their content-producing files and include guarded exact legacy restores.
- Focused regression evidence: `tests/test_semantic_worker_release.py` cache-key tests pass. Hosted validation of the updated workflow remains pending because the active App release run was dispatched before this correction.
