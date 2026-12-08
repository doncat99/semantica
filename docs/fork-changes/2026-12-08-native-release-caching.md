# Native worker release caching

- Record ID: 2026-12-08-native-release-caching
- Date / author: 2026-12-08 / OntoScience maintainers
- Status: verified-in-stated-scope
- Fork base revision: `e6647a3711c8df77c29b5f443f67264aec77a1fe`
- Upstream reference: not inspected for this fork-specific workflow
- Related run: [native release baseline](https://github.com/doncat99/semantica/actions/runs/48013353160)

## Reason and scope

The macOS job spent 9m57s preparing native inputs, including rebuilding the
pinned CPython and SQLite sources. The release workflow took 43m18s overall.

## Native capability assessment

`.github/scripts/semantic_worker_native.py::prepare` already owns native input
preparation for the release workflow. Reuse its existing source build and probe
logic with a verified cache hit. The relocated worker acceptance remains the
release gate.

## Approach and actual changes

- Cache the macOS runtime and its source receipt together. The restore key binds
  the native input lock, builder and workflow.
- Check the source receipt and runtime capabilities before reuse. Rebuild from
  the pinned sources when reuse fails.
- Enable the uv dependency cache. This changes CI only, with no product
  version, dependency version, worker protocol or stored data changes.

## Verification and limitations

- `uv run --no-project --with pytest pytest -q tests/test_semantic_worker_native_download.py`
  covers the source receipt and native input preparation.
- `actionlint .github/workflows/semantic-worker-native.yml` and
  `git diff --check` check workflow syntax and patch formatting.
- The baseline passed on all three targets. It predates this change. Hosted
  cache-hit timings and relocated acceptance with a restored runtime are pending.

## Upstream merge assessment

Pending an upstream merge. No upstream revision was reviewed. Retain the
fork-specific cache while its native input builder and acceptance remain in use.
Recheck both cold and warm runs after changes that affect those owners.

## Dated follow-ups

Record hosted qualification and cache-hit measurements here when available.
