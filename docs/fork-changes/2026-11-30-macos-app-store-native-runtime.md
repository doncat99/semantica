# macOS App Store native worker runtime

- Status: implemented in the native release workflow; fresh macOS artifact and
  publication are still pending CI execution.
- Reason: App Review rejected the published semantic worker because the public
  macOS CPU wheels for PyTorch (and the scientific stack) reference legacy
  Accelerate/Fortran symbols, and the interpreter/runtime needed a stronger
  headless GUI audit.
- Native owners inspected: `semantica/bundle.py::validate_macos_headless_runtime`,
  `.github/scripts/semantic_worker_native.py::build_headless_macos_python`, and
  `.github/scripts/semantic_worker_release.py::build_bundle`. The Docling
  TableFormer path remains the current owner and still executes Torch; Torch is
  therefore rebuilt rather than removed.
- Implementation: the macOS job now builds NumPy 2.5.3 and SciPy 1.18.1 from
  source against OpenBLAS, builds the pinned PyTorch 2.11.0 and torchvision
  0.26.0 tags with Accelerate/MPS disabled, and installs only those immutable
  inputs before resolving the remaining lock. CPython is already built without
  Tk/Tcl headers and GUI modules. The bundle scanner still rejects every symbol
  from Apple's refusal, rejects Accelerate and host-only Homebrew load paths,
  and records `otool -L` provider evidence through the failing path.
- Affected callers: the macOS native worker release job and the immutable
  bundle builder; Linux and Windows resolution paths are unchanged.
- Verification: source and package builds plus relocated worker acceptance must
  run on `macos-15`; no successful artifact, digest, or App Store submission is
  claimed until that job passes the full scan and functional acceptance.
- Upstream merge assessment: fork-local release hardening; no upstream merge
  has been requested. The resulting Semantica commit must be pinned by
  OntoScience only after publication and digest verification.

## 2026-11-30 CI failure and implementation correction

The earlier implemented-status description was premature. Run 46287406275
failed before Torch compilation: `--no-isolation` had neither the source's
build requirements nor a compatible setuptools. Its wheelhouse scan also
examined zero native images (wheels were not unpacked), NumPy/SciPy were not
repaired wheels, and Homebrew dependencies were not relocated. No new artifact
from that run qualified for OntoScience.

Inspected owner revision: 6e73e05510ace8033f2715f2b3f378eb5882b28e.
The same native owners are repaired in place. Build tools now live in a seeded
throwaway environment; Torch/vision build requirements come from the pinned
source pyproject. Source tags are verified against full Git revisions. All four
scientific wheels are produced, delocated, unpacked and scanned by the canonical
bundle auditor. The bundle consumes direct wheel paths verified against receipt
hashes; the former optional/public-wheel path is removed. CPython disables
`_tkinter` in Modules/Setup.local and relocates its OpenSSL closure before use.

The ordinary OpenBLAS ABI also exports the rejected names. Instead, NumPy/SciPy
use a SHA-256 pinned scipy-openblas32 0.3.34.481.3 macOS wheel, whose BLAS/LAPACK
symbols have the upstream `scipy_` namespace. The inspected wheel exports
`_scipy_caxpy_`, not `_caxpy_`. Torch uses its existing Eigen backend with both
BLAS and LAPACK discovery disabled, retaining CPU inference. MPS, CUDA, OpenMP,
distributed and Kineto builds are disabled for this CPU artifact.

The forbidden-symbol list is unchanged; no provider/library exemptions exist.
The canonical auditor matches complete symbol tokens (including Fortran trailing
underscores), rather than treating namespaced functions or C++ name fragments as
Apple APIs. It checks nm symbols as well as binary string tokens and otool links,
includes extensionless Mach-O executables, rejects Accelerate/GUI/Homebrew links,
and writes all findings to macos-native-audit.json before failing. This distinction
is necessary to audit actual API identity; it is not evidence of Apple approval.

Regression evidence: new wheel-unpacking, empty-wheelhouse, source build-requirement,
extensionless-interpreter, aggregate-failure, symbol-identity and receipt-tampering
tests reproduced failures before their fixes. Focused suite: 63 passed, one model
acceptance test deselected because the local environment lacks its sqlite-vec
input. The earlier Darwin UnboundLocalError was introduced by the previous change
and fixed; it was not a pre-existing environment failure. Native release scans,
relocated worker acceptance and publication remain pending; passing focused tests
is not artifact qualification. Tool-only change: no new product Case; packaged
startup remains OntoScience's journey-packaged-mac-startup owner.

Local empirical check of the SHA-pinned SciPy OpenBLAS wheel: one Mach-O image,
zero violations, no Accelerate link. Its local compiler labels include
`_dgemm_.gemv_trans`; complete Mach-O names include dots/dollar characters, so
these are not the `_dgemm_` API either. Tests cover that distinction, and nm
checks local as well as external symbols. Failed wheel audit reports are copied
out of temporary extraction directories; CI uploads diagnostic JSON even on
failure. Native wheel cache identity includes the build recipe, lock and auditor.

### Follow-up: qualification run 46326055580

Headless Python and NumPy source builds passed. SciPy metadata failed because
macos-15 had no discoverable Fortran compiler (`Unknown compiler: gfortran`).
The workflow now installs gcc@14 and pkgconf explicitly, supplies its versioned
Fortran executable through FC, and records the compiler version in the wheel
receipt. The wheel cache also binds the workflow toolchain recipe. Fortran
runtime libraries remain subject to delocation and the same full native scan;
this does not qualify the artifact before the rerun and worker acceptance pass.
The failed CI build is the reproduction; this is a build-environment correction,
not a product contract or scan-policy change.

### Follow-up: relocation-invariant native audit

At a94cebb4 the canonical `validate_macos_headless_runtime` stored otool's
absolute input path in the inventory-tracked audit JSON. Relocated acceptance
reruns this owner, changing the report digest even when every native image is
unchanged. The owner now invokes otool/nm with bundle-relative paths and the
bundle root as cwd. Actual load commands remain untouched and strictly audited.
The new relocation regression failed on changed report bytes before the fix,
then passed with full inventory verification. Focused native/build/release suite:
64 passed, one model acceptance test deselected (local sqlite-vec unavailable).
This is a tool-only correction, not worker artifact acceptance. Callers remain
bundle construction, wheel qualification and relocated acceptance; no alternate
auditor was added. Upstream merge assessment: fork release tooling only.

### Follow-up: qualification run 46327230176

Linux and Windows passed relocated worker acceptance (OCR/native document formats,
fresh build/query workers, receipt-backed model path, post-run inventory).
macOS built NumPy and SciPy successfully, then PyTorch configuration failed at
`cmake/Dependencies.cmake:1556`: unknown CHECK_FUNCTION_EXISTS. Inspection of
pinned PyTorch 70d99e998b4955e0049d13a98d77ae1b14db1f45 shows these unconditional
UNIX probes relied on FindBLAS importing CheckFunctionExists. The existing
scientific-wheel recipe now prepends that standard CMake module explicitly to
the pinned source before building with Eigen and FindBLAS disabled. The receipt
records this source patch. No BLAS discovery or forbidden API is re-enabled.
A real CMake configuration regression reproduced the unknown-command error
before the fix; focused suite now has 65 passing tests, one local model-acceptance
test deselected. Full macOS scan/worker qualification remains pending. Native
owner: build_macos_native_deps.py, inspected at e65f84a6; caller: native release
workflow. Upstream merge assessment: narrow build fix for pinned PyTorch, to be
reviewed when its source pin changes; no alternate runtime or product Case.

### Follow-up: qualification run 46329273981

PyTorch and torchvision source compilation both succeeded. Wheel delocation then
failed because torchvision's @rpath/libtorch_python.dylib was outside its isolated
wheel extraction directory. The existing build_macos_native_deps.py owner now
links torchvision with @loader_path/../torch/lib, resolves its exact installed
custom Torch through a build-only DYLD_LIBRARY_PATH, and excludes that specific
Torch directory from copying into the torchvision wheel. This is a packaging
copy filter, not a native-audit exemption: Torch is still independently delocated
and fully scanned; the assembled relocated worker must load both packages.
No missing-dependency suppression is enabled, and external image libraries still
must be copied and scanned. This avoids shipping a second libtorch runtime.
Inspected owner revision: 24dfdca6; callers: native release workflow and wheel
qualification. Deleted path: unconfigured independent torchvision delocation.

A real macOS clang/delocate regression reproduces the original missing-library
failure, then verifies no libtorch copy in torchvision and successful dylib
execution after relocating both packages and deleting the build installation.
All 65 focused tests pass across the existing venv suite (64 passed, the new
optional-delocate test skipped) and an isolated delocate 0.13.0 run (all 5 native
wheel tests passed, including that new test). Full artifact scan/acceptance and
publication remain pending. No product contract, Case or scan policy changed.
Upstream merge assessment: fork packaging only; retain while custom Torch is an
independently installed worker dependency.

Before the rerun reached scientific compilation, an additional real symlink
regression exposed that delocate canonicalizes dependency paths (/var can become
/private/var) before applying its copy filter. The owner now resolves the exact
Torch library directory strictly before constructing the filter and lookup path.
The expanded test failed by finding a duplicate libtorch in torchvision before
this fix, then all five native-wheel tests passed. Run 46336430935 was superseded
early so it would not spend an hour rebuilding the known-incomplete recipe.

### Follow-up: qualification run 46336702908

Inspected e0d4cc4b and the complete macOS diagnostics: NumPy passed; SciPy
linked only namespaced OpenBLAS/system libraries, but its generated LP64 C
forwarders in `_fblas` and ODRPACK still defined 46 occurrences of rejected
old BLAS symbol identities. The scientific step stopped before Torch's audit.
Native owner remains build_macos_native_deps.py, called only by the native
release workflow. Inspection of pinned SciPy 1.18.1's `_build_utils` wrapper
generator and ODRPACK callers confirms these are internal forwarding symbols,
not calls to Accelerate.

The source-build environment now gives those internal C definitions/references
and their Fortran callers one `semantica_` namespace. The actual provider stays
scipy_openblas32; no binary is removed, stripped, or exempted, and no scanner
policy changes. Fixed-format Fortran uses unbounded source lines so the longer
identifiers cannot truncate calls. Python's public SciPy API is unchanged.
Pip's local wheel cache is disabled for these builds so compiler recipes cannot
silently reuse a wheel built with different flags. BLAS real/complex operations,
linear solving and ODR fitting are checked immediately after SciPy installation.

A real clang/GNU Fortran regression first reproduced `_dasum_` in nm output,
then passed with only the private shim identity and a successful call across
the C/Fortran boundary. A second red regression proved auditing stopped after
one wheel; the same owner now scans all wheels, retains each diagnostic and
fails with the combined findings. Focused suite: 66 passed, one optional
delocate test skipped; isolated delocate suite: all seven native tests passed.
Full artifact scan, relocated acceptance and publication remain pending.
No product schema/Case change; no data mutation. Upstream merge assessment:
fork scientific build configuration only, revalidate when SciPy changes.

### Follow-up: qualification run 46345830304

All four scientific wheels passed the complete native audit; Linux and Windows
passed relocated acceptance. The assembled macOS bundle still failed with nine
findings: copied CPython OpenSSL/lzma dylibs retained Homebrew LC_ID_DYLIB values,
the resolver installed GUI OpenCV/FFmpeg, and PDFium linked AppKit. No artifact
was published and no OntoScience pin was advanced.

Inspected native owners at 9845f724: bundle.py::build_bundle,
semantic_worker_native.py::build_headless_macos_python and
build_macos_native_deps.py. The bundle now installs the complete immutable lock
without resolving additional dependencies. CPython's existing delocation owner
also normalizes copied dylib IDs to @rpath and signs the changed images; load
references remain managed by delocate. A real Mach-O regression proves relocation
and loading after deleting the original tree.

Correction to the earlier "unused OpenCV" assumption: the exact published
4.0.4+ontoscience.3 models wheel imports cv2 in TableFormer functional.py and
TFPredictor; RapidOCR also uses image operations. Removing OpenCV would break
parsing. All six locks now explicitly carry opencv-python-headless 4.13.0.92.
macOS builds the exact opencv-python tag 92 commit 4ddfc013 from source, keeping
core/imgproc/imgcodecs/Python and disabling GUI, video, OpenCL, BLAS/LAPACK and
Accelerate. Other platforms consume the pinned headless wheel. The erroneous
"no OpenCV" lock assertion is replaced with its real required dependency.

PDFium is rebuilt through pypdfium2 5.13.0's existing sourcebuild-toolchained
owner. Its chromium/7913 source is checked against full commit 5e6d1de5 and its
binding generator is pinned to full commit 4f5d6e46. Inspection of the native
mac renderer shows CoreGraphics C calls and no production Objective-C AppKit
consumer; the single redundant root BUILD.gn AppKit link is removed at source.
Revision or patch-context drift fails explicitly. CoreGraphics rendering remains
required and is exercised by the existing relocated PDF/OCR acceptance.
The macOS bundle now requires six receipt-hashed custom wheels. No dylib is
removed and no scan exemption, forbidden-symbol list or acceptance threshold
is weakened. Relocated acceptance additionally exercises TableFormer's cv2
resize, PNG encode/decode and dilation, and imports its actual predictor.

Red specifications reproduced the missing headless lock, incomplete receipt,
missing OpenCV recipe, dependency re-resolution and dylib ID failures. Focused
suite: 72 passed, one optional local delocate test skipped. This verifies tooling,
not the new source builds or final worker. Full native scan, relocated acceptance,
publication and the host pin/release are still pending. No product/data schema
change; no-case rationale is dependency/tooling remediation, with packaged startup
remaining the host journey owner. Upstream merge assessment: narrow release-source
patches must be rechecked when OpenCV, PDFium or pypdfium2 pins change.

### Follow-up: qualification run 46358852720

Linux and Windows passed relocated acceptance. macOS compiled OpenCV's selected
image modules but wheel packaging failed because the pinned OpenCV Python stub
generator unconditionally refines Feature2D and camera APIs. The missing scopes
prevented generation of `py.typed`; this was not a native audit pass or failure.
Inspected the exact OpenCV gitlink b4c5ec4042f097e2a5b386b9d413ec7333d0a184
`modules/python/src2/typing_stubs_generation/api_refinement.py::NODES_TO_REFINE`
and opencv-python 4ddfc013 `setup.py` package classification. The existing source
build now includes features2d/calib3d so the upstream generator has its required
API scopes; GUI, video, BLAS and Accelerate remain disabled. No empty marker is
fabricated and no packaging or native check is bypassed. The regression first
failed on the incomplete module list. Actual source build and full worker
qualification remain pending; Case and upstream-merge boundaries are unchanged.

### Follow-up: qualification run 46361470537

OpenCV now built and installed successfully; Linux and Windows again passed
relocated acceptance. macOS stopped before PDFium compilation because ctypesgen
4f5d6e46 had removed its Python packaging entrypoints. No audit/acceptance or
publication success is claimed. Inspected pypdfium2 5.13.0's build requirements,
`setupsrc/base.py::run_ctypesgen`, and ctypesgen history: removal happened in
acf90580 on September 3, after pypdfium2 5.13.0 shipped on August 13.
The existing `prepare_pdfium_builder` owner now binds its requirements to
956523ebca0a5d6dcf93aa3eea2454e295470031, the installable generator present at
that release. Mutable dependency context drift fails explicitly. This is the
single supported build input, not a runtime fallback.

The dependency regression failed before the fix. Focused suite: 72 passed,
one optional local delocate test skipped. Separately installed that exact
ctypesgen checkout into an isolated environment and generated C bindings using
the pypdfium2 command arguments; fork marker, generated constant and function
were verified. Full PDFium build, final scan, relocated acceptance and artifact
publication remain pending. Case/data-schema boundaries are unchanged;
upstream merge assessment: requalify the generator pin with pypdfium2 updates.

### Follow-up: qualification run 46364765130

All six native wheels compiled and completed the full per-wheel audit inventory.
The only failure was cv2/cv2.abi3.so linking AppKit; NumPy, SciPy, PyTorch,
torchvision and the rebuilt PDFium passed their wheel scans. This is not yet
assembled-worker or relocated functional acceptance. Inspected the exact OpenCV
gitlink b4c5ec4042f097e2a5b386b9d413ec7333d0a184: imgcodecs/CMakeLists.txt
unconditionally compiles apple_conversions.mm and macosx_conversions.mm and links
AppKit, regardless of headless/GUI options. Their consumers are native ObjC/Swift
CGImage/NSImage conversion APIs; the worker uses Python image arrays and codecs.

The existing native dependency build owner now removes these two source build
blocks before compilation, verifies the full gitlink revision and exact patch
contexts, and records the revision/patch in its receipt. Standard image codecs,
resize and morphology remain. No installed binary is removed or rewritten and
no scan exemption is added. Regression was red before the source preparation
fix; focused suite is 73 passed, one optional local delocate test skipped.
Full rebuilt wheel scan, relocated worker acceptance and publication remain
pending. No product or data schema change; existing no-case and packaged startup
Case boundaries remain. Upstream merge assessment: requalify the two build
contexts and Python-only consumer assumption with any OpenCV pin update.

### Follow-up: maintained upstream forks (2026-11-30)

User requirement: every source-built dependency must have a real doncat99 GitHub
fork of its upstream project, so upstream development remains traceable. GitHub
`fork`, `parent`, and `source` metadata were checked, rather than accepting a
normal repository containing copied sources. The ten direct source owners below
are formal upstream forks. Canonical local checkouts retain an `upstream` remote.

| Source owner | GitHub parent | Pinned fork revision |
| --- | --- | --- |
| [doncat99/cpython](https://github.com/doncat99/cpython) | python/cpython | `55fee9cf216abe4ec0d1139f94b1930fbd0c7644` |
| [doncat99/numpy](https://github.com/doncat99/numpy) | numpy/numpy | `21b328ea71b5d45817de9bf58dd9d54a8178d36c` |
| [doncat99/scipy](https://github.com/doncat99/scipy) | scipy/scipy | `07704e234a3ff57a9d1972221e03e4bb9038d7e6` |
| [doncat99/pytorch](https://github.com/doncat99/pytorch) | pytorch/pytorch | `276d5fa5520dc03d5914ac134d130b59f979f598` |
| [doncat99/vision](https://github.com/doncat99/vision) | pytorch/vision | `336d36e8db990a905498c73933e35231876e28bc` |
| [doncat99/opencv-python](https://github.com/doncat99/opencv-python) | opencv/opencv-python | `9641b7af9b13210592779f0bb8286b28bf90d75b` |
| [doncat99/opencv](https://github.com/doncat99/opencv) | opencv/opencv | `be2e4b82aa26447715129bc65508bd96e6db5754` |
| [doncat99/pypdfium2](https://github.com/doncat99/pypdfium2) | pypdfium2-team/pypdfium2 | `8f80bae5f4c85bfdddf266f0a8c9f04d5ab495e1` |
| [doncat99/ctypesgen](https://github.com/doncat99/ctypesgen) | pypdfium2-team/ctypesgen | `956523ebca0a5d6dcf93aa3eea2454e295470031` |
| [doncat99/pdfium](https://github.com/doncat99/pdfium) | chromium/pdfium | `0ebf7e087f7014dfac04c35a4ba0691b16b3b52c` |

Native owners inspected: CPython configure/Modules/Setup; NumPy and SciPy Meson
builds; PyTorch cmake/Dependencies.cmake; OpenCV imgcodecs/CMakeLists.txt;
opencv-python's gitlink; pypdfium2's toolchained builder and ctypesgen requirement;
PDFium BUILD.gn. OpenCV/PyTorch/PDFium patches now live in those native forks.
Semantica's three runtime source-rewrite helpers and their obsolete rewrite tests
are deleted. Its build owner only configures, clones and verifies exact commits,
builds wheels, and audits the result. NumPy/SciPy now build the pinned fork
checkouts instead of downloading PyPI sdists. CPython uses a digest-verified
immutable fork archive and records the source commit. PDFium metadata queries
retain upstream's API; its actual compilation checks out the patched fork SHA.

The NumPy/SciPy/PyTorch/opencv-python direct submodule references now use doncat99
forks and preserve immutable gitlinks (OpenCV points at its patched fork commit).
Their 54 distinct GitHub upstream dependencies have verified formal forks.
The native receipt also inventories recursive submodule commits. This is source
provenance, not an alternative runtime implementation or a data migration.

Upstream maintenance: fetch the original upstream remote, review/merge the new
upstream revision into the maintained build branch, resolve patches at their
native owners, update affected gitlinks and exact Semantica source pins, then
repeat full wheel scans and relocated worker acceptance before publishing.
Do not force-sync away downstream fixes, follow mutable upstream HEAD in a
release, or edit an installed binary. Fork availability alone is not a qualified
artifact, and GitHub does not automatically merge upstream changes.

Regression evidence: moved fork branches are rejected before submodule/build
work; the six source builds require exact full SHAs and doncat99 URLs. Existing
wheel audit, numerical ABI, image module, relocation and bundle regressions
remain. Focused suite: 73 passed, one optional local delocate test skipped.
Native-source/tooling change: no new product Case or persisted schema contract;
journey-packaged-mac-startup remains the packaged primary Case. Full rebuilt
wheel scans, relocated acceptance, release publication and host integration are
still pending at this point. Upstream merge assessment: native patches and all
pinned source/generator contexts must be requalified on updates.

Additional fork verification: recursive submodule inspection covered 90 source
revisions and 24 nested upstream repository references, all in verified GitHub
fork networks. Another 14 upstream projects have formal doncat99 forks:
Chromium, LLVM, Abseil, Brotli, fast_float, FreeType, HarfBuzz, ICU,
libjpeg-turbo, libpng, simdutf, zlib, OpenSSL and OpenBLAS. Renamed upstream
repositories and same-network CUTLASS aliases were verified by network ancestry,
not by repository name alone. PDFium DEPS still resolves its original immutable
Googlesource split-repository commits; these are not falsely represented as
matching full-tree GitHub commits. The formal forks provide maintained upstream
projects, without inventing fork relationships for mirrors.

The pypdfium2 native fork additionally tests its actual source-acquisition
function: gclient uses the PDFium fork and exact commit and rejects a mismatched
checkout. Both isolated tests passed. Raw parent/source and revision inventories
are retained outside the checkout in the host semantica-mas-audit evidence
directory. These inventories supplement, rather than replace, final binary
provenance and worker acceptance.

Final local fork-integration verification: the expanded native dependency,
release, bundle, download and validation-diagnostics suite passed 82 tests;
one optional local delocate test was skipped because delocate is unavailable.
The macOS CI wheel relocation check remains mandatory.

## 2026-11-30 correction: remove PDFium throughout the App

The user rejected PDFium distribution and use throughout the App. The earlier
PDFium source-build plan above is superseded; its forks remain historical
provenance, not runtime or build inputs. Inspected native owners at ad26d1a7:
PDFParser already uses PyMuPDF; DoclingParser's forced OCR selected PDFium, and
Docling's own reading/rasterization consumers used PDFium internally.

The formal doncat99/docling fork replaces those native owners with PyMuPDF at
21a44bd669e44ccc94f02b0a120a1bcff220dc1b. Its immutable docling-slim wheel
2.149.0+ontoscience.1 is pinned by URL and SHA256 in pyproject and all six worker
locks. Docling structured parsing, OCR and model inference remain. The forced
OCR adapter now selects PyMuPdfDocumentBackend. The native build removes
pypdfium2, PDFium and ctypesgen inputs; five scientific wheels remain.
Frontend PDF.js and required third-party license notices are unaffected.

All six locks remove PDFium. Worker common requirements pin RapidOCR 3.10.0
and headless OpenCV 4.13.0.92. Older CPU locks pinned RapidOCR 3.9.2 whose
metadata selects GUI OpenCV; regenerating without this owner correction would
reintroduce that distribution. No dependency override disguises this mismatch.
Bundle inventory rejects PDFium paths even when included in a valid manifest;
relocated acceptance checks installed package names and release metadata.
The reader ownership gate also rejects PDFium imports inside PDFParser itself.

Focused evidence: Docling PDF/password/bookmark/structured-backend suite
126 passed, two skipped; script/OCR suite 41 passed; PyMuPDF's four Mach-O
images passed symbol/link audit. Semantica adapter suite 18 passed. Remaining
consumer checks, full native rebuild, relocated acceptance and host release are
not implied by those results and will be recorded when completed. No stored
schema change or paid model rerun is required by this dependency replacement.
Upstream merge review must preserve the single PyMuPDF reader/rendering owner
and requalify future Docling, RapidOCR and native dependency changes.

Additional verification on 2026-11-30: Docling consumer lifecycle/Office/CLI
checks passed 233 tests and its mandatory `make validate` passed. Its follow-up
commit 899d12b1 changes tests/docs only; the published functional wheel remains
bound to 21a44bd669e4. Repeating native backend tests against the actual worker
Docling-core 2.106.0 and docling-parse 7.25.0 pins passed 42 tests. The combined
Semantica bundle/native-build/ownership/adapter/release/extras suite passed
123 tests, with one optional local delocate test skipped.

CI and benchmark dependency locks also remove PDFium; benchmark inputs use
PyMuPDF instead of pdfplumber. CI requirements now consume the same immutable
Docling fork wheel and RapidOCR 3.10 headless distribution. Dependency-lock
regressions guard against reintroducing PDFium through development tooling.
These local checks do not qualify the complete worker or final App; full native
workflow scans, relocated model acceptance and immutable artifact publication
remain the release gates before updating the host pin.

## 2026-11-30 correction: minimal public-API repair, retain MPS

The earlier framework-wide ban and CPU-only rebuild were overbroad. Accelerate,
AppKit and standard BLAS function names are not themselves private APIs. A full
737-image provider audit distinguishes Apple's deprecated imports from local
math definitions and bundled third-party implementations. The old App audit is
not proof that this was the exact submitted MAS binary.

Native owners: bundle.validate_macos_headless_runtime and acceleration_inventory,
the macOS native dependency build script, relocated acceptance, and PyTorch ATen's
existing CPU BLAS/LAPACK declarations. PyTorch fork fab8e64639923dadc6766412679ae6136ff2b097
binds those LP64 declarations to the SDK's public macOS 13.3+ $NEWLAPACK ABI.
Its two standalone tests link the actual declarations and exercise real double
and complex matrix operations, dot products and factorization. The macOS build
uses vecLib with USE_MPS=1 and deployment target 14.0; full wheel qualification
is still required. No replacement math implementation or runtime selector is added.

NumPy, torchvision and headless OpenCV now use digest-pinned official wheels.
SciPy uses the same version's official macOS 12 OpenBLAS wheel, avoiding the
macOS 14 wheel's deprecated Accelerate imports without a source rebuild. The
custom NumPy/SciPy/OpenCV/torchvision source-build helpers are deleted. Headless
CPython remains necessary because the prior interpreter imported the rejected
NSWindow notification; the PDFium removal and PyMuPDF/Docling fork remain intact.

The canonical scanner still records every matching symbol and its provider,
rejects deprecated Apple imports, unknown-provider imports and the private
notification, and rejects Tk/Tcl and host Homebrew paths. Public framework links
and third-party/local BLAS definitions no longer cause false private-API errors.
New regressions first reproduced the provider distinction before repair.

Relocated acceptance defaults to auto on macOS through Docling's existing
AcceleratorOptions/decide_device owner. macOS artifacts must report MPS built.
A temporary Torch forward hook observes actual MPS tensor inputs during Docling
fixture parsing; an available/selected MPS device must execute model forwards.
Receipts distinguish built capability, hardware availability and observed model
inference. A headless hosted runner without GPU cannot establish local MPS
inference acceptance. No receipt claims otherwise.

Focused bundle/build/release regressions: 78 passed. The MPS capability and macOS
auto-device specifications failed before repair. Full Torch wheel build, final
native audit, relocated worker acceptance, local MPS acceptance, publication and
host release remain pending. This tooling/dependency correction changes no stored
schema or product pass criteria; host packaged startup keeps
journey-packaged-mac-startup as its primary Case. Upstream merges must requalify
the public LP64 binding declarations and exact official wheel inputs.

### Follow-up: qualification run 46409595798

The darwin-arm64 job built Torch with MPS, passed the complete native bundle
scan, and passed relocated native scanning, but failed installed-worker model
acceptance. The bundled CPython had been configured without loadable SQLite
extensions, so the existing SQLiteVecStore contract could not enable its
extension and the model task did not start. This run provides no MPS-forward
evidence and produced no qualified artifact; publication was skipped.

Inspected native owner at b9da39c648b1e54dd7ae6325b81922001da65fff:
`.github/scripts/semantic_worker_native.py::build_headless_macos_python` builds
the bundled interpreter consumed by the release builder and relocated worker.
The fix enables `--enable-loadable-sqlite-extensions` in that owner's pinned
CPython configure invocation and verifies the installed interpreter exposes
`sqlite3.Connection.enable_load_extension`. A regression covers the configure
option. SQLiteVecStore behavior and SQLite contract are unchanged; no fallback
or second store implementation is introduced.

Focused test and full darwin-arm64 qualification are pending. The next
qualification must pass relocated worker model acceptance and record actual
MPS model forwards before artifact publication or host pin changes. Upstream
merge assessment: narrow release-interpreter build configuration; revalidate
when the pinned CPython source or SQLite build changes.
