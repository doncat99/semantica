"""Bound located context while preserving complete structural evidence."""
from types import SimpleNamespace

import pytest

from semantica import semantic_publication_builder as pipeline


def cell(row, col, *, header=False, section=False, quote=None):
    return {"ref": f"#/tables/0/r{row}:c{col}", "table_id": "table:0", "cell": f"r{row}:c{col}",
            "start": None, "end": None, "page": 1, "quote": quote or "value" * 80,
            "structure": {"start_row_offset_idx": row, "end_row_offset_idx": row + 1,
                          "column_header": header, "row_section": section,
                          "captions": [{"$ref": "#/texts/0"}], "footnotes": [{"$ref": "#/texts/1"}]}}


def contexts():
    notes = [{"ref": f"#/texts/{i}", "start": i, "end": i + 1, "page": 1,
              "quote": "USD millions" if i == 0 else "Restated figures", "structure": {}} for i in range(2)]
    return notes + [cell(0, c, header=True) for c in range(3)] + [cell(1, 0, section=True)] + [
        cell(r, c) for r in range(2, 25) for c in range(3)]


class NativeUnitFixture:
    """Test double for the native index's row-unit query contract."""
    @property
    def reader(self):
        return self

    def context_units(self, start, end):
        records = list(self.context_addresses(start, end))
        for record in records:
            if not record.get('cell'):
                yield iter([record])
        for row in sorted({record['structure']['start_row_offset_idx'] for record in records
                           if record.get('cell') and not record['structure'].get('column_header')
                           and not record['structure'].get('row_section')}):
            yield iter([record for record in records if not record.get('cell')
                or record['structure'].get('column_header') or record['structure'].get('row_section')
                or record['structure']['start_row_offset_idx'] <= row < record['structure']['end_row_offset_idx']])



@pytest.fixture(autouse=True)
def native_query_test_double(monkeypatch, request):
    # Scheduler fixtures below intentionally use 80/1000-byte capacities and
    # mock extraction. Keep their wire estimator in that fixture's units;
    # separate preflight specs exercise the real prompt/schema/envelope.
    if not request.node.name.startswith('test_preflight_'):
        monkeypatch.setattr(pipeline, '_entity_request_size',
            lambda relay, spec, formula, text, context: 0)
    from semantica import semantic_document_context as query
    native = query.iter_source_context_units
    def units(reader, *, start, end):
        if isinstance(reader, NativeUnitFixture):
            yield from reader.context_units(start, end)
        else:
            yield from native(reader, start=start, end=end)
    monkeypatch.setattr(query, 'iter_source_context_units', units)


def test_large_context_preserves_rows_headers_notes_and_every_ref():
    context = contexts()
    batches = list(pipeline._extraction_context_batches("AEP report", context, max_bytes=6_000))
    assert len(batches) > 1
    assert {r["ref"] for batch in batches for r in batch} == {r["ref"] for r in context}
    required = {r["ref"] for r in context[:6]}
    for batch in batches:
        assert pipeline._context_size({"text": "AEP report", "structure": batch}) <= 6_000
        refs = {r["ref"] for r in batch}
        if any(r.get("cell") for r in batch):
            assert required <= refs
        for row in range(2, 25):
            row_refs = {f"#/tables/0/r{row}:c{c}" for c in range(3)}
            assert not refs.intersection(row_refs) or row_refs <= refs


def test_small_context_keeps_exact_checkpoint_input():
    context = contexts()[:6]
    assert list(pipeline._extraction_context_batches("report", context, 6000)) == [context]


def test_context_admission_encodes_each_record_once_not_each_growing_prefix(monkeypatch):
    context = [dict(ref=str(i), quote='漢😀"\\\n' * 30) for i in range(200)]
    encode = pipeline._context_size
    visited = 0
    def observe(value):
        nonlocal visited
        if isinstance(value, dict) and 'structure' in value:
            visited += len(value['structure'])
        elif isinstance(value, dict) and 'ref' in value:
            visited += 1
        return encode(value)
    monkeypatch.setattr(pipeline, '_context_size', observe)
    expected_bytes = encode(dict(text='report', structure=context))
    assert list(pipeline._extraction_context_batches('report', context, expected_bytes)) == [context]
    assert visited <= len(context)
    assert len(list(pipeline._extraction_context_batches('report', context, expected_bytes - 1))) > 1


def test_indivisible_row_has_typed_nonretryable_local_failure():
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        list(pipeline._extraction_context_batches("report", [cell(0, 0, quote="x" * 9_000)], max_bytes=2_000))
    assert failure.value.code == "EXTRACTION_CONTEXT_BUDGET_EXCEEDED"
    assert failure.value.retryable is False
    assert failure.value.diagnostic["limitBytes"] == 2_000


def test_batched_window_keeps_local_entity_ids_and_relation_endpoints_disjoint(monkeypatch):
    from semantica.semantic_extract.types import Entity, Relation
    context = contexts()
    monkeypatch.setattr(pipeline, "_window_grounding_context", lambda *_: context)
    calls = []
    def extract(text, relay, spec, item, context, formula_semantics, *, references_only=False):
        assert references_only is False
        assert formula_semantics is False
        calls.append(context)
        a = Entity("AEP", "ORG", 0, 3, metadata={"mention_id": "a"})
        b = Entity("report", "CONCEPT", 4, 10, metadata={"mention_id": "b"})
        return {"entities": [a, b], "relations": [Relation(a, "describes", b, metadata={
            "subject_id": "a", "object_id": "b", "supporting_refs": [context[-1]["ref"]]})]}, [len(calls)], len(calls) == 1
    monkeypatch.setattr(pipeline, "_extract_window_context", extract)
    extracted, receipts, restored = pipeline._extract_window("AEP report", SimpleNamespace(context_window_tokens=7000, max_output_tokens=1000), None, [], (0, 10, "AEP report"))
    assert len(calls) > 1 and len(receipts) == len(calls)
    ids = [entity.metadata["mention_id"] for entity in extracted["entities"]]
    assert len(ids) == len(set(ids))
    assert all(r.subject.metadata["mention_id"] in ids and r.object.metadata["mention_id"] in ids for r in extracted["relations"])
    assert not restored


def test_spanning_row_label_is_repeated_without_joining_the_whole_table():
    context = contexts()
    label = cell(2, 0, quote="Scope 1 emissions")
    label['structure']['end_row_offset_idx'] = 25
    context = [label if r['ref'] == label['ref'] else r for r in context]
    batches = list(pipeline._extraction_context_batches("report", context, max_bytes=6_000))
    for batch in batches:
        if any(r.get('table_id') and r['structure'].get('start_row_offset_idx', 0) >= 2 for r in batch):
            assert label in batch


def test_interrupted_evidence_batches_restore_completed_passes(tmp_path, monkeypatch):
    from tests.artifact_helpers import stub_native_provider
    from tests.test_semantic_artifact import _request
    from tests.artifact_helpers import native_extraction_owner
    from semantica.semantic_artifact_schema import SemanticArtifactBuildRequest
    context = contexts()
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: context)
    source = tmp_path / "source.txt"
    source.write_text("AEP report")
    calls = []
    def respond(stage, prompt):
        calls.append(prompt)
        if len(calls) == 2:
            raise RuntimeError('interrupted')
        return {"entities": []}
    stub_native_provider(monkeypatch, respond)
    args = ('AEP report', SimpleNamespace(model_id='test', context_window_tokens=7000, max_output_tokens=1000), None, [], (0, 10, 'AEP report'))
    with native_extraction_owner(tmp_path / 'native', text='AEP report') as store:
        with pytest.raises(Exception, match='interrupted'):
            pipeline._extract_window(*args)
        assert store.store is not None
        pipeline._extract_window(*args)
        expected = len(list(pipeline._extraction_context_batches('AEP report', context, 6000)))
        assert len(calls) == expected + 1
        before = len(calls)
        assert pipeline._extract_window(*args)[2] is True
        assert len(calls) == before


def test_oversize_text_without_structure_fails_before_model_request():
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        list(pipeline._extraction_context_batches('x' * 100, [], max_bytes=50))
    assert failure.value.code == 'EXTRACTION_CONTEXT_BUDGET_EXCEEDED'
    assert failure.value.diagnostic['upstreamRequestSent'] is False


def test_complete_request_overhead_refines_only_unsatisfied_evidence_batches(monkeypatch):
    context = contexts()
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: context)
    admitted, rejected = [], []
    def extract(text, relay, spec, item, records, formula, *, references_only=False):
        assert references_only is False
        size = pipeline._context_size({'text': item[2], 'structure': records}) + 3000
        if size > 10000:
            rejected.append(records)
            raise pipeline.SemanticArtifactError('schema overhead', code='MODEL_CONTEXT_BUDGET_EXCEEDED',
                retryable=False, diagnostic={'estimatedInputTokens': size, 'inputTokenBudget': 10000})
        admitted.append(records)
        return {'entities': [], 'relations': []}, [], False
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    pipeline._extract_window('report', SimpleNamespace(context_window_tokens=11000, max_output_tokens=1000),
                             None, [], (0, 6, 'report'))
    assert rejected and len(admitted) > len(rejected)
    assert {r['ref'] for batch in admitted for r in batch} == {r['ref'] for r in context}


def test_single_record_refinement_batches_preserve_the_complete_evidence_set(monkeypatch):
    context = [{'ref': 'first'}, {'ref': 'second'}]
    batch_plans = 0
    accepted = []

    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: context)

    def batches(_window, _context, _budget):
        nonlocal batch_plans
        batch_plans += 1
        if batch_plans == 1:
            yield context
            return
        yield [context[0]]
        yield [context[1]]

    monkeypatch.setattr(pipeline, '_extraction_context_batches', batches)

    def extract(_text, _relay, _spec, _item, records, _formula, *, references_only=False):
        assert references_only is False
        if records == context:
            raise pipeline.SemanticArtifactError(
                'complete request exceeds input capacity',
                code='MODEL_CONTEXT_BUDGET_EXCEEDED', retryable=False,
                diagnostic={'estimatedInputTokens': 60, 'inputTokenBudget': 40},
            )
        accepted.extend(record['ref'] for record in records)
        return {'entities': [], 'relations': []}, [], False

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    pipeline._extract_window(
        'report',
        SimpleNamespace(model_id='test', context_window_tokens=100, max_output_tokens=50),
        None,
        [],
        (0, 6, 'report'),
    )

    assert accepted == ['first', 'second']


def test_refined_child_batches_are_durable_and_resume_without_replaying_extraction(tmp_path, monkeypatch):
    from semantica.triplet_store.extraction_records import ExtractionRecords
    from tests.artifact_helpers import native_extraction_owner

    context = [{'ref': 'first'}, {'ref': 'second'}]
    batch_plans = 0
    accepted = []

    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: context)

    def batches(_window, _context, _budget):
        nonlocal batch_plans
        batch_plans += 1
        if batch_plans == 1:
            yield context
            return
        yield [context[0]]
        yield [context[1]]

    monkeypatch.setattr(pipeline, '_extraction_context_batches', batches)

    def extract(_text, _relay, _spec, item, records, _formula, *, references_only=False):
        assert references_only is True
        if records == context:
            raise pipeline.SemanticArtifactError(
                'complete request exceeds input capacity',
                code='MODEL_CONTEXT_BUDGET_EXCEEDED', retryable=False,
                diagnostic={'estimatedInputTokens': 60, 'inputTokenBudget': 40},
            )
        accepted.extend(record['ref'] for record in records)
        return {
            'native_binding': {
                'window_start': item[0],
                'window_end': item[1],
                'grounding': pipeline.stable_digest(records),
            },
            'native_ranges': [],
        }, [], False

    completed_windows = {}

    def complete_window(_owner, binding, _formula, groundings=None):
        key = pipeline.stable_digest(binding)
        if groundings is None:
            return completed_windows.get(key)
        completed_windows[key] = [{**binding, 'grounding': grounding} for grounding in groundings]
        return completed_windows[key]

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    monkeypatch.setattr(ExtractionRecords, 'window_completion', staticmethod(complete_window))
    args = (
        'report',
        SimpleNamespace(model_id='test', context_window_tokens=100, max_output_tokens=50),
        None,
        [],
        (0, 6, 'report'),
    )
    binding = {
        'project': 'fixture-project',
        'source': 'source',
        'material': 'material',
        'representation': 'representation',
        'recipe': 'recipe',
        'model': 'test',
        'specification': 'none',
        'parser': 'parser',
    }

    with native_extraction_owner(tmp_path / 'native-refined-batches', text='report') as store:
        first = pipeline._extract_window(*args)
        assert first[0].contributions
        assert accepted == ['first', 'second']
        plan = ExtractionRecords.work_plan(store, binding, False)
        leaves = [unit for unit in plan['units']
            if unit.get('parentId') and unit['status'] == 'succeeded']
        assert {unit['contextDigest'] for unit in leaves} == {
            pipeline.stable_digest([context[0]]), pipeline.stable_digest([context[1]]),
        }
        assert all(unit['status'] == 'succeeded' for unit in leaves)

    with native_extraction_owner(tmp_path / 'native-refined-batches', text='report'):
        resumed = pipeline._extract_window(*args)
        assert resumed[2] is True
        assert accepted == ['first', 'second']


def _budget_restart_phase(root, phase):
    import json
    from pathlib import Path
    from semantica.triplet_store.extraction_records import ExtractionRecords
    from tests.artifact_helpers import native_extraction_owner

    root = Path(root)
    text = 'First fact. Second fact.'
    context = [{'ref': ref} for ref in ('first', 'second', 'third', 'fourth')]
    binding = dict(project='fixture-project', source='source', material='material',
        representation='representation', recipe='recipe', model='test',
        specification='none', parser='parser')
    drain = pipeline._BuildDrain()
    calls_path = root / 'calls.jsonl'
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, '_window_grounding_context', lambda *_: context)
        patch.setattr(pipeline, '_entity_request_size', lambda *a: 50000 if phase == 'resume' else 0)
        patch.setattr(pipeline, '_input_token_budget', lambda *a: 100000)
        patch.setattr(pipeline, '_effective_extraction_context_budget',
            lambda *_: 1000 if phase == 'interrupt' else 1)
        patch.setattr(pipeline, '_record_adaptive_budget_feedback', lambda *a, **k: None)
        if phase == 'resume':
            def changed_capacity_policy(*args):
                raise AssertionError('recovery recalculated persisted capacity buffer')
            patch.setattr(pipeline, '_model_request_budget', changed_capacity_policy)

        def batches(window, records, budget):
            if budget == 1:
                raise AssertionError('recovery read the changed adaptive budget')
            if budget == 1000 or len(records) == 1:
                yield records
            else:
                middle = len(records) // 2
                yield records[:middle]
                yield records[middle:]

        def extract(_text, _relay, _spec, item, records, _formula, *, references_only=False):
            assert pipeline._active_request_budget.get() == dict(contextWindowTokens=10000,
                reservedOutputTokens=1000, capacityBufferTokens=900, inputTokenBudget=8100)
            if len(records) > 1:
                raise pipeline.SemanticArtifactError('refine evidence',
                    code='MODEL_CONTEXT_BUDGET_EXCEEDED',
                    diagnostic={'estimatedInputTokens': 60, 'inputTokenBudget': 40})
            call = [item[0], item[1], pipeline.stable_digest(records)]
            with calls_path.open('a') as handle:
                handle.write(json.dumps(call) + '\n')
            if phase == 'interrupt':
                drain.stop(pipeline.SemanticArtifactError('test interruption', code='BUILD_DRAINING'))
            return {'native_binding': {'window_start': item[0], 'window_end': item[1],
                'grounding': pipeline.stable_digest(records)}, 'native_ranges': []}, [], False

        def completion(_owner, selected, _formula, groundings=None):
            return None if groundings is None else [
                {**selected, 'grounding': grounding} for grounding in groundings]

        patch.setattr(pipeline, '_extraction_context_batches', batches)
        patch.setattr(pipeline, '_extract_window_context', extract)
        patch.setattr(ExtractionRecords, 'window_completion', staticmethod(completion))
        with native_extraction_owner(root / 'native', text=text) as store:
            before = ExtractionRecords.work_plan(store, binding, False)
            token = pipeline._active_build_drain.set(drain)
            try:
                args = (text, SimpleNamespace(model_id='test', context_window_tokens=10000, max_output_tokens=1000), None, [], (0, len(text), text))
                if phase == 'interrupt':
                    with pytest.raises(pipeline.SemanticArtifactError, match='draining'):
                        pipeline._extract_window(*args)
                else:
                    result = pipeline._extract_window(*args)[0]
                    assert len(result.contributions) == 4
                    assert len({binding['grounding'] for binding, _ in result.contributions}) == 4
            finally:
                pipeline._active_build_drain.reset(token)
            after = ExtractionRecords.work_plan(store, binding, False)
            assert all(unit.get('contextBudget') is not None for unit in after['units'])
            if phase == 'resume':
                for unit in before['units']:
                    assert 'contextBudget' in unit
                    saved = next(value for value in after['units'] if value['id'] == unit['id'])
                    assert saved['contextDigest'] == unit['contextDigest']
                    assert saved['contextBudget'] == unit['contextBudget']
                    assert saved['requestBudget'] == unit['requestBudget']
                    if unit['status'] == 'succeeded':
                        assert saved['attempts'] == unit['attempts']
            parents = {unit.get('parentId') for unit in after['units']}
            leaves = [unit for unit in after['units'] if unit['id'] not in parents]
            (root / (phase + '.json')).write_text(json.dumps(after))
            if phase == 'resume':
                assert all(unit['status'] == 'succeeded' for unit in leaves)


def test_nested_batches_resume_in_new_process_with_persisted_budget(tmp_path):
    import json
    import subprocess
    import sys

    for phase in ('interrupt', 'resume'):
        result = subprocess.run([sys.executable, '-c',
            'from tests.test_semantic_artifact_grounding_budget import _budget_restart_phase; '
            'import sys; _budget_restart_phase(sys.argv[1], sys.argv[2])',
            str(tmp_path), phase], capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
    calls = [json.loads(line) for line in (tmp_path / 'calls.jsonl').read_text().splitlines()]
    assert len(calls) == 4
    assert len({tuple(call) for call in calls}) == 4
    interrupted = json.loads((tmp_path / 'interrupt.json').read_text())
    assert sum(unit['status'] == 'succeeded' for unit in interrupted['units']) == 1


def test_unfinished_ledger_without_budget_fails_before_replanning(tmp_path, monkeypatch):
    from semantica.triplet_store.extraction_records import ExtractionRecords
    from tests.artifact_helpers import native_extraction_owner

    text = 'report'
    binding = dict(project='fixture-project', source='source', material='material',
        representation='representation', recipe='recipe', model='test',
        specification='none', parser='parser')
    digest = pipeline.stable_digest({'start': 0, 'end': len(text)})
    unit_id = pipeline.stable_digest({'stage': 'extracting', **binding,
        'start': 0, 'end': len(text), 'contextDigest': digest})
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])

    def unexpected(*args, **kwargs):
        pytest.fail('an incomplete ledger must not guess a budget or execute a request')

    monkeypatch.setattr(pipeline, '_effective_extraction_context_budget', unexpected)
    monkeypatch.setattr(pipeline, '_extract_window_context', unexpected)
    with native_extraction_owner(tmp_path / 'missing-budget', text=text) as store:
        original = {'units': [{'id': unit_id, 'start': 0, 'end': len(text),
            'contextDigest': digest, 'status': 'queued', 'attempts': 0, 'depth': 0}]}
        ExtractionRecords.work_plan(store, binding, False, original)
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._extract_window(text, SimpleNamespace(model_id='test'), None, [],
                (0, len(text), text))
        assert failure.value.code == 'EXTRACTION_WORK_PLAN_UNRESOLVABLE'
        assert ExtractionRecords.work_plan(store, binding, False) == original


def test_input_budget_failure_adaptively_splits_only_the_current_window(monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))

    def extract(text, relay, spec, item, context, formula, *, references_only=False):
        calls.append((item[0], item[1], item[2]))
        if len(item[2]) > 4:
            raise pipeline.SemanticArtifactError('input over budget', code='MODEL_CONTEXT_BUDGET_EXCEEDED',
                diagnostic={'estimatedInputTokens': 100, 'inputTokenBudget': 50})
        return {'entities': [], 'relations': []}, [], False

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    extracted, receipts, restored = pipeline._extract_window(
        'abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100, max_output_tokens=50),
        None, [], (10, 20, 'abcdefghij'))

    accepted = [(start, end, text) for start, end, text in calls if len(text) <= 4]
    assert ''.join(text for _, _, text in accepted) == 'abcdefghij'
    assert [(start, end) for start, end, _ in accepted] == [
        (10, 12), (12, 15), (15, 17), (17, 20)]
    assert extracted == {'entities': [], 'relations': [], 'native_entity_refs': {},
                         'native_relation_refs': [], 'native_operations': []}
    assert receipts == [] and restored is False


def test_fixed_context_planning_budget_adaptively_splits_before_model_call(monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])

    def batches(window, context, budget):
        if len(window) > 4:
            raise pipeline.SemanticArtifactError('fixed request context over budget',
                code='EXTRACTION_CONTEXT_BUDGET_EXCEEDED', retryable=False)
        yield []

    monkeypatch.setattr(pipeline, '_extraction_context_batches', batches)
    def extract(text, relay, spec, item, context, formula, *, references_only=False):
        calls.append((item[0], item[1], item[2]))
        return {'entities': [], 'relations': []}, [], False
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    pipeline._extract_window('abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100,
        max_output_tokens=50), None, [], (20, 30, 'abcdefghij'))

    assert ''.join(item[2] for item in calls) == 'abcdefghij'
    assert all(len(item[2]) <= 4 for item in calls)
    assert [(start, end) for start, end, _ in calls] == [(20, 22), (22, 25), (25, 27), (27, 30)]


def test_fixed_context_model_budget_failure_adaptively_splits_before_model_call(monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])

    def batches(window, context, budget):
        if len(window) > 4:
            raise pipeline.SemanticArtifactError('fixed request context over budget',
                code='MODEL_CONTEXT_BUDGET_EXCEEDED', retryable=False,
                diagnostic={'upstreamRequestSent': False})
        yield []

    monkeypatch.setattr(pipeline, '_extraction_context_batches', batches)
    def extract(text, relay, spec, item, context, formula, *, references_only=False):
        calls.append((item[0], item[1], item[2]))
        return {'entities': [], 'relations': []}, [], False
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    pipeline._extract_window('abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100,
        max_output_tokens=50), None, [], (20, 30, 'abcdefghij'))

    assert ''.join(item[2] for item in calls) == 'abcdefghij'
    assert all(len(item[2]) <= 4 for item in calls)


def test_adaptive_extraction_budget_failure_does_not_stop_the_build_drain(monkeypatch):
    drain = pipeline._BuildDrain()
    error = pipeline.SemanticArtifactError(
        'input over budget', code='MODEL_CONTEXT_BUDGET_EXCEEDED', retryable=False)
    monkeypatch.setattr(pipeline, '_relay_uncached', lambda *_: (_ for _ in ()).throw(error))
    token = pipeline._active_build_drain.set(drain)
    try:
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._relay_json(SimpleNamespace(base_url='http://relay', binding_id='test', model_id='test',
                authorization_env='TEST_TOKEN'), {}, 'structured_extraction')
        assert failure.value.code == 'MODEL_CONTEXT_BUDGET_EXCEEDED'
        assert not drain.stopped.is_set()
    finally:
        pipeline._active_build_drain.reset(token)


def test_output_truncation_splits_only_the_failing_batch_and_preserves_prior_acceptance(monkeypatch):
    first, failing = {'ref': 'already-accepted'}, {'ref': 'truncated'}
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [first, failing])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[first], [failing]]))

    def extract(text, relay, spec, item, context, formula, *, references_only=False):
        ref = context[0]['ref']
        calls.append((item[0], item[1], item[2], ref))
        if ref == 'truncated' and len(item[2]) > 4:
            raise pipeline.ModelOutputError('response reached output cap', code='MODEL_OUTPUT_TRUNCATED',
                diagnostic={'finishReason': 'length'})
        return {'entities': [], 'relations': []}, [], False

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    pipeline._extract_window('abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100,
        max_output_tokens=50), None, [], (0, 10, 'abcdefghij'))

    assert sum(ref == 'already-accepted' for _, _, _, ref in calls) == 1
    retry_parts = [(start, end, text) for start, end, text, ref in calls
                   if ref == 'truncated' and len(text) <= 4]
    assert ''.join(text for _, _, text in retry_parts) == 'abcdefghij'
    assert [(start, end) for start, end, _ in retry_parts] == [(0, 2), (2, 5), (5, 7), (7, 10)]


def test_output_incomplete_uses_the_same_bounded_window_split(monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))

    def extract(text, relay, spec, item, context, formula, *, references_only=False):
        calls.append(item)
        if len(item[2]) > 4:
            raise pipeline.ModelOutputError('response ended before JSON was complete',
                code='MODEL_OUTPUT_INCOMPLETE')
        return {'entities': [], 'relations': []}, [], False

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    pipeline._extract_window('abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100,
        max_output_tokens=50), None, [], (0, 10, 'abcdefghij'))
    accepted = [item for item in calls if len(item[2]) <= 4]
    assert ''.join(item[2] for item in accepted) == 'abcdefghij'
    assert [(start, end) for start, end, _ in accepted] == [(0, 2), (2, 5), (5, 7), (7, 10)]


def test_adaptively_split_native_windows_restore_without_repeating_paid_calls(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner, stub_native_provider

    text = 'First fact. Second fact.'
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))
    provider_calls = []
    def respond(stage, prompt):
        provider_calls.append((stage, prompt))
        return {'entities': []} if stage == 'entities' else {'relations': []}
    stub_native_provider(monkeypatch, respond)
    actual = pipeline._extract_window_context
    def truncate_parent(source, relay, spec, item, context, formula, *, references_only=False):
        if len(item[2]) == len(text):
            raise pipeline.ModelOutputError('response reached output cap', code='MODEL_OUTPUT_TRUNCATED',
                diagnostic={'finishReason': 'length'})
        return actual(source, relay, spec, item, context, formula, references_only=references_only)
    monkeypatch.setattr(pipeline, '_extract_window_context', truncate_parent)
    args = (text, SimpleNamespace(model_id='test', context_window_tokens=1000, max_output_tokens=100),
            None, [], (0, len(text), text))

    with native_extraction_owner(tmp_path / 'native', text=text) as store:
        first = pipeline._extract_window(*args)
        paid_call_count = len(provider_calls)
        assert paid_call_count > 0
        from semantica.triplet_store.extraction_records import ExtractionRecords
        plan = ExtractionRecords.work_plan(store, {
            'project': 'fixture-project', 'source': 'source', 'material': 'material',
            'representation': 'representation', 'recipe': 'recipe', 'model': 'test',
            'specification': 'none', 'parser': 'parser'}, False)
        assert plan is not None
        assert any(unit['status'] == 'succeeded' and unit.get('grounding') for unit in plan['units'])
        parents = {unit.get('parentId') for unit in plan['units'] if unit.get('parentId')}
        leaves = [unit for unit in plan['units'] if unit['id'] not in parents]
        assert any(unit['status'] == 'expanded' for unit in plan['units'])
        assert leaves and all(unit['status'] == 'succeeded' for unit in leaves)
        assert all('private' not in str(unit) for unit in plan['units'])
        second = pipeline._extract_window(*args)
        assert len(provider_calls) == paid_call_count
        assert second[2] is True
        third = pipeline._extract_window(*args)
        assert len(provider_calls) == paid_call_count
        assert third[2] is True
        assert first[0].contributions == second[0].contributions == third[0].contributions


def test_interrupted_adaptive_ledger_resumes_only_unfinished_children(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner, stub_native_provider

    text = 'First fact. Second fact.'
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))
    provider_calls = []

    def respond(stage, prompt):
        provider_calls.append((stage, prompt))
        return {'entities': []} if stage == 'entities' else {'relations': []}

    stub_native_provider(monkeypatch, respond)
    actual = pipeline._extract_window_context
    drain = pipeline._BuildDrain()

    def interrupt_after_first_child(source, relay, spec, item, context, formula, *, references_only=False):
        if len(item[2]) == len(text):
            raise pipeline.ModelOutputError('response reached output cap', code='MODEL_OUTPUT_TRUNCATED',
                diagnostic={'finishReason': 'length'})
        result = actual(source, relay, spec, item, context, formula, references_only=references_only)
        if not drain.stopped.is_set():
            drain.stop(pipeline.SemanticArtifactError('test interruption', code='BUILD_DRAINING'))
        return result

    monkeypatch.setattr(pipeline, '_extract_window_context', interrupt_after_first_child)
    args = (text, SimpleNamespace(model_id='test', context_window_tokens=1000, max_output_tokens=100),
            None, [], (0, len(text), text))
    with native_extraction_owner(tmp_path / 'native-recovery', text=text) as store:
        token = pipeline._active_build_drain.set(drain)
        try:
            with pytest.raises(pipeline.SemanticArtifactError, match='draining'):
                pipeline._extract_window(*args)
        finally:
            pipeline._active_build_drain.reset(token)
        calls_after_interrupt = len(provider_calls)
        assert calls_after_interrupt > 0

    # Reopen both durable owners to prove this is process recovery, not reuse
    # of an in-memory scheduler or accepted-result cache.
    with native_extraction_owner(tmp_path / 'native-recovery', text=text) as store:
        resumed = pipeline._extract_window(*args)
        assert resumed[0].contributions
        assert len(provider_calls) > calls_after_interrupt
        assert len(provider_calls) == len(set(provider_calls))

        from semantica.triplet_store.extraction_records import ExtractionRecords
        plan = ExtractionRecords.work_plan(store, {
            'project': 'fixture-project', 'source': 'source', 'material': 'material',
            'representation': 'representation', 'recipe': 'recipe', 'model': 'test',
            'specification': 'none', 'parser': 'parser'}, False)
        parents = {unit.get('parentId') for unit in plan['units'] if unit.get('parentId')}
        leaves = [unit for unit in plan['units'] if unit['id'] not in parents]
        assert leaves and all(unit['status'] == 'succeeded' for unit in leaves)


def test_recovers_parent_completion_when_all_children_succeeded_before_window_commit(tmp_path, monkeypatch):
    from semantica.triplet_store.extraction_records import ExtractionRecords
    from tests.artifact_helpers import native_extraction_owner, stub_native_provider

    text = 'First fact. Second fact.'
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))
    provider_calls = []

    def respond(stage, prompt):
        provider_calls.append((stage, prompt))
        return {'entities': []} if stage == 'entities' else {'relations': []}

    stub_native_provider(monkeypatch, respond)
    actual_extract = pipeline._extract_window_context

    def truncate_parent(source, relay, spec, item, context, formula, *, references_only=False):
        if len(item[2]) == len(text):
            raise pipeline.ModelOutputError('response reached output cap', code='MODEL_OUTPUT_TRUNCATED',
                diagnostic={'finishReason': 'length'})
        return actual_extract(source, relay, spec, item, context, formula, references_only=references_only)

    monkeypatch.setattr(pipeline, '_extract_window_context', truncate_parent)
    actual_work_plan = ExtractionRecords.work_plan
    interrupt_after_leaf_commit = True

    def commit_then_interrupt(owner, binding, formula, plan=None, **kwargs):
        nonlocal interrupt_after_leaf_commit
        saved = actual_work_plan(owner, binding, formula, plan, **kwargs)
        if plan is not None and interrupt_after_leaf_commit and saved:
            roots = [unit for unit in saved['units'] if not unit.get('parentId')]
            parents = {unit.get('parentId') for unit in saved['units'] if unit.get('parentId')}
            leaves = [unit for unit in saved['units'] if unit.get('parentId') and unit['id'] not in parents]
            if roots and roots[0]['status'] != 'succeeded' and leaves and all(
                    unit['status'] == 'succeeded' and unit.get('grounding') for unit in leaves):
                interrupt_after_leaf_commit = False
                raise pipeline.SemanticArtifactError('simulated process stop after leaf commit', code='BUILD_DRAINING')
        return saved

    monkeypatch.setattr(ExtractionRecords, 'work_plan', commit_then_interrupt)
    args = (text, SimpleNamespace(model_id='test', context_window_tokens=1000, max_output_tokens=100),
            None, [], (0, len(text), text))

    with native_extraction_owner(tmp_path / 'native-parent-recovery', text=text) as store:
        with pytest.raises(pipeline.SemanticArtifactError, match='after leaf commit'):
            pipeline._extract_window(*args)
        paid_call_count = len(provider_calls)
        assert paid_call_count > 0
        plan = actual_work_plan(store, {
            'project': 'fixture-project', 'source': 'source', 'material': 'material',
            'representation': 'representation', 'recipe': 'recipe', 'model': 'test',
            'specification': 'none', 'parser': 'parser'}, False)
        parent = next(unit for unit in plan['units'] if not unit.get('parentId'))
        assert parent['status'] != 'succeeded'
        assert all(unit['status'] == 'succeeded' for unit in plan['units']
            if unit.get('parentId') and unit['id'] not in {item.get('parentId') for item in plan['units']})

    with native_extraction_owner(tmp_path / 'native-parent-recovery', text=text) as store:
        resumed = pipeline._extract_window(*args)
        assert resumed[0].contributions
        assert len(provider_calls) == paid_call_count
        plan = actual_work_plan(store, {
            'project': 'fixture-project', 'source': 'source', 'material': 'material',
            'representation': 'representation', 'recipe': 'recipe', 'model': 'test',
            'specification': 'none', 'parser': 'parser'}, False)
        parent = next(unit for unit in plan['units'] if not unit.get('parentId'))
        assert parent['status'] == 'succeeded'
        assert len(parent['children']) == 2


def test_indivisible_input_budget_failure_stays_typed(monkeypatch):
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))

    def extract(*_args, **_kwargs):
        raise pipeline.SemanticArtifactError('input over budget', code='MODEL_CONTEXT_BUDGET_EXCEEDED',
            diagnostic={'estimatedInputTokens': 100, 'inputTokenBudget': 50})

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        pipeline._extract_window('x', SimpleNamespace(model_id='test', context_window_tokens=100,
            max_output_tokens=50), None, [], (3, 4, 'x'))
    assert failure.value.code == 'MODEL_CONTEXT_BUDGET_EXCEEDED'


def test_generation_length_finish_reason_has_a_distinct_truncation_error():
    response = {'choices': [{'finish_reason': 'length', 'message': {'content': '{"entities":'}}]}
    with pytest.raises(pipeline.ModelOutputError) as failure:
        pipeline._generation_content(response, 'structured_extraction')
    assert failure.value.code == 'MODEL_OUTPUT_TRUNCATED'
    assert failure.value.diagnostic == {'finishReason': 'length'}


def test_incomplete_generation_is_a_recoverable_extraction_failure():
    response = {'choices': [{'finish_reason': None, 'message': {'content': '{"entities":'}}]}
    with pytest.raises(pipeline.ModelOutputError) as failure:
        pipeline._generation_content(response, 'structured_extraction')
    assert failure.value.code == 'MODEL_OUTPUT_INCOMPLETE'
    assert pipeline._is_adaptive_extraction_failure(failure.value)


def test_input_budget_keeps_context_capacity_separate_from_output_reservation():
    relay = SimpleNamespace(context_window_tokens=16_384, max_output_tokens=4_096,
                            model_id='model', base_url='http://relay', binding_id='binding')
    assert pipeline._input_token_budget(relay) == 11_059
    assert pipeline._effective_extraction_context_budget(relay) == 11_059


def test_learned_extraction_budget_persists_and_is_scoped_to_relay_binding(tmp_path):
    from semantica.semantic_extract.cache import ExtractionCache, SqliteCacheBackend

    database = tmp_path / 'adaptive.sqlite'
    relay = SimpleNamespace(base_url='http://127.0.0.1:9000/chat/completions', binding_id='binding-a',
        model_id='model-a', context_window_tokens=10000, max_output_tokens=1000)
    cache = ExtractionCache(backend=SqliteCacheBackend(str(database)), ttl=None)
    token = pipeline._native_build.set((None, None, cache))
    try:
        assert pipeline._effective_extraction_context_budget(relay) == 8100
        pipeline._record_adaptive_budget_feedback(relay, 8000, accepted=False)
        assert pipeline._effective_extraction_context_budget(relay) == 4000
        pipeline._record_adaptive_budget_feedback(relay, 3700, accepted=True)
        learned_context = pipeline._effective_extraction_context_budget(relay)
        assert 3700 < learned_context < 8000
        large_window = 'x' * 5000
        assert learned_context < pipeline._context_size({'text': large_window, 'structure': []})
        with pytest.raises(pipeline.SemanticArtifactError) as preflight:
            list(pipeline._extraction_context_batches(large_window, [], learned_context))
        assert preflight.value.code == 'EXTRACTION_CONTEXT_BUDGET_EXCEEDED'
        pipeline._record_adaptive_budget_feedback(relay, 6000, accepted=False, feedback_kind='output')
        state = pipeline._adaptive_budget_state(relay)
        assert state['context']['failedContextBytes'] == 8000
        assert state['output']['failedContextBytes'] == 6000
        learned = pipeline._effective_extraction_context_budget(relay)
        assert learned < learned_context
        assert pipeline._effective_extraction_context_budget(SimpleNamespace(**{
            **vars(relay), 'binding_id': 'binding-b'})) == 8100
        assert pipeline._effective_extraction_context_budget(relay, extraction_spec={'kind': 'different'}) == 8100
    finally:
        pipeline._native_build.reset(token)
        cache._backend.close()

    reopened = ExtractionCache(backend=SqliteCacheBackend(str(database)), ttl=None)
    token = pipeline._native_build.set((None, None, reopened))
    try:
        assert pipeline._effective_extraction_context_budget(relay) == learned
        pipeline._record_adaptive_budget_feedback(relay, learned, accepted=False)
        assert pipeline._effective_extraction_context_budget(relay) < learned
    finally:
        pipeline._native_build.reset(token)
        reopened._backend.close()


def test_refusal_is_not_retried_as_a_window_size_problem(monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_extraction_context_batches', lambda *_: iter([[]]))
    def extract(*_args, **_kwargs):
        calls.append('called')
        raise pipeline.ModelOutputError('model refused the request', code='MODEL_OUTPUT_REFUSED')
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        pipeline._extract_window('abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100,
            max_output_tokens=50), None, [], (0, 10, 'abcdefghij'))
    assert failure.value.code == 'MODEL_OUTPUT_REFUSED'
    assert calls == ['called']


def test_context_planning_never_hydrates_the_complete_closure():
    """Metadata planning is bounded; model batches hydrate on demand."""
    from copy import deepcopy
    records = contexts()
    class Locations(NativeUnitFixture):
        def context_addresses(self, start, end):
            for index, record in enumerate(records):
                item = deepcopy(record)
                item.pop('quote')
                item['sourceLocationOrdinal'] = index
                yield item
        def hydrate(self, address):
            self.reads.append(address['sourceLocationOrdinal'])
            return deepcopy(records[address['sourceLocationOrdinal']])
        reads = []
    locations = Locations()
    context = pipeline._window_grounding_context(locations, 0, 10)
    assert locations.reads == []
    batches = iter(pipeline._extraction_context_batches('AEP report', context, 6000))
    first = next(batches)
    assert len(set(locations.reads)) < len(records)
    assert pipeline._context_size({'text': 'AEP report', 'structure': first}) <= 6000
    refs = {r['ref'] for r in first}
    for batch in batches:
        refs.update(r['ref'] for r in batch)
    assert refs == {r['ref'] for r in records}


def test_oversized_address_plan_streams_without_retaining_all_metadata():
    class Locations(NativeUnitFixture):
        def context_addresses(self, start, end):
            for index in range(1000):
                yield {'ref': str(index), 'sourceLocationOrdinal': index, 'structure': {'metadata': 'x' * 1024}}
        def hydrate(self, address):
            return dict(address, quote='value')
    context = pipeline._window_grounding_context(Locations(), 0, 10)
    batches = list(pipeline._extraction_context_batches('report', context, 6000))
    assert {item['ref'] for batch in batches for item in batch} == {str(i) for i in range(1000)}
    assert all(pipeline._context_size({'text': 'report', 'structure': batch}) <= 6000 for batch in batches)


def test_oversized_row_splits_at_cell_boundaries_and_stops_hydrating_tail_for_first_batch():
    records = [cell(0, col) for col in range(100)]
    class Locations(NativeUnitFixture):
        reads = 0
        def context_addresses(self, start, end):
            return [dict(record, quote='', sourceLocationOrdinal=index) for index, record in enumerate(records)]
        def hydrate(self, address):
            self.reads += 1
            return records[int(address['cell'].split(':c')[1])]
    locations = Locations()
    batches = iter(pipeline._extraction_context_batches('report',
        pipeline._window_grounding_context(locations, 0, 10), 2000))
    first = next(batches)
    assert pipeline._context_size({'text': 'report', 'structure': first}) <= 2000
    assert locations.reads < len(records)
    rest = list(batches)
    refs = {item['ref'] for batch in [first, *rest] for item in batch}
    assert refs == {item['ref'] for item in records}


def test_preflight_uses_exact_entity_prompt_schema_and_wire_envelope():
    from semantica.semantic_extract.methods import entity_extraction_prompt
    from semantica.semantic_extract.schemas import grounded_entities_wire
    relay = SimpleNamespace(model_id='fixture', context_window_tokens=16384, max_output_tokens=8192)
    context = [{'ref':'r', 'quote':'a'*500}]
    actual = pipeline._request_size(pipeline._generation_payload(relay,
        entity_extraction_prompt('report', grounding='strict', grounding_context=context),
        grounded_entities_wire().model_json_schema()))
    assert pipeline._entity_request_size(relay, None, False, 'report', context) == actual
    assert actual > pipeline._context_size({'text':'report', 'structure':context})


def test_preflight_plans_admissible_full_requests_without_losing_evidence(monkeypatch):
    relay = SimpleNamespace(model_id='fixture', context_window_tokens=22000, max_output_tokens=4000)
    records = [dict(ref=str(i), start=i, end=i+1, page=1, quote='evidence '*120, structure={}) for i in range(24)]
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: records)
    calls = []
    def accept(text, model, spec, item, context, formula, **kwargs):
        size = pipeline._entity_request_size(model, spec, formula, item[2], context)
        assert size <= pipeline._input_token_budget(model)
        calls.append(context)
        return {'entities':[], 'relations':[]}, [], False
    monkeypatch.setattr(pipeline, '_extract_window_context', accept)
    pipeline._extract_window('report', relay, None, [], (0,6,'report'))
    assert len(calls) > 1
    assert {r['ref'] for batch in calls for r in batch} == {r['ref'] for r in records}


def test_preflight_capacity_buffer_is_separate_from_output_reservation():
    relay = SimpleNamespace(context_window_tokens=16384, max_output_tokens=4096)
    assert pipeline._model_request_budget(relay) == {
        'contextWindowTokens': 16384, 'reservedOutputTokens': 4096,
        'capacityBufferTokens': 1229, 'inputTokenBudget': 11059}
    assert pipeline._input_token_budget(relay) == 11059


def test_preflight_relay_rejects_buffer_space_before_network(monkeypatch):
    relay = SimpleNamespace(context_window_tokens=1000, max_output_tokens=100,
        authorization_env='TEST', base_url='http://not-used')
    monkeypatch.setattr('semantica.semantic_worker_context.relay_token', lambda *_: 'fixture')
    def forbidden(*args, **kwargs):
        pytest.fail('buffer overflow must be rejected before network')
    monkeypatch.setattr(pipeline.urllib.request, 'urlopen', forbidden)
    payload = {'prompt': 'x'*820}
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        pipeline._relay_uncached(relay, payload, 'structured_extraction')
    assert failure.value.code == 'MODEL_CONTEXT_BUDGET_EXCEEDED'
    assert failure.value.diagnostic['capacityBufferTokens'] == 90
    assert failure.value.diagnostic['inputTokenBudget'] == 810
    assert failure.value.diagnostic['upstreamRequestSent'] is False


def test_preflight_relay_uses_frozen_extraction_budget(monkeypatch):
    relay = SimpleNamespace(context_window_tokens=1000, max_output_tokens=100,
        authorization_env='TEST', base_url='http://not-used')
    monkeypatch.setattr('semantica.semantic_worker_context.relay_token', lambda *_: 'fixture')
    def forbidden_policy(*args):
        pytest.fail('active extraction must use the persisted budget')
    monkeypatch.setattr(pipeline, '_model_request_budget', forbidden_policy)
    frozen = dict(contextWindowTokens=1000, reservedOutputTokens=100,
        capacityBufferTokens=90, inputTokenBudget=810)
    token = pipeline._active_request_budget.set(frozen)
    try:
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._relay_uncached(relay, {'prompt': 'x'*820}, 'structured_extraction')
        assert failure.value.diagnostic['capacityBufferTokens'] == 90
        assert failure.value.diagnostic['inputTokenBudget'] == 810
    finally:
        pipeline._active_request_budget.reset(token)
    assert pipeline._active_request_budget.get() is None


def test_root_request_budget_is_reserved_before_transport_and_survives_reopen(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner
    from semantica.triplet_store.extraction_records import ExtractionRecords
    text = 'One fact.'
    calls = []
    monkeypatch.setattr(pipeline, 'EXTRACTION_MAX_ROOT_REQUESTS', 2)
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_entity_request_size', lambda *_: 0)
    def extract(_text, relay, _spec, item, records, _formula, **kwargs):
        # Reserve the exact transport attempt, including retries, before IO.
        reserve = pipeline._active_request_reservation.get()
        reserve()
        calls.append('sent')
        raise RuntimeError('process interrupted after transport reservation')
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    relay = SimpleNamespace(model_id='test', context_window_tokens=10000, max_output_tokens=1000)
    for _ in range(2):
        with native_extraction_owner(tmp_path/'native', text=text):
            with pytest.raises(RuntimeError, match='interrupted'):
                pipeline._extract_window(text, relay, None, [], (0, len(text), text))
    with native_extraction_owner(tmp_path/'native', text=text):
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._extract_window(text, relay, None, [], (0, len(text), text))
        assert failure.value.code == 'EXTRACTION_REQUEST_BUDGET_EXCEEDED'
        assert failure.value.diagnostic['reservedRequests'] == 2
        assert failure.value.diagnostic['upstreamRequestSent'] is False
    assert calls == ['sent', 'sent']


def test_refinement_depth_stops_before_new_child_requests(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner
    calls = []
    monkeypatch.setattr(pipeline, 'EXTRACTION_MAX_DEPTH', 1)
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    monkeypatch.setattr(pipeline, '_entity_request_size', lambda *_: 0)
    def extract(*args, **kwargs):
        calls.append(args[3][:2])
        raise pipeline.SemanticArtifactError('truncated', code='MODEL_OUTPUT_TRUNCATED')
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    text = 'First sentence. Second sentence.'
    with native_extraction_owner(tmp_path/'native', text=text):
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._extract_window(text, SimpleNamespace(model_id='test', context_window_tokens=10000,
                max_output_tokens=1000), None, [], (0, len(text), text))
    assert failure.value.code == 'EXTRACTION_REFINEMENT_BUDGET_EXCEEDED'
    assert len(calls) == 1


def test_relation_failure_does_not_repartition_accepted_entity_work(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner
    text = 'First sentence. Second sentence.'
    calls = []
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    def extract(*args, **kwargs):
        calls.append(args[3][:2])
        raise pipeline.SemanticArtifactError('relation truncated', code='MODEL_OUTPUT_TRUNCATED',
            diagnostic={'extractionStage': 'relations', 'completedEntitiesPreserved': True})
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    with native_extraction_owner(tmp_path, text=text):
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._extract_window(text, SimpleNamespace(model_id='test',
                context_window_tokens=10000, max_output_tokens=1000), None, [], (0, len(text), text))
    assert failure.value.diagnostic['completedEntitiesPreserved'] is True
    assert calls == [(0, len(text))]
