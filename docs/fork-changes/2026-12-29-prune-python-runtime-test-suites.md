# Prune Python Runtime Test Suites

- Record ID: 2026-12-29-prune-python-runtime-test-suites
- Date / author: 2026-12-29 / Codex
- Status: verified-in-stated-scope
- Fork base revision: bc8df69a Complete durable extraction recovery
- Upstream reference: not inspected
- Related issue / PR / commits / records: pending

## Reason and scope

Python worker bundles currently retain dependency `tests/` directories on
non-macOS targets. Remove those test-only suites before the immutable file
inventory is generated, while retaining runtime helpers such as
`torch.testing` and `scipy._lib._testutils`.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/bundle.py::prune_worker_runtime`; caller `build_bundle`; regression owner `tests/test_bundle.py::test_worker_runtime_pruning_preserves_inference_and_metadata`.
- Actual callers / config / exports / tests / recent removals checked: bundle assembly invokes the prune only inside its Darwin branch; the existing helper already removes selected NumPy, SciPy, pandas, scikit-learn test suites.
- Decision: repair native owner.
- Evidence no second implementation is introduced: extend the existing bundle pruning owner and preserve the current inventory verifier.

## Approach and actual changes

- Changed files and why: `semantica/bundle.py` expands the existing prune owner to every dependency `tests/` directory and runs it before inventory generation on all targets; `tests/test_bundle.py` covers dependency suites, idempotence, and retained runtime helpers.
- Contract / consumer / stored-data impact and migration or deletion targets: generated dependency test suites only, before manifest creation; runtime contract and customer data are unchanged.
- Model / network / dependency / cost impact: none expected.
- Planned but not implemented: full per-target bundle generation and relocated worker acceptance.

## Verification and limitations

- Commands and results (include scope and evidence paths): `pytest -q tests/test_bundle.py` — 45 passed; `git diff --check` passed.
- Checks not run and why: did not generate full target bundles or run relocated worker acceptance; this checkout change is not yet in a published artifact.
- Known risks / unresolved questions: broad removal of exact `tests/` directories is covered by focused pruning tests; full worker import/operation validation remains necessary in target artifacts.

## Upstream merge assessment

- Disposition: pending; the change extends the existing fork owner and must be re-evaluated against upstream before a future upstream sync.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: upstream inspection not performed.
- Conditions to retain, adapt or remove this change: retain only if upstream has no conflicting worker-bundle pruning owner; otherwise adapt to that owner.
- Required consumer/regression checks after merge: `pytest -q tests/test_bundle.py`, target bundle generation, relocated worker acceptance, and inventory verification.

## Dated follow-ups

2026-12-29: implemented and ran the focused bundle test file. Full target bundle and
relocated acceptance remain outstanding before publishing the modified runtime.
