# Restore native fixed-window knowledge extraction

- Record ID: 2026-12-30-native-fixed-window-extraction
- Date / author: 2026-12-30 / Codex
- Status: verified-in-stated-scope
- Fork base revision: 3b227f867cf0937e7f1824da60a86a7ee20af07b
- Upstream reference: local upstream/main e9645391bb4c69b77ea5b841aa5653ffa0835572
- Related record: 2026-12-30-remove-byte-token-admission.md

## Reason and scope

The host extraction layer duplicated native scheduling and expanded failed
requests into nested work trees. Byte/token confusion and evidence closure
expansion could keep splitting text while retaining the same large context.
The approved replacement is native extraction over at most 4096 Unicode
characters, zero overlap, and configurable native concurrency. No LangExtract.

## Native capability assessment

- Split owner: split/splitter.py::TextSplitter and split/methods.py::split_recursive.
- Execution owner: semantic_extract/methods.py::_extract_entities_chunked,
  extract_entities_llm, extract_relations_llm. The existing ThreadPoolExecutor
  is reused, with bounded submission and hooks for durable native adoption.
- Grounding/paid acceptance owner: semantic_extract/grounded_window.py and
  triplet_store/extraction_records.py. No second result store was added.
- Callers inspected: semantic_publication_builder.py::_extract_project_sources,
  _extract_window, semantic_document_context.py and semantic_document_reader.py.
- Native windows and helpers are tested directly as well as through the builder.
  Native entity/relation errors no longer halve and resubmit input windows.

## Approach and actual changes

- Native TextSplitter supports lossless whitespace preservation with exact source
  coordinates. The builder projects its ranges, rather than implementing splitting.
- The native chunk pool accepts preplanned jobs and completion hooks, propagates
  contextvars, bounds outstanding work to max_workers, and drains active results
  on failure. Entity/relation extraction and grounded acceptance stay native.
- Deleted the adaptive capacity learner, response-driven text/context splitting,
  recursive extraction task executor, dynamic depth budgets and duplicate outer
  extraction retries. Embedding's separate scheduler is outside extraction scope.
- One fixed root per window records attempts and native completion references.
  The existing persisted contract and revision remain unchanged. Successful
  entities survive a relation failure; only the unfinished native stage resumes.
- Evidence queries select overlapping scalars plus required headers, captions
  and notes, excluding whole-page/table expansion. Quote hydration clips to the
  actual source window while preserving original coordinates.
- Flat progress uses durable fixed roots, including initial completed windows.
  Diagnostic failures retain the exact task/source/window and original cause.
- Completed historical windows remain reference-only reusable. Unfinished
  nonfixed trees report NON_FIXED_WORK_PLAN before calls, preserve data and need
  explicit offline reconciliation. No automatic customer-data rewrite occurs.
- Offline evidence readmission helpers remain solely for the existing explicit
  maintenance owner; they are not called by the current extraction executor.
- Retired adaptive-execution tests are replaced by fixed-window failure,
  nonempty semantic result, configurable concurrency and process-restart tests.
  Offline maintenance tests and paid-result completeness assertions remain.
- No product/package/schema/profile version increment, real profile mutation,
  external model call, or artifact pin change. Existing unrelated dependency
  audit/bundle working-tree changes are excluded from this work.

## Verification and limitations

Focused source checks: 151 affected builder/window/evidence/budget tests and
52 native grounding/provider regressions passed. The installed-owner extraction
qualification script now covers two 4096-character windows, failure during
relations, resume in a fresh process, and a further no-call completion reuse.
Its existing acceptance/adoption crash scenarios, topology maintenance and
budget-readmission checks also passed with isolated temporary stores.
The fixed scenario observes native bounded grounding retries; it never changes
window size and never repeats accepted entities or completed windows.

Whole-repository tests are prohibited by the current user instruction.
Separate-process fixtures simulate provider responses; they do not prove a
real-model extraction or packaged App acceptance. Immutable native release
and App qualification remain separate delivery gates.

## Upstream merge assessment

- Disposition: adapt. Preserve native splitter, extraction and pool ownership.
- Incoming upstream revision: only the local reference above was inspected.
- Likely conflicts: methods.py native chunk helpers and TextSplitter options.
- Recheck bounded concurrency/context propagation, exact Unicode coordinates,
  typed failure, successful sibling drain, native receipts and restart reuse
  after merging; do not restore adaptive task-tree execution.

## Dated follow-ups

2026-12-30: focused source and isolated extraction qualification passed; an
empty native subtree is correctly treated as a new window, successful active
siblings are accepted before surfacing failure, and restart progress starts
from durable completions. Artifact and App acceptance have not been performed.
This record makes no packaged runtime success claim.
