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
