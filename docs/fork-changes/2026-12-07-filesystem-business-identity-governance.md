# Filesystem state is not durable business identity

- Record ID: 2026-12-07-filesystem-business-identity-governance
- Date / author: 2026-12-07 / governance implementation agent
- Status: verified-in-stated-scope; immutable artifact and host acceptance pending
- Fork base revision: `17ceff6a6fdd2c02b8c8b674d7015c5a6375ba6e`
- Upstream reference: existing fork history inspected; no new upstream merge
- Related: host filesystem-identity-governance-plan-20261207; approved host knowledge-applicability 5→6

## Reason and scope

Native saved reader and keyword records persisted device/inode/size/timestamps
as installation credentials, rejecting unchanged content after relocation.
Remove that durable validity condition, preserve receipt/content integrity and
operation-local replacement checks, and provide explicit lossless metadata
maintenance. No package version, independent native metadata revision, original,
paid result, vector or real customer-profile change is authorized here.

The initial implementation was made in the separate
`semantica-agi/semantica` checkout at `0dc6f962b76c2f01ce76c877022c978a810bf8f9`.
The host builder actually uses this `doncat99/semantica` checkout. They are
different realpaths. On 2026-12-07 the integration owner authorized adapting
the necessary changes here, hunk by hunk, against the newer canonical revision.
The earlier checkout's 213-test result is not this checkout's acceptance.

## Native capability assessment

Repair existing owners, with no second implementation:

- `semantic_query_schema`: strict current reader/keyword request contract.
- `semantic_document_reader.admit_content`: bounded streaming digest admission;
  `semantic_document_context` and `explorer/search_index` consume it.
- `semantic_source_artifact`, `semantic_worker`, `semantic_publication_builder`,
  `semantic_query`: producers and consumers of the removed credentials.
- `triplet_store/publication_records`: persisted completed-index addresses.
- `native_maintenance`: explicit verify/cleanup and existing reader/index upgrade.

Inspected newer canonical history before adaptation. Preserve its native reading
order recipe/index/sort, active-publication behavior, saved-source upgrade,
reader-index rebuild, headless macOS native builder and all existing tests.
Do not copy older files over those owners. The canonical checkout was clean
before this task; no unresolved Git index entries were imported or staged.

## Approach and actual changes

Remove QueryInstallation and all normal producer/consumer serialized stat
credentials. Reader references are `{path,digest,kind,mediaType}` and keyword
references `{path,receipt}`. Normal schemas accept only the current contract.

Digest admission streams 256KiB blocks with a 30-second budget, cancellation,
and handle/path checks. A bounded 128-entry process-local LRU uses stat only to
trigger fresh digest verification; no stat hint becomes durable business truth.
Existing operation-local replacement protection remains.

Explicit `native_maintenance --remove-filesystem-identity` first verifies native
content and the exact requested adopted generation, then removes only obsolete
keyword installation metadata and recomputes completedIndexesDigest atomically.
Without `--execute` it is read-only. A verified reread returns
filesystemIdentityPresent; repeated execution is a no-op. All other RDF facts,
generations, receipts, vectors and newer pending candidates remain intact.
The newer reader-index rebuild no longer requires the removed installation
field; its bounded digest/representation and operation-local checks remain.

Preserve both page-range attribution and canonical reading order: copy the
token's matched page into its locator and exclude unknown-page sentinels from
page navigation. Temporal fixtures assert explicit grounded dates when present
and unavailable only after date facts are removed. No temporal owner weakened.

Production closure: ten owners listed above. Supporting fixture/test closure:
test_native_document_reader, test_document_reader_index,
test_native_document_reader_structure, test_native_keyword_owner,
test_native_maintenance, test_native_query, test_native_explanation_worker,
test_native_build_pipeline, test_project_office, and
triplet_store/test_publication_records. AGENTS and worker processing contracts
carry the same durable-identity policy. No dependency/version/lock file changed.

## Verification and limitations

Canonical checkout command:

```sh
.venv/bin/python -m pytest -q tests/test_native_document_reader.py tests/test_document_reader_index.py tests/test_native_keyword_owner.py tests/test_native_document_reader_structure.py tests/test_native_query.py tests/test_native_explanation_worker.py tests/test_native_maintenance.py tests/test_native_build_pipeline.py tests/test_native_build_lifecycle.py tests/test_project_office.py tests/triplet_store/test_publication_records.py tests/test_python_support_policy.py --tb=short
```

Observed **219 passed in 64.20s**. No tests skipped. The extra six cases versus
the earlier checkout come from retained newer canonical capabilities/policy.

Concrete process-boundary and negative evidence in that passing selection:

- `test_saved_reader_reuses_digest_identical_relocated_content_after_real_restart`:
  copies saved JSON/index; fresh Python child reads identical items.
- `test_native_reader_rejects_tampered_content_despite_refreshed_file_state`:
  warm cache, same-size byte change, restored mtime; old digest is rejected.
- `test_keyword_digest_relocation_restart_and_same_size_tampering`: fresh child
  queries relocated index; warm and fresh processes both reject same-size
  tampering with restored mtime.
- `test_filesystem_identity_cleanup_is_explicit_lossless_and_idempotent`
  (newer-candidate false/true): dry-run exact RDF preservation; tampered content
  blocks before writes; cancellation; permitted two-field delta only; exact
  generation/reference preservation and repeat no-op.
- `test_ready_restart_relocation_cli_and_corrupt_keyword_rejection`: relocated
  native indexes pass a fresh Python maintenance CLI; counts/receipts reused;
  real keyword mutation rejected.
- Existing cold keyword process IO oracle measures one-time digest admission
  separately and retains exact bounded query-byte assertions.
- Retained canonical saved-source and reader-index upgrades pass without parsing
  again; pending-generation lifecycle and canonical reading-order tests pass.

`git diff --check` passes. A literal production/test search finds no remaining
QueryInstallation, installation_identity or .installation consumers outside
the explicit obsolete-field maintenance implementation/fixtures.

Not run: complete repository suite, immutable artifact build, host integration,
packaged App or live-profile migration. No staging, commit, publication, pin
update, package/version change or App startup performed. Freeze this source
before the integration owner builds its exact content-addressed artifact.

## Upstream merge assessment

Disposition: adapt. Existing canonical capability changes were preserved and
the governance repair applied only to affected hunks. Future upstream merges
must keep one native owner, current strict descriptors, paired relocation/tamper
tests and explicit maintenance; remove this repair only if upstream provides
the same full behavior and consumer closure. Upstream itself has not been
independently qualified for this contract.

## 2026-12-08 bounded reader admission correction

Review found that `admit_content()` was called before every document-reader
request. Its process-local cache avoided repeat hashing only while a worker
stayed alive. A cold worker still hashed the complete source and reader index
before header-only and bounded-range reads, violating the existing zero-body
read contract and making query cost depend on the full source size.

The reader now records file state only for the current operation, verifies the
opened source handle against that snapshot, checks replacement during the read,
and verifies selected scalar/structure bytes against their stored segment
digests. It does not read or hash the complete carrier for header/range queries.
The existing streaming `admit_content()` remains on native keyword-index open
and explicit maintenance, where the complete index is the admitted object.

The header regression confirms an mtime-only change does not invalidate
content-preserving reads. A new cold Python subprocess regression confirms
same-size tampering in selected content is rejected by its segment digest.
Focused validation passed **157 tests** across `test_native_source_header.py`,
`test_native_document_reader.py`, `test_native_source_admission_budget.py`,
`test_native_document_reader_structure.py`, `test_native_query.py`,
`test_native_keyword_owner.py`, `test_native_maintenance.py`, and
`triplet_store/test_publication_records.py`. Full fork checks and exact immutable
artifact/host integration acceptance remain pending. No unrelated files were
staged or changed by this correction.

## 2026-12-08 bounded read-path correction

Review found that `admit_content()` had been wired into every document-reader
request. Although the digest cache avoided repeated scans within one live
worker, a cold worker still read the full source and index before header-only
and bounded-range queries. This violated the existing zero-body-read header
contract and made cold range reads depend on whole-artifact IO.

The reader now keeps only a per-operation file-state snapshot for its existing
replacement check. It validates the reader-index business binding and metadata,
then verifies only the selected source scalar/structure bytes against their
stored segment digests. It does not hydrate or hash the full source for header
or range reads. The content digest admission helper remains in the native
keyword-index open path and explicit maintenance, where the entire index is
already the admitted artifact. No stat identity is persisted.

Updated the existing header test to show an mtime change with unchanged bytes
does not invalidate header readability. Added a cold subprocess tamper test.
Focused validation passed **157 tests**
across `test_native_source_header.py`, `test_native_document_reader.py`,
`test_native_source_admission_budget.py`,
`test_native_document_reader_structure.py`, `test_native_query.py`,
`test_native_keyword_owner.py`, `test_native_maintenance.py`, and
`triplet_store/test_publication_records.py`. The existing reader tests continue
to reject tampering in hydrated bytes, including same-size edits with restored
mtime. Full fork checks and immutable artifact/host integration acceptance
remain pending. No Git index entries were staged or resolved.

## 2026-12-08 keyword-index reuse correction

Review found that an open native keyword index retained a device/inode/timestamp
tuple between queries and rejected later reads when that tuple changed. The
reader now re-admits the index against its saved content digest on each query,
using the existing bounded process cache to avoid repeated full hashing. File
state is captured only for the query operation and checked after that query to
detect replacement while SQLite is reading. Same-content replacement remains
readable, while the existing same-size tamper test still fails digest admission.

Extended `test_keyword_digest_relocation_restart_and_same_size_tampering` to
replace the index at the same path while the owner remains open and confirm the
saved keyword result remains available. `tests/test_native_keyword_owner.py`
passed **16 tests** after the change. The 12-file fork qualification and the
immutable native artifact build must be rerun against this final source digest.

## 2026-12-08 immutable artifact and resumed native qualification

The 12-file native suite passed 220 tests after the keyword-index correction.
The frozen dev-input key was
`3f9ae16ff4500564c876638aa3679ecae9c39fd8cf5cef5881d46b84f8156e5f`,
with Semantica source digest
`23412dfb90af96fda3af561044f6599783f5ef3ade905a74780903080b6e28fa`.
The exact immutable wheel produced bundle digest
`sha256:63f2feb342cfbf29b736122e9a5c90ec56e72eff1ad7c4e8972bb0422f65bde5`
with 33,951 inventoried files. A new pinned CPython was built. The five cached
native dependency wheels matched their complete receipt and the current native
builder source/official-wheel pins, and all five passed the owner's Mach-O
audit before reuse. The cached Torch wheel digest is
`43a44e9c4507900c1ae152bce5f227a180eb9e3c402da98b745eff590fc1925e`.

Relocated native acceptance completed the headless audit, parser dependency
closure, Explorer, offline format/OCR fixtures, pending-publication rejection,
representation revisions and document-quality assertions, then failed when its
model-path fixture still serialized the deleted `installation` reader field.
Updated only `reader_request()` in
`.github/scripts/semantic_worker_model_acceptance.py` to emit the current digest
reference. A complete `.github/scripts` search found no remaining installation
or device/inode/timestamp identity fields after this correction. The corrected
fixture SHA256 is
`ae6bdb1b47d5e112cdf636ba144cdd0bcba3922325c7da7ef4397213d7005aee`.
The failed model stage was rerun against the same relocated immutable bundle
and exited 0, including fresh worker/query paths and receipt reuse.
Post-run bundle inventory passed. Runtime Python sources and native requirements
were checked against the frozen source snapshot and remain identical.

The fixture correction happened after assembly and is not claimed to be inside
the frozen wheel. The dev receipt binds the real original source digest and
wheel, while `acceptance.json` records the original owner exit 1 and successful
model-stage continuation explicitly. Evidence is under the corresponding
OntoScience `dev-dependencies/3f9ae16f...` cache: `bundle-build.log`,
`acceptance.log`, `model-acceptance-resume.log`, `model-acceptance-resume.json`,
`acceptance.json` and `dev-dependencies.json`. No published dependency pin or
package version changed. Host runtime/customer-profile acceptance is reported
separately.
