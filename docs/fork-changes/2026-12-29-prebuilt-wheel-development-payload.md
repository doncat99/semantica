# Remove development payload from prebuilt scientific wheels

- Date: 2026-12-29.
- Inspected fork revision: `22d23f15cc4b5d9131c0ca8bcf7a649d7fde6ba6` plus the
  existing uncommitted bundle-inventory and audit changes.
- Status: implemented; focused regressions passed; isolated native acceptance
  is running. No production artifact promotion.

## Reason and native owner

Continue embedded Python/third-party slimming after stopping the custom ONNX
Runtime wheel experiment. Official ONNX Runtime remains unchanged. The current
`semantica/bundle.py::prune_worker_runtime` is the sole pruning owner, called by
`build_bundle` before symbol stripping, native audit and immutable inventory.
Its existing package audit records retained/removed bytes and reasons.

The installed runtime still contains two Torch protobuf compiler executables,
scientific-package type-checker stubs and Cython/native-extension development
inputs. Workers consume the prebuilt extensions and generated protobuf modules.
Source inspection of Semantica and installed scientific package Python found no
worker execution of these compilers. Torch's `datapipes/gen_pyi.py` generates
development stubs; it is not a worker inference owner. Search alone is not
runtime qualification, so the candidate must also pass installed native probes
and the existing complete worker acceptance.

## Change and deletion boundary

- Extend the existing prune helper in place. Remove the exact Torch executable
  names `protoc`, `protoc.exe`, `protoc-3.13.0.0`; retain other tools/names.
- Remove `.pyi` only inside the reviewed torch, numpy, scipy, pandas, sklearn,
  cv2, lxml and uvloop package trees.
- Remove `.pyx`, `.pxd`, `.pxi` only from those precompiled scientific/extension
  packages excluding torch and cv2; remove `.h` only from lxml.
- Preserve license/copying/notice trees, metadata, Python modules, shared
  libraries, `py.typed`, models/fonts, runtime testing helpers and Torch codegen
  templates. Unknown package stubs/templates remain retained.
- Record each deletion and its reason in the existing dependency audit. This
  changes the embedded worker payload only, not normal library wheel contents
  or development installations. Runtime source compilation/SDK use is outside
  this worker's existing prebuilt-extension scope.
- No new implementation owner, optional component, dependency version, product
  version, persistent contract or customer profile change. Prior experiment
  changes are preserved separately; no custom ONNX wheel is installed here.

## Validation

- New POSIX/Windows-layout specifications failed twice before the source change.
- `tests/test_bundle.py`: 57 passed, including removal reasons, retained runtime
  and license files, unknown-package preservation and repeated-prune idempotence.
- Wheel build succeeded without a version change; existing setuptools license
  metadata deprecation warnings remain unrelated to this payload change.
- Isolated qualification evidence:
  `/Users/huangdon/Documents/OntoScience-od-dev-runtime/runs/semantica-runtime-prune/2026-12-29T13-30-08.057Z-3a3b36f4/`.
  Its script clones the previously qualified official-ORT bundle with filesystem
  copy-on-write, installs the exact current Semantica wheel offline, runs native
  pruning, extension probes, native audit, inventory sealing and complete native
  worker acceptance. The original immutable bundle is not modified.
- Auto Test delta: `no-case` for build-only payload removal with unchanged product
  behavior/acceptance criteria. Primary artifact gate remains
  `.github/scripts/semantic_worker_acceptance.py`; focused bundle tests and
  direct extension probes are supporting evidence. No hard gate or baseline
  changed. Packaged App and other-platform execution remain unverified.

## Upstream merge assessment

Reconcile future wheel resource usage with this single prune owner. If an
upstream runtime starts consuming an identified development resource, repair
the explicit deletion rule and qualify that consumer; do not add another prune
path or delete unknown resources by a global extension rule.

## Final isolated qualification result

The candidate passed native audit, immutable inventory sealing and the complete
native worker acceptance. Its semantic acceptance fields match the previously
qualified official-ORT reference (`acceptanceReferenceMatched: true`). This
includes document parsing/OCR, actual Torch MPS inference, semantic build and
query, receipt validation, publication admission and fresh-process store reopen.
The controlled model requests use the existing deterministic loopback relay;
this is not live external-model quality qualification.

Direct installed-runtime probes also passed: NumPy, SciPy linear algebra/sparse/
optimization, scikit-learn KMeans, pandas grouping, lxml XML/XPath/XSLT/XMLSchema/
objectify, OpenCV resize, Torch tensors/testing, generated protobuf messages and
uvloop execution. This verifies compiled extensions and protobuf execution after
their development inputs/compilers are removed.

| Removal group | Files | Logical bytes |
| --- | ---: | ---: |
| Torch protobuf compiler executables | 2 | 6,195,664 |
| Reviewed package type stubs | 284 | 4,878,599 |
| Precompiled extension development inputs | 272 | 3,074,284 |
| Total | 558 | 14,148,547 |

The manifest payload changes from 1,239,142,926 to 1,224,994,731 bytes: a net
reduction of **14,148,195 bytes (14.15 decimal MB)**. The 352-byte difference from
removed payload is the changed Semantica source, generated entrypoint/installer
metadata and native audit report. No files were added. The only changed Python
library module is `semantica/bundle.py`; other changed files are the audit report,
Semantica entrypoint scripts and Semantica installation metadata. All 320
inventoried files under the official `onnxruntime` package are unchanged.

Evidence: `prune.json.gz` contains every deletion and package ownership;
`extension-probes.log`, `acceptance.json`, `report.json` and stage logs record
execution. The exact Semantica wheel SHA-256 is
`6e2420c64fa626f82de0ebbfd85a905bf0de3b0a22615f75f766b37daf4d843b`.
The fixture reuses the qualified baseline's dependencies/models and build
reports; it is not a complete rebuild of current dependency locks or a newly
published native artifact. The new removal audit is outside the fixture at
`prune.json.gz`; a normal `build_bundle` writes it through the canonical
`dependency-size-audit.json.gz`/`size-reduction.json` owners before inventory.

Final focused result remains 57 passing bundle tests and `git diff --check`.
Host change-verification, other-platform runtime execution, immutable artifact
publication, host pin changes and packaged App size measurement were not run.
There is no baseline promotion and no App-size saving claim; these bytes cannot
be summed with measurements from unrelated baselines. Source changes remain
uncommitted/unpushed pending delivery direction.

## Commit preparation

The user authorized committing this payload change. The same commit includes
the supporting extraction of `seal_bundle_inventory` from `build_bundle` and
its regression: normal builds delegate to the same inventory owner, and repeated
sealing excludes `manifest.json` itself. This enables qualification of the
pruned fixture without duplicating manifest generation. The 57-test result
includes this idempotence regression. Prior ONNX experiment and dependency-audit
draft files are outside this commit. No push or artifact publication is included.
