# Upstream Security and Python Floor Updates

- Record ID: 2026-12-01-upstream-security-upgrades
- Date / author: 2026-12-01 / Codex
- Status: verified-with-limitations
- Fork base revision: `faefb9e97c39b4209e78ed80070f7622461636ee`
- Upstream reference: `a71639c3b6456dce8fde70108970459f54cf42f7`
- Related issue / PR / commits / records: upstream commits `8d410b5e`, `f191b5a8`, `58097eb7`, `d0f1dd8f`, `c9ac9c6f`, `e22bdd24`, `4d83266c`

## Reason and scope

Apply the reviewed Python support floor and dependency/security upgrades from
upstream. Python 3.11.0-3.11.4 is no longer supported; the minimum is 3.11.5.
Explorer import replacement and MCP graph refresh remain deferred for product
behavior review. No Explorer or MCP behavior is changed here.

## Native capability assessment

- Existing owner and inspected files/symbols: `pyproject.toml` defines
  `requires-python`, `semantica/cli.py::_python_version_check` enforces the
  runtime policy, and `.github/requirements/` contains the install, scan and
  worker lockfiles.
- Actual callers / config / exports / tests / recent removals checked: CI
  install matrix, Docker image, CLI support-policy tests, security scan
  workflow, and all six semantic-worker platform lockfiles.
- Decision: update existing support policy and dependency locks in place.
- Evidence no second implementation is introduced: no new runtime owner,
  compatibility path, or package resolver is added.

## Approach and actual changes

- Changed files and why: project metadata, runtime Python check and tests,
  documentation, CI matrices, Docker system package, hash-locked requirements,
  and `uv.lock` are updated for the selected upstream security changes.
- Contract / consumer / stored-data impact and migration or deletion targets:
  Python 3.11.0-3.11.4 now fails the CLI policy; no persisted data is affected.
- Model / network / dependency / cost impact: OpenTelemetry, Google ADK,
  oauthlib, soupsieve, wcmatch, uv, and Docker zlib dependencies are updated.
- Planned but not implemented: Explorer `replace` and MCP graph-file refresh
  await product behavior discussion.

## Verification and limitations

- Commands and results:
  - `python -m pytest -q tests/test_python_support_policy.py tests/test_pyproject_extras.py`: 22 passed.
  - `/tmp/semantica-uv0137/bin/uv lock --check`: passed (uv 0.13.7).
  - Re-resolved `requirements-ci.txt` with the CI command and compared its locked version set: passed (409 packages).
  - `python -m pytest -q tests/test_semantic_worker_release.py tests/test_python_support_policy.py tests/test_pyproject_extras.py`: 48 passed, 1 failed because the local interpreter lacks the `sqlite-vec` package required by the worker artifact acceptance test. The test reaches the worker and reports this missing local dependency; it is not a source assertion failure.
  - Checkov lock: targeted soupsieve pin and hashes now match upstream 4.1.1;
    full re-resolution was not adopted because it proposed unrelated
    transitive changes.
  - Security-scan tools lock: the targeted `wcmatch==11.2`,
    `bracex==3.2.4`, and OpenTelemetry fixes are present. Re-running its
    recorded compile command on 2026-12-01 produces unrelated newer
    transitive pins (including protobuf, pydantic, Starlette and uvicorn),
    so full lock freshness does not pass; those updates were not folded into
    this security-only change.
  - `open-ontologies-extra.txt` freshness: still differs by seven transitive
    packages (`cloudpickle`, `grpcio`, `joblib`, `narwhals`, `pyarrow`,
    `scikit-learn`, `threadpoolctl`). This is a pre-existing separate lock
    drift and was not changed as part of the upstream security selection.
  - `git diff --check`: passed.
- Checks not run and why: platform-native build and Windows/macOS worker
  runtime tests require their respective runners.
- Known risks / unresolved questions: generated `uv.lock` movement includes
  Docling and worker-related updates alongside advisory fixes; confirm each
  change is explained by the reviewed upstream security updates and fork pins.
  Native worker builds and OntoScience artifact qualification have not run.

## Upstream merge assessment

- Disposition: adapt the selected security and Python-floor commits; defer
  Explorer replacement and MCP graph refresh pending product review.
- Incoming upstream revision reviewed: `a71639c3b6456dce8fde70108970459f54cf42f7`.
- Overlapping native owners / likely conflicts: custom Docling source URLs and
  native worker locks are fork-specific and must remain intact.
- Conditions to retain, adapt or remove this change: retain after lock
  freshness and focused test results are recorded.
- Required consumer/regression checks after merge: Python policy tests,
  `uv lock --check`, CI requirements freshness, and worker lock review.

## Security hit assessment

The security changes are not all the same kind of exposure. The exact
OntoScience release pin is `a60928eef9ea4ffe01e6540a9e5c07d3c9efe5b6`; its
local Darwin bundle manifest has the same source revision and records the
installed package inventory.

| Finding | Fork base / pinned source | Built artifact evidence | Classification |
| --- | --- | --- | --- |
| `soupsieve` CVE-2026-126190 / CVE-2026-126192 | `requirements-ci.txt`, `uv.lock`, benchmark and Checkov locks, plus the Darwin/Linux/Windows standard worker locks pin `2.9.2`. The three CUDA/DirectML worker locks pin `3.0.4`. The advisories are fixed by `4.0.0` and `2.10.0` respectively; upstream selected `4.1.1`. | The local Darwin release manifest and installed package inventory both show `2.9.2`. | Confirmed runtime hit for the local Darwin artifact; also hit in CI and static-analysis environments. Standard Linux/Windows worker locks are affected, but their release bundles were not locally available to inspect. CUDA/DirectML lock versions are above both fixes. |
| OpenTelemetry GHSA-xcq7-p3pf-p88h / CVE-2026-114603 | `requirements-ci.txt` and `uv.lock` pin `1.43.0`, below the fixed `1.45.1`. Worker locks are `1.45.1` on standard targets and `1.45.2` on accelerator targets. | The local Darwin bundle has `1.45.1`. | CI/environment hit in the general locks; no hit in the inspected built artifact or worker locks. |
| Tornado | `uv.lock` pins `6.5.10`, which is below the fixes for CVE-2026-115927 / CVE-2026-116577 / CVE-2026-116578. `requirements-ci.txt` pins `6.6`; upstream's later security commit says this version is still flagged by the audit and upgrades it to `6.6.1`, but that commit does not identify the later advisory. | Tornado is absent from the local Darwin bundle inventory and all six worker locks. | Development/CI lock hit only; not present in the inspected artifact. |
| `oauthlib` GHSA fixes | `uv.lock` pins `4.0.0`; upstream moves the override to `4.0.1`. | `oauthlib` is absent from the local Darwin bundle inventory. | Locked dependency exposure; not present in the inspected artifact. |
| `wcmatch` / `bracex` | The dedicated security-scan lock pins `8.5.2` / `3.0.1`; upstream moves them to `11.2` / `3.2.4`. | Neither package appears in the local Darwin bundle inventory. | Scanner-tool environment only; not a product runtime dependency. |
| Docker `zlib1g` | The Dockerfile's security-upgrade layer did not include `zlib1g`; upstream adds it for CVE-2026-76844 / CVE-2026-85091. | No built Docker image inventory was available for this review. | Docker build image is in scope; confirm the rebuilt image's resolved Debian package version after applying the change. |

The upstream `minimatch` lock update does not appear to be a current hit at
the pinned Semantica revision: its `explorer/package-lock.json` already pins
`11.0.8`. The local release manifest is available only for Darwin, so this
review does not claim installed-package proof for the Linux or Windows
bundles. The source lockfiles are the evidence for those targets.

### Priority decision

Move `soupsieve` back into bugfix priority because a released OntoScience
artifact contains the affected `2.9.2` version. Apply the associated pin
through the existing generated lock owners, including all standard worker,
benchmark and Checkov locks. Also clear the general `requirements-ci.txt` /
`uv.lock` findings for OpenTelemetry, Tornado and oauthlib, and the dedicated
security-scan tool findings; these are real locked-environment hits, but they
are not evidence that those packages ship in the inspected runtime bundle.
Include the Docker `zlib1g` layer change and verify its resolved image
inventory. The accepted Python 3.11.5 floor is required for the selected
patched Soupsieve release. Explorer `replace` and MCP graph refresh remain
product-contract decisions, unrelated to this security triage.

## Dated follow-ups

- 2026-12-01: user approved Python 3.11.5 as the minimum supported version.
- 2026-12-01: Python policy tests, uv lock check, and main CI requirements
  freshness passed. The Open Ontologies lock has seven unrelated freshness
  differences; Checkov received only the reviewed targeted pin update. The
  pinned Darwin bundle inventory confirms `soupsieve==2.9.2` and
  `opentelemetry-api==1.45.1`. Linux/Windows bundle inventories and a rebuilt
  Docker image inventory were not available locally.
- 2026-12-01: final focused validation passed Python support policy, extras
  contract, `uv.lock`, and main CI lock freshness checks. One worker release
  acceptance test remains unverified locally because `sqlite-vec` is absent.
  The security-scan lock keeps targeted `wcmatch`, `bracex`, and OpenTelemetry
  fixes without accepting unrelated transitive lock movement. Explorer import
  replacement and MCP graph refresh remain the only deferred upstream changes.
