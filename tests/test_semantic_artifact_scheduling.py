import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from semantica import semantic_publication_builder as builder
from semantica.pipeline.parallelism_manager import ParallelismManager, Task
from semantica.semantic_artifact_schema import DocumentProcessingProfile, RecipeRef
from semantica.semantic_artifact_schema import SourceBuildInput
from semantica.source import source_content_revision
from tests.artifact_helpers import native_parsed_fixture


def scheduling_request(tmp_path, materials, parallelism, *, window_chars=1):
    sources, refs = [], []
    for source_id, text in materials:
        path = tmp_path / f'{source_id}.txt'
        path.write_text(text)
        source = SourceBuildInput(sourceId=source_id, materialRevision=source_content_revision(path),
            filePath=str(path), name=path.name, mimeType='text/plain')
        # Control the producer address seam, so scheduling still consumes the
        # canonical installed index and its real bounded native text reader.
        from semantica import semantic_document_reader as reader
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(reader, 'source_text_windows', lambda value: (
                (start, min(len(value), start+window_chars))
                for start in range(0, len(value), window_chars)))
            parsed = native_parsed_fixture(source)
        sources.append((source, False, parsed))
        refs.append(SimpleNamespace(source_id=source_id,
                                    representation_revision=parsed.document['representation_revision']))
    relay = SimpleNamespace(binding_id='test', model_id='test-model', context_window_tokens=500000, max_output_tokens=32768)
    request = SimpleNamespace(parallelism=parallelism, project_id='fixture-project',
        parsed_sources=refs, relays={'model': relay, 'embedding': None},
        recipe=RecipeRef(id='model', version='1'),
        document_processing=DocumentProcessingProfile(mode='local'))
    return sources, request


def test_healthy_relay_is_parallel_and_recovery_is_single_probe():
    gate = builder._RelayCooldown()
    barrier = threading.Barrier(4)
    def healthy():
        with gate.admit():
            barrier.wait(timeout=2)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: healthy(), range(4)))
    with pytest.raises(builder.SemanticArtifactError):
        with gate.admit():
            raise builder.SemanticArtifactError('cooldown', retryable=True, retry_after_ms=80)
    started = time.monotonic()
    probe_entered, release = threading.Event(), threading.Event()
    entries = []
    def probe(index):
        with gate.admit():
            entries.append(index)
            if len(entries) == 1:
                probe_entered.set()
                assert release.wait(2)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(probe, i) for i in range(4)]
        assert probe_entered.wait(2)
        assert time.monotonic() - started >= .07
        assert len(entries) == 1
        release.set()
        for future in futures:
            future.result(timeout=2)
    assert len(entries) == 4


def test_fixed_native_progress_restarts_from_accepted_windows(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner, stub_native_provider
    from semantica.semantic_source_artifact import _NativeSourceLocations
    sources, request = scheduling_request(tmp_path, [('source-a', 'Acme. Beta. Gamma.')],
        1, window_chars=6)
    request.relays['model'].model_id = 'test'
    request.relays['embedding'] = None
    calls = []
    def respond(stage, prompt):
        calls.append(stage)
        return {'entities': []}
    stub_native_provider(monkeypatch, respond)
    monkeypatch.setattr(builder, '_embedding_windows', lambda windows, relay: windows)
    monkeypatch.setattr(builder, '_embed_source_range', lambda *args: ([], SimpleNamespace()))
    monkeypatch.setattr(builder, '_assemble_source_results', lambda *args, **kwargs: 'accepted')
    with native_extraction_owner(tmp_path/'native', request=request):
        source, _, parsed = sources[0]
        binding = dict(project=request.project_id, source=source.source_id, material=source.material_revision,
            representation=request.parsed_sources[0].representation_revision,
            recipe=builder._extraction_recipe(request), specification='none', parser=parsed.processing_revision)
        token = builder._native_source_binding.set(binding)
        ranges = builder._native_source_ranges.set(parsed.native_ranges)
        try:
            window = builder._source_windows(parsed).ranges[0]
            builder._extract_window(parsed.text, request.relays['model'], None,
                _NativeSourceLocations(parsed.reader), window)
        finally:
            builder._native_source_ranges.reset(ranges)
            builder._native_source_binding.reset(token)
        events = []
        builder._extract_project_sources(sources, request, events.append)
        extraction = [event['metadata'] for event in events if event['stage'] == 'extracting']
        assert extraction[0]['completedChunks'] == extraction[0]['completedWorkUnits'] == 1
        assert extraction[-1]['completedChunks'] == extraction[-1]['totalChunks']
        assert extraction[-1]['completedWorkUnits'] == extraction[-1]['totalWorkUnits']
        assert all(a['completedChunks'] <= b['completedChunks'] for a, b in zip(extraction, extraction[1:]))
        assert len(calls) == extraction[-1]['totalChunks']


def test_draining_wakes_cooldown_without_sending_another_request():
    drain = builder._BuildDrain()
    gate = builder._RelayCooldown()
    with pytest.raises(builder.SemanticArtifactError):
        with gate.admit(drain):
            raise builder.SemanticArtifactError('timeout', retryable=True, retry_after_ms=60000)
    entered = threading.Event()
    def waiting():
        entered.set()
        with gate.admit(drain):
            pytest.fail('draining must not admit a new paid request')
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(waiting)
        assert entered.wait(1)
        drain.stop(builder.SemanticArtifactError('quota', retryable=False))
        with pytest.raises(builder.SemanticArtifactError, match='draining'):
            future.result(timeout=1)


def test_provider_retry_wait_is_interruptible_and_not_counted_as_a_retry():
    drain = builder._BuildDrain()
    entered = threading.Event()
    counts = {}
    def activity(key, delta, unit_id):
        assert unit_id is None
        counts[key] = counts.get(key, 0) + delta
        if key == 'waitingRequests' and delta > 0:
            entered.set()
    def wait():
        token = builder._active_build_drain.set(drain)
        activity_token = builder._active_build_activity.set(activity)
        try:
            builder._ProjectModelProvider(SimpleNamespace(model_id='test'))._wait_for_typed_retry(60)
        finally:
            builder._active_build_activity.reset(activity_token)
            builder._active_build_drain.reset(token)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(wait)
        assert entered.wait(1)
        drain.stop(builder.SemanticArtifactError('quota', retryable=False))
        with pytest.raises(builder.SemanticArtifactError, match='draining'):
            future.result(timeout=1)
    assert counts == {'waitingRequests': 0}


def test_task_retry_wait_does_not_admit_or_count_retry_after_stop():
    stop = threading.Event()
    attempts, retries = [], []
    def fail():
        attempts.append(1)
        stop.set()
        raise builder.SemanticArtifactError('timeout', retryable=True, retry_after_ms=60000)
    from semantica.pipeline.parallelism_manager import _execute_task
    result = _execute_task(Task('task', fail, max_attempts=2, stop_event=stop,
        on_retry=lambda *args: retries.append(args)))
    assert not result.success and result.attempts == 1
    assert attempts == [1] and retries == []


def test_drain_preserves_completed_window_and_stops_next_window(monkeypatch):
    drain = builder._BuildDrain()
    completed, calls = [], []
    monkeypatch.setattr(builder, '_window_grounding_context', lambda *args: {})
    relay = SimpleNamespace(context_window_tokens=16384, max_output_tokens=8192)
    def extract(*args, **kwargs):
        calls.append(1)
        drain.stop(builder.SemanticArtifactError('quota', retryable=False))
        return {'entities': [], 'relations': []}, [], False
    monkeypatch.setattr(builder, '_extract_window_context', extract)
    token = builder._active_build_drain.set(drain)
    activity = builder._active_build_activity.set(
        lambda key, delta, unit_id: completed.append((key, delta, unit_id)))
    try:
        assert builder._extract_window('a', relay, None, None, (0, 1))[0] == {'entities': [], 'relations': []}
        with pytest.raises(builder.SemanticArtifactError, match='draining'):
            builder._extract_window('b', relay, None, None, (0, 1))
    finally:
        builder._active_build_activity.reset(activity)
        builder._active_build_drain.reset(token)
    assert calls == [1]
    assert completed == [('completedBatches', 1, None)]


def test_permanent_failure_drains_requests_and_prevents_followup_batches(tmp_path, monkeypatch):
    entered = threading.Barrier(2)
    release = threading.Event()
    calls, saved, events = [], [], []
    def relay(*args):
        index = args[1]['index']
        calls.append(index)
        entered.wait(timeout=2)
        if index == 0:
            raise builder.SemanticArtifactError('quota denied', code='QUOTA_DENIED', retryable=False)
        assert release.wait(2)
        return {}, SimpleNamespace()
    monkeypatch.setattr(builder, '_relay_uncached', relay)
    def extract(text, relay, spec, locations, item, formula_semantics):
        builder._relay_json(relay, {'index': item[0]}, 'extraction')
        saved.append(item[0])
        try:
            builder._relay_json(relay, {'index': 99}, 'extraction')
        except builder.SemanticArtifactError as error:
            from semantica.utils.exceptions import ProcessingError
            wrapped = ProcessingError('typed provider stopped')
            wrapped.__cause__ = error
            raise builder._typed_extraction_error(wrapped) from wrapped
        pytest.fail('followup request must not run')
    def progress(event):
        events.append(event)
        if event['metadata'].get('state') == 'draining':
            release.set()
    monkeypatch.setattr(builder, '_extract_window', extract)
    sources, request = scheduling_request(tmp_path, [('source-a', 'abcd')], 2)
    request.relays['model'].base_url = 'test://relay'
    with pytest.raises(builder.SemanticArtifactError, match='quota denied'):
        builder._extract_project_sources(sources, request, progress)
    assert sorted(calls) == [0, 1]
    assert saved == [1]
    draining = [e['metadata'] for e in events if e['metadata'].get('state') == 'draining']
    assert draining and draining[0]['failure']['code'] == 'QUOTA_DENIED'
    assert draining[0]['sourceProgress'][0]['inFlightRequests'] == 1
    assert events[-1]['metadata']['state'] == 'failed'
    assert events[-1]['metadata']['sourceProgress'][0]['completedRequests'] == 1
    assert events[-1]['metadata']['retryCount'] == 0
    assert events[-1]['metadata']['sourceProgress'][0]['retryCount'] == 0
    assert events[-1]['metadata']['sourceProgress'][0]['failedChunks'] == 1
    assert events[-1]['metadata']['sourceProgress'][0]['interruptedChunks'] == 1


def test_global_queue_interleaves_sources_preserves_order_and_budget(tmp_path, monkeypatch):
    lock = threading.Lock()
    active = peak = 0
    calls = []
    def extract(text, relay, spec, locations, item, formula_semantics):
        assert formula_semantics is False
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            calls.append(text[item[0]:item[1]])
        time.sleep(.01)
        with lock:
            active -= 1
        return ({'entities': [], 'relations': []}, [], False)
    monkeypatch.setattr(builder, '_extract_window', extract)
    monkeypatch.setattr(builder, '_embed_source_range', lambda windows, index, relay: ([[1.]], SimpleNamespace()))
    sources, request = scheduling_request(tmp_path, [('source-a', 'abc'), ('source-b', 'xy')], 2)
    events = []
    result = builder._extract_project_sources(sources, request, events.append)
    assert peak == 2
    # Submission interleaves sources; worker start order is not deterministic.
    assert sorted(calls[:2]) == ['a', 'x']
    assert [len(value[1]) for value in result] == [3, 2]
    assert [[chunk['start_char'] for chunk in value[1]] for value in result] == [[0, 1, 2], [0, 1]]
    counts = [event['metadata']['completedChunks'] for event in events if event['stage'] == 'extracting']
    assert counts[0] == 0 and counts[-1] == 5
    assert counts == sorted(counts)
    initial = events[0]['metadata']['sourceProgress']
    assert [(s['sourceId'], s['completedChunks'], s['totalChunks'], s['state']) for s in initial] == [('source-a', 0, 3, 'queued'), ('source-b', 0, 2, 'queued')]
    extracting = [event for event in events if event['stage'] == 'extracting']
    assert any(row['inFlightChunks'] > 0 for event in extracting for row in event['metadata']['sourceProgress'])
    final = extracting[-1]['metadata']['sourceProgress']
    assert [(s['sourceId'], s['completedChunks'], s['totalChunks'], s['state']) for s in final] == [('source-a', 3, 3, 'completed'), ('source-b', 2, 2, 'completed')]
    assert all(sum(s['completedChunks'] for s in event['metadata']['sourceProgress']) == event['metadata']['completedChunks'] for event in events)


def test_restore_coalesces_warnings_without_blocking_worker_lock(tmp_path, monkeypatch):
    calls, events = [], []
    receipt = SimpleNamespace(metadata={'rejected_count': 100})
    def extract(*args):
        calls.append(args)
        return ({'entities': [], 'relations': []}, [receipt], True)
    monkeypatch.setattr(builder, '_extract_window', extract)
    monkeypatch.setattr(builder, '_embed_source_range', lambda windows, index, relay: ([[1.]], SimpleNamespace()))
    def progress(event):
        if event['stage'] == 'extracting' and any(r['inFlightChunks'] for r in event['metadata']['sourceProgress']):
            # A slow stdout consumer cannot hold the source-state lock.
            deadline = time.monotonic() + 2
            while len(calls) < 20 and time.monotonic() < deadline:
                time.sleep(.001)
            assert len(calls) == 20
        events.append(event)
    sources, request = scheduling_request(tmp_path, [('source-a', 'a' * 20)], 4)
    builder._extract_project_sources(sources, request, progress)
    extraction = [e for e in events if e['stage'] == 'extracting']
    assert len(extraction) < 10
    assert extraction[-1]['metadata']['warningCount'] == 2000
    assert extraction[-1]['metadata']['restoredChunks'] == 20
    assert receipt.metadata == {'rejected_count': 100}
    warnings = [warning for event in extraction for warning in event['metadata'].get('warnings', [])]
    assert len(warnings) == 20
    assert len({warning['windowStart'] for warning in warnings}) == 20
    assert all(warning['diagnostic'] == {'rejectedCount': 100} for warning in warnings)


@pytest.mark.parametrize('stage', ['extracting', 'embedding'])
def test_source_failure_waits_for_active_chunks_to_settle(tmp_path, monkeypatch, stage):
    entered = threading.Barrier(2)
    release = threading.Event()
    events = []

    def work(index):
        entered.wait(timeout=3)
        if index == 0:
            raise builder.SemanticArtifactError('denied', retryable=False)
        assert release.wait(3)

    def extract(text, relay, spec, locations, item, formula_semantics):
        if stage == 'extracting':
            work(item[0])
        return ({'entities': [], 'relations': []}, [], False)

    def embed(windows, index, relay):
        work(index)
        return ([[1.]], SimpleNamespace())

    def progress(event):
        events.append(event)
        if event['stage'] == stage:
            row = event['metadata']['sourceProgress'][0]
            if row['failedChunks'] and row['inFlightChunks']:
                release.set()

    monkeypatch.setattr(builder, '_extract_window', extract)
    monkeypatch.setattr(builder, '_embed_source_range', embed)
    sources, request = scheduling_request(tmp_path, [('source-a', 'ab')], 2)
    with pytest.raises(Exception, match='denied'):
        builder._extract_project_sources(sources, request, progress)
    rows = [e['metadata']['sourceProgress'][0] for e in events if e['stage'] == stage]
    active_failures = [row for row in rows if row['failedChunks'] and row['inFlightChunks']]
    assert active_failures
    assert all(row['state'] == 'running' for row in active_failures)
    assert rows[-1]['state'] == 'failed'
    assert rows[-1]['inFlightChunks'] == 0
    assert rows[-1]['failedChunks'] == 1
    assert rows[-1]['completedChunks'] == 1


def test_rejected_receipts_without_progress_do_not_wait_for_a_consumer(tmp_path, monkeypatch):
    receipt = SimpleNamespace(metadata={'rejected_count': 1})
    monkeypatch.setattr(builder, '_extract_window', lambda *args:
        ({'entities': [], 'relations': []}, [receipt] * 129, True))
    monkeypatch.setattr(builder, '_embed_source_range', lambda *args: ([[1.]], SimpleNamespace()))
    sources, request = scheduling_request(tmp_path, [('source-a', 'a')], 1)
    result = builder._extract_project_sources(sources, request, None)
    assert len(result) == 1


def test_exhausted_transient_failure_stops_dispatching_new_chunks():
    calls = []
    def fail(index):
        calls.append(index)
        raise builder.SemanticArtifactError('offline', retryable=True)
    results = ParallelismManager(max_workers=1).execute_parallel([Task(str(i), fail, (i,)) for i in range(10)], fail_fast=True)
    assert calls == [0]
    assert len(results) == 1 and not results[0].success


def test_typed_retry_respects_gateway_delay_and_permanent_failure(monkeypatch):
    from pydantic import BaseModel
    from semantica.semantic_extract.providers import BaseProvider
    from semantica.semantic_extract import providers
    from semantica.utils.exceptions import ProcessingError
    class Result(BaseModel):
        value: int
    class Provider(BaseProvider):
        def generate(self, prompt, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise builder.SemanticArtifactError('cooldown', retryable=self.retryable, retry_after_ms=29845)
            return '{"value":7}'
        def generate_structured(self, prompt, **kwargs):
            raise AssertionError('typed generation must not add another structured retry loop')
    delays = []
    monkeypatch.setattr(providers.time, 'sleep', delays.append)
    provider = Provider()
    provider.calls, provider.retryable = 0, True
    assert provider.generate_typed('test', Result, max_retries=2).value == 7
    assert delays == [29.845]
    provider.calls, provider.retryable = 0, False
    delays.clear()
    with pytest.raises(ProcessingError):
        provider.generate_typed('test', Result, max_retries=2)
    assert provider.calls == 1
    assert delays == []


@pytest.mark.parametrize("window", [(500, 900, 'text'), [500, 900, 'text']])
def test_flattened_failure_reports_actual_window_offsets(window):
    def fail(item):
        raise builder.SemanticArtifactError('offline', retryable=True)
    with pytest.raises(Exception) as failure:
        builder._native_parallel_map([(2, 4, window)], fail, 1)
    assert failure.value.parallel_context['sourceIndex'] == 2
    assert failure.value.parallel_context['windowStart'] == 500
    assert failure.value.parallel_context['windowEnd'] == 900


def test_project_progress_reserves_late_work_and_does_not_advance_on_heartbeats():
    events = []
    for stage, (lower, upper) in builder._PROJECT_PROGRESS_RANGES.items():
        with builder._project_progress(events.append, stage) as metadata:
            metadata['completedSources'] = 1
        assert events[-2]['percent'] == lower
        assert events[-1]['percent'] == upper
        assert events[-1]['metadata']['state'] == 'completed'
    assert max(event['percent'] for event in events) == 99
    failed = []
    with pytest.raises(ValueError), builder._project_progress(failed.append, 'artifact_writing'):
        raise ValueError('invalid evidence')
    assert failed[-1]['percent'] == 96
    assert failed[-1]['metadata']['state'] == 'failed'


def test_project_progress_reports_explicit_classification_batch_percent():
    events = []
    with builder._project_progress(events.append, 'source_classification') as metadata:
        metadata.report(completedSources=0, totalSources=1, completedBatches=0, totalBatches=3, _percent=42)
        metadata.report(completedBatches=1, totalBatches=3, _percent=49)
        metadata.report(completedBatches=3, totalBatches=3, _percent=62)
    running = [event for event in events if event['metadata']['state'] == 'running']
    assert [event['percent'] for event in running[-3:]] == [42, 49, 62]
    assert running[-2]['metadata']['completedBatches'] == 1
    assert running[-2]['metadata']['totalBatches'] == 3
    assert '_percent' not in running[-2]['metadata']
    assert events[-1]['percent'] == 62
