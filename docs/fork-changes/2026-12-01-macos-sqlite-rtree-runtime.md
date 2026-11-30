# macOS SQLite R*Tree runtime qualification

- Status: implemented locally; a fresh macOS native qualification run is still
  required before any artifact is considered publishable.
- Failure reproduced: relocated worker acceptance reached
  `semantic_document_reader.py::write_reader_artifact` and failed with
  `sqlite3.OperationalError: no such module: rtree_i32`.
- Native owner inspected: `.github/scripts/semantic_worker_native.py::build_loadable_sqlite`.
  The existing document reader and context owners already use SQLite's native
  `rtree_i32` module; no alternate index implementation is introduced.
- Root cause: the pinned SQLite source was built with loadable-extension
  support, but without `SQLITE_ENABLE_RTREE`. Checking the Python extension API
  did not prove the SQLite module required by the reader indexes.
- Implementation: inject `-DSQLITE_ENABLE_RTREE` into the canonical SQLite
  build environment and qualify both the installed SQLite CLI and the installed
  CPython runtime by creating an `rtree_i32` virtual table. The existing
  loadable-extension symbol check remains in place.
- Regression evidence: `pytest -q tests/test_semantic_worker_native_download.py`
  passes (5 tests), including the compile-flag and runtime probe assertions.
- Limitations: macOS CI must still rebuild, relocate, and run the complete
  worker acceptance. The Office adapter warnings in that acceptance remain the
  documented capability outcome when the optional Office runtime is absent;
  they were not the process failure.
- Upstream merge assessment: fork-local macOS release tooling correction;
  no upstream merge requested.
