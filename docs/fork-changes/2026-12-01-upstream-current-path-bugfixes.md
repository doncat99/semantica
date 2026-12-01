# Upstream Bugfixes on the OntoScience Path

- Record ID: 2026-12-01-upstream-current-path-bugfixes
- Date / author: 2026-12-01 / Codex
- Status: verified (focused tests; artifact and OntoScience integration not performed)
- Fork base revision: a60928eef9ea4ffe01e6540a9e5c07d3c9efe5b6
- Upstream reference: upstream/main at a71639c3b6456dce8fde70108970459f54cf42f7
- Related issue / PR / commits / records: upstream commits 86220757, 8432e869, 6c9378e5, 6d128323, 23fc5bb8, 592aed03, 78061fa8, 6ab8cfc0, 11dd4f17, b3efeb5f, 084a6d44, 6859d520, a71639c3, 63eabcc2, ee3bb932, f191b5a8

## Reason and scope

Review the upstream bugfix set against the actual OntoScience Semantica worker path before importing anything. Explorer import replacement, MCP file refresh, and default-model changes remain outside this bugfix pass for product-contract review. The chunk overlap and omitted-size configuration defects in upstream `6ab8cfc0` were found missing in the fork; the explicit-zero defect is exercised by the current extraction path.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/split/splitter.py::TextSplitter.__init__`; current callers are `_extract_entities_chunked`, `_extract_relations_chunked`, and `_extract_triplets_chunked` in `semantica/semantic_extract/methods.py`.
- Actual callers / config / exports / tests / recent removals checked: OntoScience's `semantic_publication_builder` invokes the native extraction methods; inspected split configuration and `tests/split/`.
- Decision: repair native owner.
- Evidence no second implementation is introduced: preserve `TextSplitter` as the only owner; distinguish omitted overlap (`None`) from explicit zero.

## Approach and actual changes

- Changed files and why: `semantica/split/splitter.py` now uses `None` to detect omitted size/overlap arguments, reads configured defaults when omitted, and preserves explicit `chunk_overlap=0`. `tests/split/test_splitter.py` covers both behaviors.
- Contract / consumer / stored-data impact and migration or deletion targets: no persisted data or protocol changes; splitting behavior changes only when callers explicitly request zero.
- Model / network / dependency / cost impact: none.
- Planned but not implemented: no other upstream bugfix was found to be both missing and on the current OntoScience path. The remaining commits are assessed below and in the follow-up.

## Verification and limitations

- Commands and results: red regression run `pytest -q tests/split/test_splitter.py -k 'explicit_zero_overlap or omitted_sizes_use_split_config'` failed on both new cases before the fix; `pytest -q tests/split/test_splitter.py tests/split/test_split_tail_chunks.py` passed (12); `pytest -q tests/test_semantic_artifact_native_extraction.py` passed (21); `pytest -q tests/test_semantic_extract_triplets.py` passed (11); `git diff --check` passed. `pytest -q tests/test_native_extraction_handoff.py tests/test_semantic_extract_triplets.py` was interrupted after 305.57 seconds with 13 passed while a subsequent slow case was still running.
- Checks not run and why: the full package suite and native artifact acceptance were not run; no fixed artifact or OntoScience pin was built.
- Known risks / unresolved questions: the changed constructor defaults affect callers that inspect the signature or pass `None`; runtime coverage validates omitted-argument config behavior and explicit zero. Source fix is not yet present in a pinned OntoScience artifact.

## Upstream merge assessment

- Disposition: adapt the explicit-zero behavior from `6ab8cfc0`; do not merge upstream files wholesale.
- Incoming upstream revision reviewed: a71639c3b6456dce8fde70108970459f54cf42f7.
- Overlapping native owners / likely conflicts: fork's extraction, receipts, context, persistence, and worker architecture differs substantially from upstream.
- Required consumer/regression checks after merge: focused split regression and native extraction tests; package-level suite before artifact qualification.

## Dated follow-ups

### 2026-12-01: commit applicability review

- `6ab8cfc0`: adapt. `TextSplitter.__init__` used `chunk_overlap or configured_default`, losing explicit zero; native extraction callers can compute zero for small chunk limits.
- `084a6d44`: drop from this pass. OntoScience's `_ProjectModelProvider.generate()` stores usage from the raw relay response on the durable `ModelReceipt` before structured/typed parsing; the upstream provenance wrapper is not the current worker owner.
- `6d128323`: drop from this pass. RDF store read-back and literal fidelity are not used by the current worker storage path; fork Oxigraph code also has independent publication semantics.
- `86220757`, `8432e869`, `6c9378e5`, `23fc5bb8`, `592aed03`, `78061fa8`, `11dd4f17`, `b3efeb5f`, `6859d520`, `a71639c3`: no current OntoScience worker caller was found for these generic graph-store, reasoning, integration, context, package-export, deduplication, MCP reasoning, or normalization surfaces. Reassess if a current consumer is added.
- `01664d7b`, `fe41a320`, `67041995`, `fe339593`, `d57e97f8`: defer default model behavior to upgrade/product review; OntoScience supplies the admitted model through its relay contract.
- `3ebdb951`, `1e14db0a`: defer Explorer import replacement and MCP graph refresh as behavior/product-contract changes.
- Dependency/security commits `63eabcc2`, `ee3bb932`, `f191b5a8`, and related lockfile commits: excluded from this source-behavior repair; dependency/advisory applicability must be handled as a separate dependency/security change against the exact packaged runtime inventory.
