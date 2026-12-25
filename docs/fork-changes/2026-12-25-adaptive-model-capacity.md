# Learn extraction capacity from model feedback

- Record ID: 2026-12-25-adaptive-model-capacity
- Date / author: 2026-12-25 / Codex
- Status: verified-in-stated-scope
- Fork base revision: `15099be6`
- Upstream reference: not inspected in this task
- Related issue / PR / commits / records: follow-up to [adaptive extraction windows](2026-12-25-adaptive-extraction-window.md)

## Reason and scope

The previous adaptive extraction change split the current window after an
oversize or truncated request, but forgot the result after the operation. A
later build could again start at the potentially overstated directory limit.
Retain capacity feedback for subsequent builds using the same project cache and
exact relay/model/extraction configuration. Keep input-context rejection and
output truncation as separate feedback signals.

## Native capability assessment

- Existing owner and inspected files/symbols: `semantica/semantic_publication_builder.py::_extract_window`, `_extract_window_context`, and `semantica/semantic_extract/cache.py::ExtractionCache` / `SqliteCacheBackend`.
- Actual callers / config / exports / tests / recent removals checked: `build_semantic_artifacts` supplies the existing persistent per-project extraction cache; the model relay carries endpoint, binding, model, context and output limits; grounding budget and cache backend tests cover those owners.
- Decision: extend the existing extraction owner and persistent cache.
- Evidence no second implementation is introduced: learning and splitting remain in `_extract_window`; observations use the existing SQLite cache and its namespace/expiry/eviction owner.

## Approach and actual changes

- Changed files and why: `semantic_publication_builder.py` stores failed and successful input-size observations, applies a learned budget to subsequent extraction batches, and keys observations by relay endpoint, binding, model, token reservations and extraction scope. Context rejection and output truncation maintain distinct bounds. `semantic_extract/cache.py` adds the bounded `model_capacity` namespace. Tests cover feedback bounds, persistence across cache reopen, and binding/extraction isolation.
- Contract / consumer / stored-data impact and migration or deletion targets: no request schema, product data or persisted business identity changes. Small cache records are stored in the existing per-project `accepted.sqlite` cache and follow its existing TTL/eviction behavior. This learning is project-local; it does not claim profile-wide knowledge across different project cache directories.
- Model / network / dependency / cost impact: the first unknown limit can still require one failed request. Once an upper bound and successful lower bound exist, subsequent batches use the learned bound and explore only a small interval. Refusals and unrelated errors do not update capacity.
- Planned but not implemented: a profile-wide capacity cache shared across projects; updating the published Semantica artifact and OntoScience pin.

## Verification and limitations

- Commands and results:
  - `pytest -q tests/test_semantic_artifact_grounding_budget.py tests/semantic_extract/test_cache_backends.py` — 60 passed.
  - `python -m py_compile semantica/semantic_publication_builder.py semantica/semantic_extract/cache.py` — passed.
  - `git diff --check` — passed.
- Checks not run and why: broader extraction and native full-build suites were not rerun; this follow-up changes the existing batch budget feedback and its cache namespace, verified by the owner and cache suites above.
- Known risks / unresolved questions: providers can change effective limits without changing the relay identity. The learner keeps a conservative bound after such changes until a successful request proves the old failure boundary stale. Other projects start with their own cache because existing host ownership isolates native caches by project.

## Upstream merge assessment

- Disposition: pending; upstream source was not inspected.
- Incoming upstream revision reviewed: not inspected.
- Overlapping native owners / likely conflicts: upstream changes to extraction batching or cache namespaces may overlap.
- Conditions to retain, adapt or remove this change: compare upstream budget semantics and cache owner before merge.
- Required consumer/regression checks after merge: rerun these focused suites and host artifact acceptance against the exact published artifact.

## Dated follow-ups

2026-12-25 / Codex: implemented and verified the relay-scoped learning path in this record's stated scope. The published artifact and OntoScience pin remain unchanged.
