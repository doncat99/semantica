# Required report evidence admission

## Native assessment

Inspected fork revision e3298f1ff6fc. Native owner:
`CommunitySummarizer._pack_context`, `summarize_evidence`, and
`summarize_community` in `semantica/kg/community_summarizer.py`.
The publication builder delegates report generation to this owner.
The required-evidence preflight currently uses the optional 35 percent evidence
allocation, and rejects otherwise admissible evidence before generation.

## Plan

Repair the existing packer so required evidence receives the available context
before optional graph context. Use the same policy in planning and generation.
Preserve the full evidence, fixed request envelope, and scoped citation checks.
No product, schema, customer-data, or paid-result identity changes.

## Verification

Pending. Reproduce false rejection at the native owner, exercise actual prompt
generation, then inspect the failed App input without modifying user data.
This record does not claim App acceptance or artifact qualification.

## 2027-01-01 User decision and implementation correction

The initial proposed allocation change was rejected before publication.
The user explicitly retained the native 35 percent evidence allocation and
authorized excluding overflow from this report, without deleting stored facts.

Removed the fork's `summarize_evidence` exhaustive batching/preflight wrapper.
The publication builder now calls native `summarize_community` once per target.
Native evidence packing keeps the 35 percent share, skips oversized entries,
and can admit later smaller entries. Schema, request envelope, output reserve,
and ten percent input uncertainty buffer remain accounted for before packing.
Citation validation sees only evidence actually included in the final prompt,
after the native prompt trimming step. Logs record admitted/omitted counts only.
If no support fits, no model call or empty report adoption occurs; report
omission is logged and completed extraction remains available for publication.
This is representative report coverage, never exhaustive source coverage.

Affected owners/callers: `CommunitySummarizer._pack_context`, `_call_llm`,
`semantic_publication_builder._grounded_explanation`, `_explanation_reports`.
Deleted owner: `CommunitySummarizer.summarize_evidence`.
No migration, original-data cleanup, or paid-result invalidation is required.

Acceptance mapping: OntoScience `capability-knowledge-summary`, primary owner
`journey-knowledge-summary`. Delta: update supporting report-admission specs;
preserve citation integrity and existing result reuse. No product Case execution
or released-artifact acceptance has been claimed.

## Verified results

Focused report selection: 108 passed in 4.81 seconds, covering native report
packing, builder admission, target residency, citation rejection, and product
adoption. No whole-repository suite was run.

Then strengthened the existing subprocess recovery test to use the real native
report builder and typed provider through an isolated local HTTP model/product
fixture, instead of replacing `_grounded_explanation`. This test passed in
1.98 seconds: oversized evidence omitted, smaller support cited, 8192 output
reservation preserved, serialized request within the 7372 input allowance for
the 16384 context configuration, product adopted before process exit, restart
reused the report with exactly one total model request, altered stored grounding
rejected without a replacement model request.

Unchanged budget coordination: context less reserved output, then ten percent
uncertainty buffer; subtract serialized envelope/schema and fixed instructions;
native packer allocates 35 percent of remaining context to evidence with its
attached fact metadata. Other native graph sections use the remaining budget.
The serialized-payload count remains a conservative byte-based planning bound,
not a claim to measure the provider's actual token count.

No real customer data was mutated and no paid provider was called. Source-level
and local subprocess evidence is verified; native artifact, App packaging,
primary Auto Test Case and change-verification execution remain unverified.

## Upstream assessment

Adapt: preserve native packing and repair required-evidence admission in place.
