# Select only the native worker's consumed Docling features

- Record ID: 2026-12-30-worker-extras-scope
- Date / author: 2026-12-30 / Codex
- Status: verified for isolated macOS ARM64 worker; not released
- Fork base revision: 55a5b2cfae35ec2102ea07a3aa5a10f4a4d34b83
- Upstream reference: current pinned Docling 2.149.0+ontoscience.2 wheel METADATA; no upstream merge
- Related records: 2026-12-29-third-party-dependency-pruning.md

## Reason and scope

The docling meta distribution re-enables docling-slim[standard], adding VLM template extraction, a second chunking implementation and email readers outside the worker's admitted formats. Explorer uvicorn[standard] also installs reload-only watchfiles. Read-only audit measured 17,276,453 candidate regular-file bytes in the existing macOS fixture, not compressed App savings. User approved narrowing declarations and all seven worker locks, with isolated worker qualification and no App build.

## Native capability assessment

- Native dependency/build owner: pyproject.toml optional-dependencies, semantica/bundle.py::build_bundle (installs complete locks with --no-deps).
- Consumers: DocumentParser/DoclingParser use DocumentConverter for admitted PDF/Office/HTML/XML/CSV/images; no DocumentExtractor or Docling HybridChunker caller found in semantica. Native structural/fixed-window splitting remains the owner.
- Explorer is required by the App. ontology.py alignment suggestions call TfidfVectorizer. Default Uvicorn uses httptools/uvloop and does not enable reload.
- Preserve convert-core (including rtree reading order and PDF backend), local model, table, formula, OCR, Office/web functionality and existing accelerators. Reuse existing owners; no replacement parser or splitter.

## Approach and actual changes

Implemented: make parse-docling the single exact wheel/features declaration, reuse it from semantic-worker-common, remove the docling meta requirement, and replace Uvicorn standard with explicit existing HTTP/loop accelerators. Regenerate the seven worker locks without upgrading retained pins; update universal lock and artifact acceptance's selected-distribution checks. Add regression against accidental standard/meta/reload dependency reintroduction. No package/product/schema/profile version increment; no customer-data migration or paid-result invalidation.

## Verification and limitations

Red specifications failed before the fix (11 dependency/profile checks and the parser-closure regression). The five affected regression files pass: 142 tests. All seven locks remove exactly the same 16 distributions without adding packages or upgrading retained pins. Native worker locks use uv 0.10.10. The universal lock was regenerated and checked with universal CI's distinct uv 0.13.7 pin; revision 5 is preserved, retained package versions/sources are unchanged, and exactly the same 16 distributions disappear. An intermediate older-resolver serialization was discarded. Installed macOS metadata closure matches all 117 locked third-party distributions, with no orphan, missing, incompatible or unexpected package. Relocated full native qualification passed. Existing unrelated dirty dependency/ONNX audit drafts remain outside this change. Raw evidence is kept in the classified semantica-extras-prune runtime run. App artifact pin, full App build, Linux/Windows execution and product acceptance are not included.

Auto Test: no-case delta (dependency-only change, intended behavior unchanged); existing capability-library-prepare / journey-library and packaged startup cases keep their criteria. Fork native release acceptance is supporting evidence, not App acceptance. No baseline promotion.

## Upstream merge assessment

- Disposition: keep for the current admitted worker scope; not an upstream merge.
- Preserve the narrower feature boundary while those operations remain unexposed; review new upstream eager imports/extras and rerun full native qualification. Do not restore a second implementation or silently drop admitted formats.

## 2026-12-30 implementation and measurement update

- `parse-docling` now owns the six explicit converter features; all three worker profiles delegate to it through `semantic-worker-common`. Removed the metadata-only `docling` distribution, not the `docling` import modules. `parser_dependency_files` starts at `docling-slim` so parser sealing still tracks the actual owner.
- Explorer declares existing `httptools` and platform-gated `uvloop` directly and no longer selects reload-only `watchfiles`. Retained sklearn TF-IDF and native event-loop/HTTP imports and execution are qualified.
- Seven native locks, `uv.lock`, the all/dev CI lock, two Explorer CI locks, selected-package acceptance, release instructions and three existing regression owners are aligned. The CI all/dev lock also had an existing ONNX Runtime 1.29.0 constraint incompatible with the already-current >=1.32.0 declaration; it is reconciled to 1.32.0. This does not change the native worker's already-installed 1.32.0 runtime. No other retained CI pins change. Open-ontologies lock freshness remains unchanged/passing.
- Regression: 145 passing tests across `test_dependency_lock_integrity.py`, `test_bundle.py`, `test_semantic_worker_release.py`, `test_semantic_worker_imports.py` and `test_pdf_reader_ownership.py`. The added three CI-lock specifications failed before regeneration. Universal and all four CI resolution freshness checks pass; `git diff --check` passes.
- Initial same-source measurement: 1,131,077,822 -> 1,113,542,419 regular-file bytes; net 17,535,403 bytes (17.54 decimal MB). Package payload removal is 17,289,758 bytes; the remaining net difference includes manifest/audit/metadata changes. These are unpacked worker bytes, not compressed App/installer savings, and must not be added to historical measurements from other baselines.
- Control and candidate use identical qualified native wheels and all nine identical model files. Production assembly starts from a fresh environment and installs the exact native lock with `--no-deps`. Isolated qualification instead uninstalled precisely the 16-package lock delta from a private clone to preserve custom native inputs; it is not a repair of a user installation.
- Initial relocated native acceptance passed: Chinese PDF/image OCR; DOCX/PPTX/XLSX/HTML/CSV/XML; actual financial-table TableFormer inference (4 forward calls); 1,971 MPS forward calls; native formula API; Explorer; fresh build/query worker lifecycle; loopback model receipts; four crash/restart scenarios; original receipt reuse and fixed-window recovery; post-run complete inventory verification. Legacy DOC/WPD correctly report the existing Office-runtime-unavailable capability state in this worker fixture; full LibreOffice conversion is not qualified here.
- During validation another conversation committed `f74bde5d6eff2386194dceb49c6b8a22b6aeb6c2` (LLM request concurrency) on main. Both isolated source arms were refreshed with its two production files without altering that commit. Final same-baseline measurement and native acceptance passed against that source. Original receipts remain preserved separately.
- Evidence run: `semantica-extras-prune/2026-12-30T16-01-01.509Z-42d5110e` under the host's classified developer runtime. Receipts: `measurement.json`, `worker-acceptance.json`, `installed-closure.json`, `lock-deltas.json`, `ci-lock-deltas.json`, `ci-freshness.json`, `regression-final.log`, `parallel-source-refresh.json`. Raw reports are local evidence, not repository inputs.
- Linux/Windows execute only in their native CI and have not been run locally. No App packaging, external-model calls, publishing, host pin update, version/schema/profile change or customer data write. Auto Test delta remains `no-case`; primary product owners and hard gates keep their criteria, no baseline promotion; host `change-verification` and packaged product acceptance are not run in this fork-only task.

The final matched-source refresh measured 1,131,078,192 -> 1,113,542,802 regular-file bytes, net 17,535,390 bytes (17.54 decimal MB, 1.55%). The 13-byte difference from the initial measurement is generated metadata/inventory overhead; the removed-file payload stays exactly 17,289,758 bytes. This is the final comparison baseline.

Final receipt verification: full native acceptance passed again on `f74bde5d6eff2386194dceb49c6b8a22b6aeb6c2` plus this dependency patch, with artifact `sha256:dca849d6c7a5d183006f239ee6e290c07c4a2cf07c8eb55f8cc7d2898ebfd458`; receipt and final measured artifact agree. The installed 117-package closure, retained TF-IDF computation and Uvicorn accelerator checks also pass after refresh. Further uncommitted edits by other conversations are outside this frozen qualification snapshot and were preserved.
