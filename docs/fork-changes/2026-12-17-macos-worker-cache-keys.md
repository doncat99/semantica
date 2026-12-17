# macOS worker cache keys follow build inputs

- Record ID: 2026-12-17-macos-worker-cache-keys
- Date / author: 2026-12-17 / Codex
- Status: implemented-unverified
- Fork base revision: 6b2296cd95c78ac067bb9f105853d750466e64c7
- Upstream reference: fork main at the inspected base revision; no upstream change reviewed
- Related issue / PR / commits / records: [Linux ARM64 CUDA worker](2026-12-15-linux-arm64-cuda-worker.md)

## Reason and scope

The macOS scientific-wheel cache included the entire native-release workflow in
its hash. An unrelated workflow edit for Linux ARM64 CUDA therefore invalidated
the Torch/Accelerate/MPS wheel cache. The Python runtime cache had the same
over-broad workflow dependency. Existing cache records confirmed a reusable
Python runtime cache (`e5cb...`) and scientific-wheel cache (`b834...`).

The fix keys both caches only by the source/configuration inputs that determine
their contents. The existing scientific cache is restored through its exact
legacy key only when the three content-producing Git blobs still match the
verified cache's inputs; otherwise the restored directory is cleared and
rebuilt. No Torch source or product runtime behavior changes.

## Native capability assessment

- Existing owner and inspected files/symbols: `.github/workflows/semantic-worker-native.yml`, native job cache restore/build steps; `.github/scripts/build_macos_native_deps.py::main`; `.github/scripts/semantic_worker_native.py::cached_headless_macos_python_is_valid`.
- Actual callers / config / exports / tests / recent removals checked: macOS native matrix in the workflow; `.github/requirements/semantic-worker-darwin-arm64.lock`; `semantica/bundle.py`; `tests/test_semantic_worker_release.py`.
- Decision: repair existing cache owner in place.
- Evidence no second implementation is introduced: the workflow continues to use its existing Actions cache and native dependency builder; only cache identities and migration handling change.

## Approach and actual changes

- Changed files and why: narrowed the Python and scientific cache keys, added exact legacy restore keys, guarded reuse of the prior scientific cache by the unchanged build-input blob identities, and added a regression test plus this record.
- Contract / consumer / stored-data impact and migration or deletion targets: CI cache identity only; no customer data, public artifact contract, or OntoScience runtime pin changes.
- Model / network / dependency / cost impact: avoids rebuilding unchanged macOS scientific wheels after unrelated workflow edits; normal dependency changes invalidate the primary key. The prior Python runtime cache is not restored because its producer inputs changed since that cache was made.
- Planned but not implemented: hosted GitHub Actions confirmation that the legacy cache restores and the Torch build step is skipped.

## Verification and limitations

- Commands and results: `pytest -q tests/test_semantic_worker_release.py -k 'macos_cache_keys_track_artifact_inputs_not_workflow_layout or single_platform_qualification_cannot_publish'` — 2 passed. Cache IDs and the legacy scientific cache's three Git blob identities were inspected against revision `0a65dcf0fefad36325efef0755562960037e1370`.
- Checks not run and why: hosted Actions execution of this changed workflow is pending; the active release run was dispatched before this edit and continues using its original workflow revision.
- Known risks / unresolved questions: GitHub Actions cache restore/save behavior for this migration has not yet been observed in a run of the updated workflow.

## Upstream merge assessment

- Disposition: pending; retain while this fork owns the macOS native artifact workflow.
- Incoming upstream revision reviewed: not reviewed.
- Overlapping native owners / likely conflicts: `.github/workflows/semantic-worker-native.yml` cache steps.
- Conditions to retain, adapt or remove this change: retain the narrowed input-scoped keys; reassess legacy restore entries after successful hosted migration and remove one-time scientific-cache validation once the new exact key has been populated.
- Required consumer/regression checks after merge: run `tests/test_semantic_worker_release.py` and confirm a workflow-only change produces a macOS scientific cache hit.

## Dated follow-ups

### 2026-12-17 implementation

- Removed the workflow file from both macOS cache hashes.
- Added an exact restore key for the existing scientific-wheel cache. The fallback checks that the cached release receipt exists and that all three content-producing files retain the exact Git blob identities used for the verified cache; stale restored inputs are removed before rebuilding. The Python runtime cache has no legacy restore because its producer inputs changed after the old entry was created.
- Updated `tests/test_semantic_worker_release.py` to prevent restoring whole-workflow cache dependencies or losing the migration guard.
- The active App release run predates this change and cannot validate the updated workflow. A follow-up hosted Actions run is required to establish cache-hit behavior.
