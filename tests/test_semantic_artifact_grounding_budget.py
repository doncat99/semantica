"""Bound located context while preserving complete structural evidence."""
from types import SimpleNamespace

import pytest

from semantica import semantic_publication_builder as pipeline


def test_fixed_grounding_enforces_cumulative_bytes_without_silent_truncation():
    from semantica.semantic_document_reader import DocumentReaderBudgetError, PHYSICAL_READ_LIMIT
    visited = []
    class Locations:
        def context_addresses(self, *_):
            for index in range(1000):
                visited.append(index)
                yield dict(ref=str(index))
        def hydrate(self, address, *, window):
            return dict(address, quote='漢😀' * 1024)
    context = pipeline._window_grounding_context(Locations(), 0, 4096)
    with pytest.raises(DocumentReaderBudgetError, match='record/byte budget'):
        list(context)
    assert len(visited) < PHYSICAL_READ_LIMIT // 1024 < 1000






















def test_unfinished_fixed_window_without_budget_metadata_remains_executable(tmp_path, monkeypatch):
    from semantica.triplet_store.extraction_records import ExtractionRecords
    from tests.artifact_helpers import native_extraction_owner, stub_native_provider

    text = 'report'
    binding = dict(project='fixture-project', source='source', material='material',
        representation='representation', recipe='recipe', model='test',
        specification='none', parser='parser')
    digest = pipeline.stable_digest({'start': 0, 'end': len(text)})
    unit_id = pipeline.stable_digest({'stage': 'extracting', **binding,
        'start': 0, 'end': len(text), 'contextDigest': digest})
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    calls = []
    stub_native_provider(monkeypatch, lambda stage, _prompt: calls.append(stage) or {'entities': []})
    with native_extraction_owner(tmp_path / 'missing-budget', text=text) as store:
        original = {'units': [{'id': unit_id, 'start': 0, 'end': len(text),
            'contextDigest': digest, 'status': 'queued', 'attempts': 0, 'depth': 0}]}
        ExtractionRecords.work_plan(store, binding, False, original)
        result = pipeline._extract_window(text, SimpleNamespace(model_id='test', context_window_tokens=16384,
            max_output_tokens=1000), None, [], (0, len(text), text))
        assert result[2] is False
        updated = ExtractionRecords.work_plan(store, binding, False)
        assert len(updated['units']) == 1
        assert updated['units'][0]['status'] == 'succeeded'
        assert 'requestBudget' not in updated['units'][0]
        assert 'contextBudget' not in updated['units'][0]
    assert calls == ['entities']


def test_provider_context_rejection_remains_a_typed_window_failure(monkeypatch):
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])

    def extract(*_args, **_kwargs):
        raise pipeline.SemanticArtifactError('provider rejected full prompt', code='MODEL_CONTEXT_BUDGET_EXCEEDED',
            diagnostic={'origin': 'upstream_http_error', 'upstreamRequestSent': True})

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
    assert failure.value.diagnostic == {'finishReason': 'length', 'upstreamRequestSent': True}


def test_generation_length_finish_reason_keeps_provider_limit_and_usage_diagnostics():
    response = {
        'usage': {'prompt_tokens': 4120, 'completion_tokens': 8192},
        'choices': [{'finish_reason': 'length', 'message': {'content': '{"relations":'}}],
    }
    with pytest.raises(pipeline.ModelOutputError) as failure:
        pipeline._generation_content(response, 'structured_extraction', max_output_tokens=8192)
    assert failure.value.diagnostic == {
        'finishReason': 'length',
        'maxOutputTokens': 8192,
        'usage': {'prompt_tokens': 4120, 'completion_tokens': 8192},
        'upstreamRequestSent': True,
    }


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
    def extract(*_args, **_kwargs):
        calls.append('called')
        raise pipeline.ModelOutputError('model refused the request', code='MODEL_OUTPUT_REFUSED')
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    with pytest.raises(pipeline.SemanticArtifactError) as failure:
        pipeline._extract_window('abcdefghij', SimpleNamespace(model_id='test', context_window_tokens=100,
            max_output_tokens=50), None, [], (0, 10, 'abcdefghij'))
    assert failure.value.code == 'MODEL_OUTPUT_REFUSED'
    assert calls == ['called']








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


def test_generation_sends_full_prompt_and_schema_without_local_token_preflight(monkeypatch):
    relay = SimpleNamespace(
        model_id='opencc/deepseek-v4.1-flash', binding_id='opencc',
        context_window_tokens=128, max_output_tokens=64,
        base_url='http://not-used', authorization_env='TEST',
    )
    sent = []
    receipt = pipeline.ModelReceipt(id='receipt', operation='structured_extraction', provider='test',
        model=relay.model_id, input_digest='sha256:' + 'a' * 64, output_digest='sha256:' + 'b' * 64)
    def send(_relay, payload, _operation, **_kwargs):
        sent.append(payload)
        return {'model': relay.model_id,
            'choices': [{'finish_reason': 'stop', 'message': {'content': '{"entities": []}'}}]}, receipt
    monkeypatch.setattr(pipeline, '_relay_json', send)
    provider = pipeline._ProjectModelProvider(relay)
    source = '中' * 4096
    schema = {'type': 'object', 'properties': {'entities': {'type': 'array', 'items': {'type': 'object'}}}}
    assert provider.generate(source, response_schema=schema) == '{"entities": []}'
    assert len(sent) == 1
    assert source in sent[0]['messages'][0]['content']
    assert '"properties"' in sent[0]['messages'][0]['content']
    assert sent[0]['max_tokens'] == 64


def test_opencc_extraction_payload_disables_thinking():
    relay = SimpleNamespace(
        model_id='opencc/deepseek-v4.1-flash', binding_id='opencc',
        context_window_tokens=16384, max_output_tokens=8192,
    )
    payload = pipeline._generation_payload(relay, 'extract this', {'type': 'object'})
    assert payload['thinking'] == {'type': 'disabled'}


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
