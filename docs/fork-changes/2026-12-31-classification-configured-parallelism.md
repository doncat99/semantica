# Classification uses configured build parallelism

- Status: implemented; verified in focused scope below.
- Inspected fork: `8e40dc0545fa2ec213150c01cc24ed18d7b60b77`.
- Local upstream reference: `e9645391`; it has no publication-builder classification stage.

## Reason and native assessment

The fork's `semantic_publication_builder._classify_source` ran independent
classification batches serially. Its build caller already receives the host's
`request.parallelism` setting. Reuse `_native_parallel_map`, which delegates
bounded scheduling and worker-context propagation to `ParallelismManager`.
No second executor, classification algorithm or configuration is introduced.

## Implementation

The build passes `request.parallelism` to classification. Each task retains its
own operation references and bindings; the coordinator reduces them in plan
order. Completed-count reporting is serialized, including out-of-order finishes.
Native classification persistence and the thread-safe accepted-result cache
remain the only result owners. Permanent failure stops further dispatch, drains
admitted work and preserves its original error. Cancellation stops dispatch and
cannot mark an incomplete source complete.

No product/schema/profile version, classification recipe, model prompt, binding
identity, dependency or customer data is changed. Completed paid batches remain
reusable when concurrency changes. Multiple sources remain sequential; batches
within each source use the configured pool, so their limits do not multiply.

## Verification

Before implementation the configured-parallelism regression failed for the
missing parameter. Focused classification tests cover bounded actual overlap,
worker authorization propagation, exact evidence coverage, monotonic progress,
cancellation, failure followed by store/cache close and reopen, paid-result
reuse and warm completion without quote hydration. No network/model calls.

35 classification/context tests passed before adding the 48-worker case.
The actual model-build fixture through native publication also passed (remote
transport mocked; real production stages and durable owners). Final focused
results are recorded in the host's classification progress evidence document.
Final selection: 36 passed, 13 deselected, including actual peak 48 workers.
The model-build fixture also asserts the build forwards its configured 16
workers to classification, rather than silently taking the helper's default.

A wider adjacent selection exposed two existing incompatible assertions: a
removed whole-prompt budget rejection and a removed dynamic-plan contextBudget
field. Neither is changed here; wider-suite success is not claimed. No full
suite, native artifact build, packaged acceptance or paid run was performed.

## Upstream merge assessment

Keep this scheduling repair while this fork stage exists. On an upstream merge,
inspect any incoming classification owner and reuse it if equivalent. Re-run
concurrency, cancellation, durable reuse and model-build regressions.
