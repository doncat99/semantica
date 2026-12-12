# Build from admitted parsed sources

- Record ID: 2026-12-12-build-source-manifest
- Date / author: 2026-12-12, Codex
- Status: implemented, focused verification passed, host integration pending
- Fork base revision: fb249e509861ccc7e81acf823a26a71d3e6c0dcd
- Upstream reference: not inspected
- Related issue / PR / commits / records: OntoScience Library content storage implementation

## Reason and scope

Remote Library content is materialized for one parser operation. A build must consume the verified parsed representation after the original-file lease is released.

## Native capability assessment

- `semantic_source_artifact._load_parsed_source` verifies the parsed artifact and reader identities. The parse and bind operations verify the original material bytes.
- `semantic_publication_builder._extract_project_sources` previously recomputed the parser identity from the original path. The parsed source header already records the same processing revision.
- The native build owner is repaired in place. Parsing retains its existing source-path contract.

## Approach and actual changes

- Build sources carry identity and presentation metadata. Parser inputs retain their authorized file path.
- The builder takes its parser identity from the admitted parsed header and validates the artifact, reader, source, material, representation and processing profile.
- Native release acceptance and offline paid-result rebind and retirement tools consume the same path-free build manifest. Rebinding verifies each required parsed artifact before using its processing identity.
- The OntoScience host build request and worker validation now use the path-free manifest. Parser lease integration and the fixed native artifact remain pending. The current release artifact still requires original paths and is incompatible with the updated host build request.
- No model call or network operation is introduced. A focused regression compares the admitted processing revision with the prior path-based calculation. The native projection lifecycle tests exercise reuse of completed extraction and embedding work after a path or display-name change.

## Verification and limitations

- The new regression failed on the base contract because the build required `filePath`, then passed after the native change.
- Ten native contract, build, admission, incremental, lifecycle, and document-quality test files passed 119 tests. The source admission tests additionally passed seven tests including material, processing-profile, and artifact mismatch checks. Scheduling and extraction handoff passed 25 tests.
- A further 18-file run passed 151 tests and failed eight. Two failures used the current build manifest where the offline rebind test requires the historical path-bearing source. That fixture was corrected and both cases passed. The other six tests also failed against the clean base revision, involving outdated test doubles or expected output.
- Paid-result rebind and retirement tests passed 28 cases. One retirement test fails identically at the clean base revision because its source receipt is missing.
- A development bundle built from the snapshotted working tree passed its relocated native acceptance, including a build after its original inputs were removed. Its artifact digest is `sha256:bf6843cf01985b28619da653ce2df5042e39c95211a9363b3d2ba48018a2d199`.
- The OntoScience `createSemanticaBuildRequest` output was accepted by that real worker after parsing and removing a text original. The resulting pending publication retained the source. This focused check used a deterministic recipe and did not establish paid-result reuse.
- Parser lease integration, released artifact qualification and restart/reuse acceptance remain in progress.

## Upstream merge assessment

- Disposition: pending. Upstream has not been reviewed.
- Recheck source schema, parsed-source admission and build consumers against the incoming revision.

## Dated follow-ups

- 2026-12-12: Native and host contract changes are uncommitted working changes. The pinned OntoScience worker remains unchanged.
- 2026-12-13: The earlier parser-lease-pending status is superseded by OntoScience host commit `0c1f2ec0f`. `createSemanticaRuntime.parseProject` leases Library content through `ContentReadOwner`, materializes it for the parser operation, and releases the lease after `ensureParsedSource` completes. Publication stages the verified parsed artifact and reader index, while `createSemanticaBuildRequest` sends source identity without the original path. Parser lease integration is complete for this host path. The current OntoScience pin still identifies the old Semantica worker contract, so released-artifact qualification and pin advancement remain pending. Restart/reuse acceptance against the newly released artifact has not been run.
- 2026-12-13: Re-ran the ten affected native test files in the fork checkout. All 139 tests passed. Upstream `main` was inspected at `a71639c3b6456dce8fde70108970459f54cf42f7`; it does not contain `semantic_artifact_schema.py`, `semantic_source_artifact.py`, or `semantic_publication_builder.py`. Disposition is keep for these fork-owned changes. The upstream revision has no corresponding native worker owner to replace them.
