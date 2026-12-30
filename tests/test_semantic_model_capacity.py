"""Model capacity comes from the admitted relay, not a global byte ceiling."""
import json
import io
import urllib.error
from types import SimpleNamespace

import pytest
from semantica import semantic_publication_builder as builder


def relay(context=500_000, output=32768):
    return SimpleNamespace(authorization_env='TEST_CAPACITY_TOKEN', base_url='http://localhost/model',
                          context_window_tokens=context, max_output_tokens=output)


def test_large_valid_request_passes_old_byte_ceiling(monkeypatch):
    monkeypatch.setenv('TEST_CAPACITY_TOKEN', 'offline')
    class Sent(Exception): pass
    def send(request, **kwargs):
        assert len(request.data) > 80_000
        raise Sent()
    monkeypatch.setattr(builder.urllib.request, 'urlopen', send)
    with pytest.raises(Sent):
        builder._relay_uncached(relay(), {'messages': [{'role': 'user', 'content': '汉' * 30_000}]},
                                'structured_extraction')


@pytest.mark.parametrize('operation', ['structured_extraction', 'classification', 'report'])
def test_json_bytes_are_not_model_tokens(monkeypatch, operation):
    monkeypatch.setenv('TEST_CAPACITY_TOKEN', 'offline')
    payload = {'messages': [{'role': 'user', 'content': '汉' * 200}],
               'response_format': {'schema': {'description': 'schema' * 100}}}
    class Sent(Exception): pass
    def send(request, **kwargs):
        assert json.loads(request.data) == payload
        raise Sent()
    monkeypatch.setattr(builder.urllib.request, 'urlopen', send)
    with pytest.raises(Sent):
        builder._relay_uncached(relay(2000, 1000), payload, operation)


def test_gateway_context_error_is_preserved(monkeypatch):
    monkeypatch.setenv('TEST_CAPACITY_TOKEN', 'offline')
    error = {'code': 'MODEL_CONTEXT_BUDGET_EXCEEDED', 'retryable': False,
             'upstreamRequestId': 'fixture-request',
             'diagnostic': {'origin': 'upstream_http_error', 'upstreamRequestSent': True}}
    def send(request, **kwargs):
        raise urllib.error.HTTPError(request.full_url, 400, 'context limit', {},
            io.BytesIO(json.dumps({'error': error}).encode()))
    monkeypatch.setattr(builder.urllib.request, 'urlopen', send)
    with pytest.raises(builder.SemanticArtifactError) as failure:
        builder._relay_uncached(relay(2000, 1000), {'prompt': '汉' * 2000}, 'structured_extraction')
    assert failure.value.code == 'MODEL_CONTEXT_BUDGET_EXCEEDED'
    assert failure.value.status == 400
    assert failure.value.retryable is False
    assert failure.value.upstream_request_id == 'fixture-request'
    assert failure.value.diagnostic == error['diagnostic']


def test_embedding_is_not_subject_to_generation_output_budget(monkeypatch):
    monkeypatch.setenv('TEST_CAPACITY_TOKEN', 'offline')
    class Sent(Exception): pass
    def send(*args, **kwargs): raise Sent()
    monkeypatch.setattr(builder.urllib.request, 'urlopen', send)
    with pytest.raises(Sent):
        builder._relay_uncached(SimpleNamespace(authorization_env='TEST_CAPACITY_TOKEN', base_url='http://localhost/embed'),
                                {'input': ['x' * 81_000]}, 'embedding')
