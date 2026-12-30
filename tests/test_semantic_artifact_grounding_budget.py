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


def test_spanning_row_label_is_repeated_without_joining_the_whole_table():
    context = contexts()
    label = cell(2, 0, quote="Scope 1 emissions")
    label['structure']['end_row_offset_idx'] = 25
    context = [label if r['ref'] == label['ref'] else r for r in context]
    batches = list(pipeline._extraction_context_batches("report", context, max_bytes=6_000))
    for batch in batches:
        if any(r.get('table_id') and r['structure'].get('start_row_offset_idx', 0) >= 2 for r in batch):
            assert label in batch


def test_oversize_text_without_structure_fails_before_model_request():
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        list(pipeline._extraction_context_batches('x' * 100, [], max_bytes=50))
    assert failure.value.code == 'EXTRACTION_CONTEXT_BUDGET_EXCEEDED'
    assert failure.value.diagnostic['upstreamRequestSent'] is False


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

    monkeypatch.setattr(pipeline, '_extract_window_context', unexpected)
    with native_extraction_owner(tmp_path / 'missing-budget', text=text) as store:
        original = {'units': [{'id': unit_id, 'start': 0, 'end': len(text),
            'contextDigest': digest, 'status': 'queued', 'attempts': 0, 'depth': 0}]}
        ExtractionRecords.work_plan(store, binding, False, original)
        with pytest.raises(pipeline.SemanticArtifactError) as failure:
            pipeline._extract_window(text, SimpleNamespace(model_id='test', context_window_tokens=16384, max_output_tokens=1000), None, [],
                (0, len(text), text))
        assert failure.value.code == 'EXTRACTION_WORK_PLAN_UNRESOLVABLE'
        assert ExtractionRecords.work_plan(store, binding, False) == original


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


def test_input_budget_keeps_context_capacity_separate_from_output_reservation():
    relay = SimpleNamespace(context_window_tokens=16_384, max_output_tokens=4_096,
                            model_id='model', base_url='http://relay', binding_id='binding')
    assert pipeline._input_token_budget(relay) == 11_059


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


def test_preflight_capacity_buffer_is_separate_from_output_reservation():
    relay = SimpleNamespace(context_window_tokens=16384, max_output_tokens=4096)
    assert pipeline._model_request_budget(relay) == {
        'contextWindowTokens': 16384, 'reservedOutputTokens': 4096,
        'capacityBufferTokens': 1229, 'inputTokenBudget': 11059}
    assert pipeline._input_token_budget(relay) == 11059


def test_relay_does_not_compare_request_bytes_with_capacity_buffer(monkeypatch):
    relay = SimpleNamespace(context_window_tokens=1000, max_output_tokens=100,
        authorization_env='TEST', base_url='http://not-used')
    monkeypatch.setattr('semantica.semantic_worker_context.relay_token', lambda *_: 'fixture')
    class Sent(Exception): pass
    def send(request, **kwargs):
        assert len(request.data) > 810
        raise Sent()
    monkeypatch.setattr(pipeline.urllib.request, 'urlopen', send)
    payload = {'prompt': 'x'*820}
    with pytest.raises(Sent):
        pipeline._relay_uncached(relay, payload, 'structured_extraction')


def test_root_request_budget_is_reserved_before_transport_and_survives_reopen(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner
    from semantica.triplet_store.extraction_records import ExtractionRecords
    text = 'One fact.'
    calls = []
    monkeypatch.setattr(pipeline, 'EXTRACTION_MAX_UNIT_REQUESTS', 2)
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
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
