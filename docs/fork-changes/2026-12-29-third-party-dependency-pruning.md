# Remove unused third-party runtime roots

- Date: 2026-12-29.
- Status: verified in the focused dependency/build scope; native artifact not qualified.
- Fork base revision: `054997fc481eda3783dcdfebecb64939ad0d752c`.
- Upstream reference: no new upstream merge inspected.
- Related: [embedded CPython pruning](2026-12-29-runtime-build-input-pruning.md).

## Reason and scope

Continue slimming the 138 third-party distributions inventoried in the embedded
darwin-arm64 runtime. Keep runtime and models embedded. This change removes
unused dependency declarations; it does not delete files from an installed App,
remove functioning model/document features, or replace their native owners.

## Native capability assessment

- `pyproject.toml::project.dependencies` owns the direct requirements.
- `semantica/utils/logging.py` uses standard-library logging, including rotation,
  performance and error reporting. No production import or call of `loguru` or
  `structlog` exists in Semantica, its integrations or MCP package.
- The 15 config owners exercised by `tests/test_toml_config_loading.py` use
  standard-library `tomllib`. The third-party `toml` declaration is obsolete.
- Native workers install `.github/requirements/semantic-worker-*.lock` with
  `--no-deps`; therefore changing only the project declaration is insufficient.
- The earlier 138-package inventory records no external installed AST import
  consumer for the logging packages. External `toml` references are optional
  Hugging Face FastAI and Pydantic v1 mypy paths; neither FastAI nor mypy belongs
  to the embedded worker. This is evidence for these three removals, not a rule
  permitting removal of packages absent from one execution trace.

## Approach and actual changes

- Remove `loguru`, `structlog` and `toml` from core requirements (19 to 16).
- Regenerate all seven CPU/CUDA/DirectML worker locks with pinned uv 0.13.7.
  Preserve every remaining package/version/URL. Windows additionally loses
  `win32-setctime`, whose sole worker parent was `loguru`.
- Regenerate `uv.lock`, `requirements-ci.txt`, base/explorer/open-ontologies
  requirements. Universal/CI locks correctly retain `loguru` because the
  optional FastEmbed feature uses it; it is absent from the embedded worker.
- Update the existing core-dependency expectation; add worker-lock regressions.
  Run the CLI subprocess with all three removed modules blocked, exercising
  actual import and logging startup. Existing TOML tests already block both
  third-party TOML parsers.
- No new owner, compatibility path, package/product version, persisted contract
  or user-profile write. No host source/pin change in this batch.

## Verification and limitations

- Red specification: eight failures (core declaration plus seven worker locks).
- Focused regression: **87 passed** across `test_issue_1513_slim_core.py`,
  `test_dependency_lock_integrity.py`, `test_toml_config_loading.py`,
  `cli/test_json_stdout_logging.py`, and `test_semantic_worker_release.py`.
  One existing `datetime.utcnow` deprecation warning.
- `uv lock --check`: passed with uv 0.13.7.
- Wheel build: passed with the declared isolated build requirements. Initial
  no-isolation attempt lacked setuptools; offline isolation lacked the pinned
  wheel archive. Using the normal isolated build resolved those environment
  prerequisites without changing package requirements or the developer venv.
  This checks Python packaging and metadata, not rebuilt Explorer UI assets.
- The new wheel's `Requires-Dist` was evaluated against all inventoried installed
  metadata under Darwin/arm64/Python 3.12 and `semantic-worker`, recursively
  propagating extras. **135 third-party packages remain reachable; zero missing
  or incompatible requirements and zero orphaned packages.** All seven lock
  diffs contain only the named removals and comment changes, no survivor updates.
- The removed files total **528,965 logical bytes (0.53 decimal MB)** in the
  earlier installed inventory. This is a baseline payload estimate, not a newly
  measured native artifact/App or compressed-installer reduction.
- Evidence: shared developer runtime
  `runs/semantica-dependencies/2026-12-29T10-03-03.955Z-1cdea687/` contains
  `verify_dependency_closure.py`, `dependency-closure.json` (all 138 package
  decisions, source references, active parents and seven lock comparisons),
  and the metadata-validation wheel. Baseline inventory source is explicitly
  `5b41dc80d68eda0731f594d0250704506540c9a2`.
- Auto Test delta: `no-case`, dependency-only reduction with unchanged product
  behavior and acceptance criteria. Native worker release acceptance is still
  the artifact qualification owner. No baseline promotion.
- Full native acceptance, other-platform runtime execution, immutable release
  publication, host pin integration and new App measurement were not run in this
  batch. The previous slimming batch's native-acceptance timeout is unresolved.

## Remaining 135 packages

Reachability proves a dependency closure, not that every file is useful.
The next conditional groups remain retained with explicit real consumers:

| Group | Earlier payload bytes | Consumer requiring resolution before removal |
| --- | ---: | --- |
| polyfactory + Faker | 9,360,159 | Docling extraction VLM Pydantic-template serialization |
| hf-xet | 8,170,561 | Hugging Face Hub transfer implementation and metadata contract |
| kernels + tomlkit | 5,665,339 | Transformers hub-kernel initialization/configuration |

These five distributions total 23,196,059 bytes, but are not proven removable
from a functioning dependency contract. This batch does not bypass their
Requires-Dist metadata with directory deletion, `--no-deps` or fake packages.
Torch, SciPy, Transformers, PyMuPDF, ONNX Runtime, Docling parsing and
scikit-learn retain documented document/OCR/inference/query consumers. Their
absence from chat-model calls is not evidence they are unused by the worker.

## Upstream merge assessment

Disposition: keep unless upstream supplies a concrete runtime consumer for a
removed dependency. Recheck `pyproject.toml`, all config and logging owners,
third-party metadata parents and locks after upstream merges. A newly introduced
consumer must have its actual requirement restored and qualified in its owner;
do not blindly restore the former core list or weaken the product regressions.
