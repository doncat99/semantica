# Retire obsolete source-classification publication records

- Record ID: 2027-01-01-source-classification-retirement-cleanup
- Date / author: 2027-01-01 / Codex
- Status: verified-in-stated-scope
- Fork base revision: `910d8f6fa7ea40b5013acf94333c6f0d919be456`
- Upstream reference: not inspected in this change
- Related issue / PR / commits / records: OntoScience knowledge-applicability migration; artifact integration pending

## Reason and scope

The fork removed its source-classification producer, but native publications can
still contain records owned by `urn:semantica:classification:*`. Current native
publication readers must not silently ignore these records: doing so leaves the
retired format in the live publication and can make counts and owner validation
disagree. This change gives the native maintenance owner an explicit offline
cleanup for the exact active publication and removes the reader-side exclusion.

## Native capability assessment

- Existing owner and inspected files: `PublicationRecords` in
  `semantica/triplet_store/publication_records.py`; native maintenance CLI and
  owner in `semantica/native_maintenance.py`.
- Actual callers / config / exports / tests / recent removals checked: current
  native publication readers, the maintenance command dispatcher, and the
  publication-record and maintenance tests. The source-classification producer
  is retired; this change does not restore it.
- Decision: repair the existing native maintenance owner and make current
  publication readers validate the complete current contract.
- Evidence no second implementation is introduced: classification record
  deletion runs only inside `native_maintenance`; `PublicationRecords` remains
  the sole publication validator.

## Approach and actual changes

- Changed files: `semantica/native_maintenance.py` adds dry-run/execute cleanup
  for one exact active publication, bounded traversal, cancellation, post-write
  validation and idempotent re-entry. `publication_records.py` removes the
  retired-record filter from current readers. The related maintenance and
  publication tests cover cleanup, exact counts, cancellation, rerun and CLI
  progress framing. The host owns SQLite job, progress and baseline cleanup.
- Stored-data impact: deletes retired classification RDF nodes and links from
  the exact project's native facts, classification index and generation graphs;
  repairs source operation counts in the same owner. It does not re-run models,
  mutate original materials or rewrite Platform Run audit records.
- Model / network / dependency / cost impact: no model calls or network access.
- Planned but not implemented: immutable native artifact rebuild, OntoScience
  pin update and packaged App acceptance remain pending.

## Verification and limitations

- `python3 -m py_compile semantica/native_maintenance.py
  semantica/triplet_store/publication_records.py`: passed.
- `pytest -q tests/test_native_maintenance.py
  tests/triplet_store/test_publication_records.py -k 'retired_record or
  retired_classification' --tb=short`: 2 passed, 109 deselected.
- `git diff --check`: passed.
- Attempted both complete focused files. The existing tests requiring the native
  embedding builder could not run because this Python environment lacks the
  `sqlite_vec` module (2 failures and 17 setup errors); this is an environment
  limitation, not a passing result. No dependency was installed for this run.
- Not run: full Semantica suite, immutable artifact build, OntoScience packaged
  acceptance or a real-profile migration. No production profile was written.
- No upstream behavior, release artifact or packaged process is claimed as
  verified by these source tests.

## Upstream merge assessment

- Disposition: pending. No upstream revision was inspected in this change.
- Incoming upstream revision reviewed: not yet reviewed.
- Overlapping native owners / likely conflicts: `PublicationRecords` validation
  and `native_maintenance` command dispatch.
- Conditions to retain, adapt or remove this change: compare the upstream
  publication owner and migration facilities; retain only if the current owner
  rejects retired records and provides the same exact-scope cleanup guarantees.
- Required consumer/regression checks after merge: rerun both focused test files
  in an environment with the declared `sqlite-vec` dependency, then build and
  qualify the immutable artifact used by OntoScience.

## Dated follow-ups

- 2027-01-01: added after implementing the native retirement cleanup. The native
  owner tests above passed; complete affected-file tests remain blocked by the
  missing local `sqlite_vec` dependency.
