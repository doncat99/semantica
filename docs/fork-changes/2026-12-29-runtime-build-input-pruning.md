# Remove remaining development inputs from the embedded worker

- Date: 2026-12-29
- Status: implemented; focused verification passed; complete native release qualification pending
- Fork base revision: 5b41dc80d68eda0731f594d0250704506540c9a2
- Upstream reference: not inspected; fork-native packaging change.

## Reason and native assessment

The host continues to embed the complete runtime and offline models. Its latest
bundle still contains a 27,999,696-byte CPython static archive, ensurepip's
bundled pip wheel, IDLE and native SDK inputs. These are build/development
inputs, not the interpreter or shared libraries loaded by workers.

Native owner: `semantica/bundle.py::prune_worker_runtime`, called by
`build_bundle` after wheel installation and before symbol stripping, schema
probe and immutable inventory. Existing tests are in `tests/test_bundle.py`.
The existing owner already removes Python/Torch headers and package test suites;
extend it instead of pruning a published artifact inside the host App.

## Approach

Remove exact CPython static/import archive locations, Python pkg-config inputs,
stdlib ensurepip/IDLE/turtle demos, NumPy SDK headers/static archives and MuPDF's
development SDK. Cover POSIX and Windows layouts. Preserve native shared
libraries, package metadata/licenses, runtime testing helpers, weights, parser
behavior and acceleration support. No package version, persistent contract or
profile revision changes. No new dependency, network or model service calls.

## Verification and limitations

Pending focused pruning regressions and relocated installed-runtime probes.
Full artifact publication and host release acceptance are not performed here.
The host must consume a newly published immutable artifact to ship this change.

## Upstream merge assessment

Disposition: pending. Reconcile with the native bundle pruning owner when
merging upstream; preserve one pruning path and rerun bundle/native acceptance.

## 2026-12-29: slim interpreter base implementation

Inspection corrected an earlier host-side assumption: darwin-arm64 does not use
the standalone archive in the native lock. Its canonical owner is
`.github/scripts/semantic_worker_native.py::build_headless_macos_python`, which
builds digest-pinned CPython and SQLite with loadable extensions and RTree.
Keep this owner and its no-Tk/no-Tcl configuration. Add
`--without-static-libpython` to avoid installing the static development archive;
match the current configure arguments when admitting a cached interpreter.
The cache may not reuse a receipt produced by the superseded build recipe.

Linux x64/arm64 and Windows x64 now select the same CPython 3.12.11 upstream
release's `install_only_stripped` archives. Exact SHA-256 and asset sizes were
verified through GitHub release 20250612 metadata; no interpreter version bump
is involved. Delete the unused macOS archive URL/digest instead of retaining a
misleading second interpreter input. Upstream compressed base archive sizes:

| Target | Previous bytes | Stripped bytes | Difference |
| --- | ---: | ---: | ---: |
| linux-x64 | 105,491,924 | 34,395,537 | 71,096,387 |
| linux-arm64 | 40,223,293 | 27,093,046 | 13,130,247 |
| win-x64 | 41,882,598 | 21,180,500 | 20,702,098 |

These are input archive sizes, not measured final App savings. Extend the
existing post-install pruning owner to remove the stdlib's exact `test`
directory while preserving `unittest`, `doctest`, third-party `test` runtime
directories and `testing` APIs. The pruning still precedes symbol stripping,
schema probing, parser identity and final immutable inventory. No optional
runtime/component path is introduced.

Regression evidence: the new specifications first failed in five expected
places; after the changes, `tests/test_semantic_worker_native_download.py`,
`tests/test_bundle.py` and `tests/test_semantic_worker_release.py` passed all
89 tests. This includes the previous 47 bundle tests. macOS source build and
relocated installed-runtime qualification are tracked in the host developer
run `runs/semantica-slim/2026-12-29T09-20-09.454Z-761fb6d3/`; results are pending.
Linux/Windows runtime qualification and immutable publication remain pending.
No App/package version, schema, customer profile or acceptance baseline change.
Auto Test delta: `no-case`, build-input optimization with unchanged supported
product behavior; native release acceptance remains mandatory before shipping.

The new macOS source interpreter build completed successfully. Its actual cache
admission probe passed (including SQLite extensions/RTree), and no libpython
static archive was installed. The original audited App path was unavailable at
qualification time, so the isolated runtime fixture reuses the verified cached
`648da922e0f6982489686f6c5653249e253f5f4e` dependency/model bundle; this is not a
complete new release of HEAD. The fixture uses the newly built interpreter and
current pruning owner. Measured logical bytes:

- Cached baseline: 1,248,192,979.
- Same baseline with HEAD's pre-change pruning applied: 1,242,533,515.
- New interpreter and expanded pruning fixture: 1,208,456,633.
- Additional measured reduction against that control: 34,076,882 bytes
  (34.08 decimal MB, approximately 2.74%).

This excludes the 5,659,464 bytes removed by HEAD's existing pruning, avoiding
double-counting earlier work. It is not an App or compressed installer size
claim. The temporary control tree was removed after measurement; JSON evidence
is retained in `controlled-size-comparison.json`. Native acceptance is pending.

### Final qualification correction and consumer alignment

The first isolated acceptance reached the end of document, acceleration,
publication and model-path/query checks, then rejected `macos-native-audit.json`:
the fixture had inventoried the cached audit report before regenerating it for
the new interpreter. This was a fixture assembly error; canonical `build_bundle`
already audits before inventory. Correct the fixture to follow that order.
Re-admit only the changed audit report (zero violations) and regenerate its
fixture inventory/parser digest. The complete retry exhausted its 600-second
wall-clock budget; no successful full native acceptance report was produced.
Do not promote this as a qualified immutable release. First-attempt functional
checks and a successful interpreter build do not replace that gate.

With the final audit report and manifest, the fixture is 1,208,457,543 bytes;
the controlled reduction is **34,075,972 bytes (34.08 MB)**. The 910-byte change
from the preliminary measurement above is audit/manifest metadata, not model or
runtime payload. Retain `qualification.log`, `qualification-final.log`, the
comparison JSON and build log in the classified run.

Consumer inspection also found OntoScience's native archive reuse helper still
required the unused macOS archive digest. Update
`engineering/scripts/dev-dependencies.ts::reuseVerifiedNativePythonArchive` to
validate the macOS source digest/revision and leave interpreter building to the
native owner; archive targets still require their exact archive digest. The
matching Node suite first reproduced this failure, then passed all 16 tests.
The host must include this consumer correction before adopting the new fork
artifact. This is build-time behavior only; no product data changes.

Final focused checks: the host engineering-scripts TypeScript check passed;
the corrected fixture's independent post-run exact inventory verification
passed. Both repositories passed `git diff --check`. These checks do not
replace the unsuccessful full native acceptance run described above.
