"""Fixed native windows share one durable task and never expand on failure."""
from types import SimpleNamespace

import pytest

from semantica import semantic_publication_builder as builder
from semantica.semantic_source_artifact import _NativeSourceWindows
from semantica.triplet_store.extraction_records import ExtractionRecords
from tests.artifact_helpers import native_extraction_owner, stub_native_provider


def relay():
    return SimpleNamespace(model_id='test', context_window_tokens=16384, max_output_tokens=8192)


def test_native_splitter_plans_fixed_unicode_windows_without_losing_whitespace(monkeypatch):
    from semantica.split import TextSplitter
    calls = []
    split = TextSplitter.split
    def observe(self, text, **options):
        calls.append((self.chunk_size, self.chunk_overlap))
        return split(self, text, **options)
    monkeypatch.setattr(TextSplitter, 'split', observe)
    text = 'Alpha \u6f22\U0001f600' * 1400 + ' ' * 9000
    planned = builder._planned_extraction_windows(_NativeSourceWindows(text, [(0, len(text))]))
    ranges = list(planned.ranges)
    assert calls == [(4096, 0)]
    assert ranges[0][0] == 0 and ranges[-1][1] == len(text)
    assert all(0 < end-start <= 4096 for start, end in ranges)
    assert all(a[1] == b[0] for a, b in zip(ranges, ranges[1:]))
    assert ''.join(text[start:end] for start, end in ranges) == text


@pytest.mark.parametrize('code', ['MODEL_CONTEXT_BUDGET_EXCEEDED',
    'MODEL_OUTPUT_TRUNCATED', 'MODEL_OUTPUT_INCOMPLETE'])
def test_model_failure_keeps_exactly_one_task_and_request(tmp_path, monkeypatch, code):
    monkeypatch.setattr(builder, '_window_grounding_context', lambda *_: [])
    calls = []
    def fail(*args, **kwargs):
        calls.append(args[3])
        raise builder.SemanticArtifactError('fixture failure', code=code, retryable=False)
    monkeypatch.setattr(builder, '_extract_window_context', fail)
    text = 'Acme owns Engine.'
    with native_extraction_owner(tmp_path, text=text) as store:
        with pytest.raises(builder.SemanticArtifactError) as failure:
            builder._extract_window(text, relay(), None, [], (0, len(text), text))
        assert failure.value.code == code
        plan = ExtractionRecords.work_plan(store, {**builder._native_source_binding.get(), 'model': 'test'}, False)
        assert len(plan['units']) == 1
        assert plan['units'][0]['status'] == 'failed'
        assert plan['units'][0]['depth'] == 0
    assert calls == [(0, len(text), text)]


def test_fixed_window_restores_native_receipts_without_repeat_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, '_window_grounding_context', lambda *_: [])
    calls = []
    def respond(stage, prompt):
        calls.append(stage)
        return {'entities': []}
    stub_native_provider(monkeypatch, respond)
    text = 'Acme owns Engine.'
    args = (text, relay(), None, [], (0, len(text), text))
    with native_extraction_owner(tmp_path, text=text):
        first = builder._extract_window(*args)
    with native_extraction_owner(tmp_path, text=text):
        second = builder._extract_window(*args)
        assert second[2] is True
        assert second[0].contributions == first[0].contributions
    assert calls == ['entities']


def test_native_entity_prompt_and_schema_reach_relay_for_fixed_window(monkeypatch):
    relay = SimpleNamespace(model_id='test-model', binding_id='test-binding',
        context_window_tokens=128, max_output_tokens=64)
    text = '漢' * 4096
    calls = []
    receipt = builder.ModelReceipt(id='receipt:entities', operation='structured_extraction', provider='test',
        model=relay.model_id, input_digest='sha256:' + 'a' * 64, output_digest='sha256:' + 'b' * 64)
    def respond(_relay, payload, _operation, **_kwargs):
        calls.append(payload)
        return {'model': relay.model_id,
            'choices': [{'finish_reason': 'stop', 'message': {'content': '{"entities": []}'}}]}, receipt
    monkeypatch.setattr(builder, '_relay_json', respond)

    extracted, _, restored = builder._extract_window_context(text, relay, None,
        (0, len(text), text), [], False)

    assert extracted['entities'] == []
    assert not restored
    assert len(calls) == 1
    prompt = calls[0]['messages'][0]['content']
    assert text in prompt
    assert '"properties"' in prompt and '"entities"' in prompt
    assert calls[0]['max_tokens'] == relay.max_output_tokens


def test_provider_context_rejection_fails_one_fixed_window_without_expansion(tmp_path, monkeypatch):
    relay = SimpleNamespace(model_id='test-model', binding_id='test-binding',
        context_window_tokens=128, max_output_tokens=64)
    text = '漢' * 4096
    calls = []
    def reject(_relay, payload, _operation, **_kwargs):
        calls.append(payload)
        raise builder.SemanticArtifactError('provider context rejected request', status=400,
            code='MODEL_CONTEXT_BUDGET_EXCEEDED', retryable=False,
            diagnostic={'origin': 'upstream_http_error', 'upstreamRequestSent': True})
    monkeypatch.setattr(builder, '_relay_json', reject)
    monkeypatch.setattr(builder, '_window_grounding_context', lambda *_: [])
    with native_extraction_owner(tmp_path, text=text) as store:
        with pytest.raises(builder.ProcessingError) as failure:
            builder._extract_window(text, relay, None, [], (0, len(text), text))
        cause = failure.value.__cause__
        while cause is not None and getattr(cause, 'code', None) != 'MODEL_CONTEXT_BUDGET_EXCEEDED':
            cause = cause.__cause__
        assert cause is not None
        plan = ExtractionRecords.work_plan(store, {**builder._native_source_binding.get(), 'model': relay.model_id}, False)
        assert len(plan['units']) == 1
        assert plan['units'][0]['status'] == 'failed'
        assert plan['units'][0]['depth'] == 0
        assert plan['units'][0].get('children') is None
    assert len(calls) == 1


def test_fixed_window_rejects_oversize_input_before_native_extraction(monkeypatch):
    calls = []
    monkeypatch.setattr(builder, '_extract_window_context', lambda *a, **k: calls.append(a))
    with pytest.raises(builder.SemanticArtifactError) as failure:
        builder._extract_window('x' * 4097, relay(), None, [], (0, 4097, 'x' * 4097))
    assert failure.value.code == 'EXTRACTION_WINDOW_INVALID'
    assert calls == []


def test_native_parallelism_uses_requested_worker_limit():
    import threading
    import time
    for parallelism in (1, 3):
        active = peak = 0
        lock = threading.Lock()
        def handler(value):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(.02)
            with lock:
                active -= 1
            return value * 2
        assert builder._native_parallel_map(list(range(6)), handler, parallelism) == [0, 2, 4, 6, 8, 10]
        assert peak == parallelism


def _fixed_restart_phase(root, phase):
    from pathlib import Path
    import json
    text = 'Acme owns Engine.'
    path = Path(root) / 'calls.jsonl'
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(builder, '_window_grounding_context', lambda *_: [])
        def respond(stage, prompt):
            with path.open('a') as handle:
                handle.write(json.dumps(stage) + '\n')
            if stage == 'entities':
                return {'entities': [dict(text='Acme', label='ORG', occurrence=0, confidence=.9, attributes={})]}
            if phase == 'interrupt':
                raise RuntimeError('fixture interruption before relation acceptance')
            return {'relations': []}
        stub_native_provider(patch, respond)
        with native_extraction_owner(root, text=text) as store:
            args = (text, relay(), None, [], (0, len(text), text))
            if phase == 'interrupt':
                with pytest.raises(builder.ProcessingError, match='fixture interruption'):
                    builder._extract_window(*args)
            else:
                result = builder._extract_window(*args)
                assert result[2] is (phase == 'reuse')
            plan = ExtractionRecords.work_plan(store, {**builder._native_source_binding.get(), 'model': 'test'}, False)
            assert len(plan['units']) == 1
            assert plan['units'][0]['status'] == ('failed' if phase == 'interrupt' else 'succeeded')


def test_fixed_window_partial_completion_survives_separate_processes(tmp_path):
    import json
    import subprocess
    import sys
    for phase in ('interrupt', 'resume', 'reuse'):
        result = subprocess.run([sys.executable, '-c',
            'from tests.test_fixed_extraction_windows import _fixed_restart_phase; '
            'import sys; _fixed_restart_phase(sys.argv[1], sys.argv[2])',
            str(tmp_path), phase], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
    assert [json.loads(line) for line in (tmp_path/'calls.jsonl').read_text().splitlines()] == [
        'entities', 'relations', 'relations']


def test_whitespace_window_completes_without_model_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, '_window_grounding_context', lambda *_: [])
    def forbidden(*args):
        raise AssertionError('whitespace must not invoke model')
    stub_native_provider(monkeypatch, forbidden)
    text = ' ' * 4096
    with native_extraction_owner(tmp_path, text=text):
        first = builder._extract_window(text, relay(), None, [], (0, len(text), text))
    with native_extraction_owner(tmp_path, text=text):
        second = builder._extract_window(None, relay(), None, [], (0, len(text)))
    assert first[0].contributions == second[0].contributions
    assert second[2]
