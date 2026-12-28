# Main integration acceptance

- Record ID: 2026-12-28-main-sync-acceptance
- Date / author: 2026-12-28 / Codex
- Status: verified in focused scope; main PR checks pending
- Isolation base: `85923c98deec64d00797663b9e096801e5062d7b`
- Main reviewed: `48e795442354aec4e9179bf978273d167dda2492`
- Upstream ancestor: `e9645391bb4c69b77ea5b841aa5653ffa0835572`
- Related: [history correction](2026-12-28-upstream-history.md)

## Reason and native assessment

The user approved correcting the scheduling test callbacks, opening an isolation
branch PR into main, validating the final combination and merging with a merge
commit. Main contains two unique semantic publication progress fixes. Merge
these into the isolation branch before testing so the PR exercises their actual
combination with upstream synchronization; preserve both histories.

Native owner is `semantic_publication_builder._build_activity` and the existing
phase-local activity callback. Main now sends `(key, delta, unit_id)`. The two
test callbacks in `test_semantic_artifact_scheduling.py` still accept only two
arguments, producing three failed cases. These same failures were reproduced
on unmerged main, not only in the integration tree. No production callback or
business semantics need changing.

## Changes and impact

Update the existing test callbacks to accept all three arguments and assert
the absent unit ID in the tested calls. Preserve retry cancellation, last paid
batch retention and no-followup assertions. No second owner, dependency change,
product/schema/profile version change, customer data or paid call is involved.

## Verification

Before correction, the main integration preview had 119 passed and 3 failed
across ten affected scheduling, extraction, embedding, capacity, typed output,
import, dependency lock and PDF ownership suites. The three failures reproduce
on unchanged main (3 failed, 14 deselected).

After correction, the same ten suites pass all 122 tests using the existing
local Python environment. `git diff --check` passes. No production source
change beyond the two main commits is needed. The main PR remote checks remain
pending; this focused result does not claim a full-suite or security pass.

## Third-party security risk decision

The user explicitly approved proceeding with the main PR and merge while
recording the previously discussed third-party findings separately. The latest
security run `52345072113` at `e6899389` fails its audit gate and reports:

- orjson 3.12.0: PYSEC-2026-4403, PYSEC-2026-4404, PYSEC-2026-4405,
  PYSEC-2026-4406.
- Pillow 13.0.0: CVE-2026-137940.

This is risk acceptance for this integration, not a passing security scan,
proof of unreachability, or an exemption added to the scanner. Preserve the
existing scanner and its visible failed result. Reassess when dependency fixes
are available. A new PR scan must be reported using its actual findings.

## Upstream merge assessment

Keep the main publication progress owner and adapt its existing tests. Use
Merge commit for the PR into main so upstream ancestry remains intact. Main
publication and downstream immutable native artifact qualification remain
separate from this source integration; no App release is requested here.
