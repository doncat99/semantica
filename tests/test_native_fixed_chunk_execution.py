from contextvars import ContextVar
from types import SimpleNamespace
import threading
import time

import pytest

from semantica.semantic_extract import methods


@pytest.mark.parametrize('workers', [16, 48])
def test_native_llm_chunk_pool_honors_request_limit_on_eight_cpus(monkeypatch, workers):
    import multiprocessing
    monkeypatch.setattr(multiprocessing, 'cpu_count', lambda: 8)
    rendezvous = threading.Barrier(workers, timeout=3)
    active = peak = 0
    lock = threading.Lock()
    completed = {}

    def run(value):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            rendezvous.wait()
            return value
        finally:
            with lock:
                active -= 1

    methods._extract_entities_chunked('', 'fixture', 'model', False, 4096,
        max_workers=workers, chunks=list(range(workers * 2)), chunk_runner=run,
        on_chunk_complete=lambda index, value: completed.__setitem__(index, value))
    assert peak == workers
    assert active == 0
    assert [completed[i] for i in range(workers * 2)] == list(range(workers * 2))


@pytest.mark.parametrize('workers', [1, 3])
def test_native_chunk_pool_preserves_scope_order_and_worker_limit(workers):
    scope = ContextVar('fixture_scope', default=None)
    token = scope.set('fixture-project')
    active = peak = 0
    lock = threading.Lock()
    completed = {}
    def run(value):
        nonlocal active, peak
        assert scope.get() == 'fixture-project'
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(.01)
        with lock:
            active -= 1
        return value * 2
    try:
        methods._extract_entities_chunked('', 'fixture', 'model', False, 4096,
            max_workers=workers, chunks=list(range(6)), chunk_runner=run,
            on_chunk_complete=lambda index, value: completed.__setitem__(index, value))
    finally:
        scope.reset(token)
    assert peak == workers
    assert [completed[i] for i in range(6)] == [0, 2, 4, 6, 8, 10]


def test_native_chunk_failure_does_not_repartition():
    calls = []
    def fail(value):
        calls.append(value)
        raise RuntimeError('fixture truncation')
    with pytest.raises(RuntimeError, match='fixture truncation'):
        methods._extract_entities_chunked('', 'fixture', 'model', False, 4096,
            max_workers=1, chunks=[(0, 4096)], chunk_runner=fail)
    assert calls == [(0, 4096)]


def test_native_planner_is_lossless_and_fixed():
    text = ('word 漢😀 ' * 1800) + ' ' * 9000
    chunks = list(methods._llm_text_chunks(text, 4096, 0))
    assert ''.join(c.text for c in chunks) == text
    assert all(0 < len(c.text) <= 4096 for c in chunks)
    assert all(c.text == text[c.start_index:c.end_index] for c in chunks)
    assert all(a.end_index == b.start_index for a, b in zip(chunks, chunks[1:]))


def test_relation_chunks_preserve_provider_and_restore_global_coordinates(monkeypatch):
    from semantica.semantic_extract.types import Entity, Relation
    text = 'Acme owns Engine. ' * 4
    chunks = methods._llm_text_chunks(text, 36, 0)
    chunk = chunks[-1]
    start = chunk.start_index
    a = Entity('Acme', 'ORG', start, start+4)
    b = Entity('Engine', 'PRODUCT', start+10, start+16)
    provider = object()
    def extract(body, entities, **options):
        assert options['provider_instance'] is provider
        assert body[entities[0].start_char:entities[0].end_char] == 'Acme'
        return [Relation(entities[0], 'owns', entities[1],
            metadata={'evidence_start': 0, 'evidence_end': 16})]
    monkeypatch.setattr(methods, 'extract_relations_llm', extract)
    values = methods._extract_relations_chunked(text, [a, b], 'fixture', 'model', False,
        36, chunk_overlap=0, max_workers=2, provider_instance=provider)
    assert len(values) == 1
    assert values[0].subject is a and values[0].object is b
    assert values[0].metadata['evidence_start'] == start
    assert a.start_char == start
