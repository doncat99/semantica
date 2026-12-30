# Remove remaining reviewed precompiled extension resources

- Inspected revision: `2f4bfa80`; existing dependency-audit/ONNX drafts excluded.
- Status: verified in the local qualification scope recorded below.

## Native owner and scope

`semantica/bundle.py::prune_worker_runtime`, called by `build_bundle`, remains
the sole build-time pruning owner. The previous batch left scikit-learn C/C++
sources and Tempita Cython templates, httptools Cython inputs, MarkupSafe and
websockets extension sources, and reviewed Rust-extension type stubs installed.
The worker executes their precompiled extensions. scikit-learn's
`_build_utils/tempita.py` consumes the templates only for source builds.
The installed Tokenizers, PyOxiGraph and Pydantic Core Python modules do not
load their `.pyi` files; their shared libraries and Python modules remain.

Extend the existing reviewed-package selector. Limit scikit-learn C/C++ headers
and sources to `svm/src` and `utils/src`, and Tempita removal to Cython/C/C++
template suffixes. Exact MarkupSafe/websockets sources are reviewed separately.
Keep licenses/notices, metadata, `py.typed`, unknown packages, datasets,
NumPy f2py resources, Rtree include files and Torch/Torchgen JIT templates.
Rtree exposes `finder.get_include`, so its headers are outside this removal.
Faker, hf-xet and ONNX Runtime remain untouched.

## Verification and delivery boundary

Add POSIX/Windows-layout regression for exact removal, retained runtime/build
resources, audit reasons and idempotence. Then run the bundle tests, build the
unchanged-version wheel, and qualify an isolated clone of the previous passed
runtime with actual extension probes and complete native worker acceptance.
No real profile writes or paid/external model requests are planned.

Auto Test delta: `no-case`, build-only payload change with unchanged product
behavior. Primary artifact gate: `.github/scripts/semantic_worker_acceptance.py`;
focused bundle tests and direct extension operations are supporting evidence.
No hard gate or baseline change. Publication, host pin/App packaging and
other-platform runtime execution are outside this local qualification.

## Upstream merge assessment

Recheck resource consumers after dependency updates. Keep one pruning owner;
do not turn these targeted selectors into global source/stub deletion or remove
runtime compilation resources merely because their names resemble build inputs.

## Final local result

- New specification: two expected failures before implementation (POSIX and
  Windows directory layouts). Complete `tests/test_bundle.py`: **59 passed**.
- Unchanged-version wheel build passed. Existing setuptools license metadata
  deprecation warnings are unrelated. No product/data-contract revision changed.
- Isolated macOS arm64 extension operations passed: SVC/LinearSVC, decision tree,
  neighbors, KMeans, MurmurHash, pairwise distances, BPE training/encoding and
  serialization round trip, PyOxiGraph SPARQL, Pydantic validation/schema and
  rejected invalid input, httptools HTTP parsing, MarkupSafe escaping and native
  WebSocket masking. Native image audit and immutable inventory sealing passed.
- Complete native worker acceptance passed. Parser outputs, admission checks,
  semantic build/query/receipts, fresh-process reopen, native Explorer and MPS
  validation match the prior qualified reference's semantic fields. Model calls
  use the existing deterministic loopback relay, not live external providers.
- All **320** official ONNX Runtime inventoried files remain unchanged.

| Package | Removed files' logical bytes |
| --- | ---: |
| scikit-learn | 656,026 |
| Tokenizers | 149,826 |
| PyOxiGraph | 82,274 |
| Pydantic Core | 45,932 |
| httptools | 27,718 |
| websockets | 6,022 |
| MarkupSafe | 4,368 |
| Total, 61 files | 972,166 |

The immutable manifest payload decreased from 1,224,994,731 to 1,224,023,266
bytes: **971,465 bytes net (0.97 decimal MB)**. Source/entrypoint/installation
metadata differences account for the 701-byte offset from removed-file bytes.
This is a sequential comparison against the prior passed pruning fixture,
not an installer/App measurement or a sum of independent historical baselines.

Evidence root:
`/Users/huangdon/Documents/OntoScience-od-dev-runtime/runs/semantica-wheel-resources/2026-12-29T13-41-45.894Z-40a166d0/`.
`prune.json.gz` records file ownership/removal reasons; `extension-probes.log`,
`native-audit.log`, `acceptance.json` and `report.json` record verification.
Wheel SHA-256:
`0130fcfe70e15bba85e63c4dfdde9a263df011bda3e5ad2234b6410edfc1a283`.
The initial scratch probe had a nested-string escaping error before executing
any operations; corrected it and explicitly resumed after the completed prune.
The passing probes, audit, seal and acceptance ran against that same candidate.

Qualification reused the previous fixture's dependencies/models/build reports
(including the older Docling fork baseline), not the latest lock's full native
rebuild. Its new pruning audit is the external `prune.json.gz`; this scratch
qualification does not rewrite the fixture's historical build-time audit.
The current wheel also sees an existing, unchanged deptry configuration draft;
it introduces no runtime requirement and is outside this source delta.
Publication, host pin integration, new App measurement, host change-verification
and actual Windows/Linux execution were not run. Unit layout coverage is not
cross-platform execution. No baseline promotion or profile mutation occurred.
2026-12-30: included in the user-requested source commit and push; publication
and consumer pin integration remain separate from this source delivery.
