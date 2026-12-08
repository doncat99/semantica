# Remove device and inode dependencies from Semantica file state

- Date 2026-12-08
- Status verified in the focused scope
- Inspected fork revision `320e0e626253419765bf99bbedb0d6781302d5be`
- Upstream merge assessment pending. Existing fork owners are repaired in place.

## Reason and native ownership

The Windows native release run 47995025056 failed in
`semantic_document_reader._read_installed_document_reader` while comparing path
stat with handle fstat. CPython 3.12.11 exposes creation time as Windows path
ctime and change time as handle ctime. The generic parsed-source exception
wrapped that failure as an identity or representation revision error.

The approved scope removes device and inode reads in Semantica's document
reader, Explorer search index and ContextGraph cache. Callers inspected include
`semantic_source_artifact._load_parsed_source`, native maintenance and keyword
position queries. The existing owners remain canonical.

## Changes

- Reader admission and index query state use size, modification time and change
  time as disposable process state. Device and inode fields are removed.
- Path state is compared before and after the operation through path stat.
  Handle state is compared before and after through fstat. Opening compares
  size and modification time across the two APIs.
- Existing content digests, selected-content integrity checks, byte bounds,
  cancellation and mandatory maintenance audits continue to apply.
- Graph cache revision removes its device and inode fields.
- Native maintenance fixtures follow the same current state shape.
- Regressions cover different Windows path/handle ctime, handle changes during
  admission and header reading, and cache owners receiving size/time-only stat.

This internal process-state change requires no persisted contract revision or
customer-data conversion. OntoScience and T3 source changes are outside this
approved scope. The earlier governance allowance for operation-local device
and inode use is superseded here for these Semantica owners.

## Verification

Two new regressions failed against the original owner before the source change.
The seven affected suites passed with 98 tests in 22.34 seconds. Existing
datetime deprecation warnings remain. The exact-symbol scan over Semantica,
tests and Python release scripts found zero device/inode field references.
`git diff --check` passed. Windows ctime behavior is simulated in focused tests.
The relocated Windows native artifact acceptance and a new OntoScience packaged
build remain pending.

No-case rationale applies to the internal state representation change. Existing
reader restart/reuse, tampering rejection, native keyword navigation, graph
refresh and native maintenance owners supply regression evidence. Windows
relocated native acceptance remains the release gate for the observed failure.

## Follow-up from packaged profile acceptance

The published 9990e43e artifact passed three-platform relocated worker acceptance,
but the existing profile failed during canonical publication validation with
`Canonical read exceeds byte budget`. Native maintenance called the display
projection that accumulates a page of complete canonical memberships. Large
valid memberships therefore exceeded a response budget during offline validation.

The existing PublicationRecords.page validate_only path now covers canonical
records too. It traverses members and selectors without retaining their aggregate
response, preserves per-field byte limits, required fields, cancellation and the
publication fence. Normal response projection keeps its existing byte limit.
Maintenance uses that path and reports exact native-field, accepted-operation
and published-record totals from scoped aggregate queries. Counting has an
explicit progress phase. Existing source and canonical totals remain receipt-bound.
These queries add counting work, whose large-profile cost needs measurement.
No persisted data format or revision changes are introduced.

A red regression reproduces a canonical membership exceeding 256 KiB and proves
streamed validation succeeds while normal reads retain their response budget.
Maintenance, publication and canonical regression suites passed 115 tests.
