# Honor configured concurrency for native LLM requests

- Record ID: 2026-12-30-llm-request-concurrency
- Date / author: 2026-12-30 / Codex
- Status: verified-in-stated-scope (source and native executor only)
- Fork base revision: 55a5b2cfae35ec2102ea07a3aa5a10f4a4d34b83
- Upstream reference: not refreshed for this focused repair

## Reason and native capability assessment

OntoScience passed parallelism 16, but its eight-core host never exceeded eight
in-flight extraction requests. Native `_extract_entities_chunked` delegates its
worker count to `semantic_extract.config.resolve_max_workers`, which capped every
workload at the local CPU count. The native request executor waits on model
services; that CPU ceiling does not describe remote service capacity.

Inspected the resolver, both native LLM chunk executors in `methods.py`, batch
consumers in NER/relation/triplet/network/event/analyzer owners, and their tests.
Repair the existing resolver and keep the existing executor. Pure `llm` methods
use request concurrency; unspecified, CPU and mixed-method execution retain the
CPU ceiling. Provider-local model execution retains its own compute scheduling.

## Approach and scope

Use the resolver's existing `methods` argument to identify pure LLM request
execution. Both LLM chunk callers explicitly pass that method. Preserve the
existing 1..32 worker bound and configuration precedence. No new pool, provider
owner, dependency, product version, persisted contract or customer-data changes.
No modification of the active task. Increased configured concurrency can
increase simultaneous paid requests; no requests are made by these tests.

## Verification and limitations

Red tests mock one/eight CPUs and request 16 workers; a barrier-based native
executor regression requires 16 simultaneous handlers and exact completion of
32 tasks. The barrier fails with the old eight-worker ceiling. Existing tests
retain CPU/mixed-method limits and fixed-window failure behavior.

Native artifact, client pin and packaged App acceptance remain pending. No
whole-repository tests are authorized for this repair.

2026-12-30: the three new regressions failed before the source repair (one/eight
CPU limits and the 16-handler rendezvous). After the repair,
`.venv/bin/python -m pytest -q tests/semantic_extract/test_regression_performance_edge_cases.py tests/test_native_fixed_chunk_execution.py`
passed all 14 tests in 0.42 seconds, including existing fixed-window, failure,
provider preservation, original-position and CPU-limit regressions. No model
requests, profile writes or active-task restarts occurred.

OntoScience Case `capability-library-prepare`, primary `journey-library`: keep;
hard gates and baseline unchanged. These focused tests are supporting evidence,
not a passing App primary or change-verification result.

## Upstream merge assessment

Keep pending upstream review: repair this native configuration policy, never
introduce a second executor. Recheck method classification, worker bounds and
both chunk executors when merging upstream.

## 2026-12-30 follow-up: host request ceiling 48, default 16

The user explicitly requested a maximum of 48 and default of 16 in OntoScience
Settings. Inspected fork revision f74bde5d: the native build request still
admitted at most 16 and the LLM resolver retained a 32-worker ceiling. Raised
the current build request bounds to 1..48 with default 16 and pure LLM resolver
ceiling to 48. CPU/mixed-method callers retain the original CPU/32 bounds.
There is no contract revision, schema migration, result invalidation or runtime
profile write. Existing accepted work remains reusable.

The 48-handler barrier regression and native build admission first failed on
the prior implementation. After repair, the native fixed-window, configuration
and native extraction test files passed 39 tests in 1.81 seconds. The pool test
ran 16 and 48 simultaneous fake request handlers with eight CPUs, completing
every input exactly once. No real models were called.

Host consumers use shared configuration bounds for Settings, config validation,
build request admission and the shared gateway transport ceiling. Locales show
1..48. Existing saved user settings are preserved; omitted configuration uses
16. Native artifact publication, exact host pin and packaged App verification
for this follow-up are pending; passing source tests are not App acceptance.
