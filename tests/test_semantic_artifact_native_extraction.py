from tests.artifact_helpers import build_source_fixture
from tests.artifact_helpers import extract_source
import inspect
from types import SimpleNamespace

import pytest
import re
from pydantic import BaseModel

from semantica import semantic_publication_builder
from semantica.semantic_publication_builder import SemanticArtifactError
from semantica.semantic_artifact_schema import ModelReceipt
from semantica.semantic_extract.types import Entity, Relation
from semantica.utils.exceptions import ProcessingError


def test_worker_internal_failure_retains_code_location_without_source_content():
    from semantica.semantic_worker import _response
    try:
        raise SemanticArtifactError("private document contents", code="SEMANTIC_SELF_RELATION")
    except SemanticArtifactError as error:
        response = _response("request-1", False, error=error)
    diagnostic = response["error"]["diagnostic"]
    assert diagnostic["code"] == "SEMANTIC_SELF_RELATION"
    assert diagnostic["fault"]["function"] == "test_worker_internal_failure_retains_code_location_without_source_content"
    assert diagnostic["fault"]["line"] > 0
    assert "private document" not in str(diagnostic)


def test_parallel_extraction_failure_retains_task_and_window_context(monkeypatch):
    relay_failure = SemanticArtifactError(
        "structured_extraction relay returned HTTP 404",
        status=404,
        code="UPSTREAM_NOT_FOUND",
        retryable=True,
    )

    monkeypatch.setattr(
        semantic_publication_builder,
        "_source_windows",
        lambda parsed: type(parsed.windows)(parsed.text, [(12, 34)]),
    )

    def grounded(_text, **_kwargs):
        raise ProcessingError("grounded extraction failed") from relay_failure

    monkeypatch.setattr(semantic_publication_builder, "extract_grounded_window", grounded)

    with pytest.raises(SemanticArtifactError) as failure:
        extract_source(
            "prefix text " + "window content exactly", SimpleNamespace(model_id="model-1", extraction_window_chars=4096), object(), parallelism=1
        )

    assert failure.value.status == 404
    assert failure.value.code == "UPSTREAM_NOT_FOUND"
    assert failure.value.diagnostic["parallelTask"] == {
        "taskId": "0",
        "sourceIndex": 0,
        "windowStart": 12,
        "windowEnd": 34,
        "errorType": "ProcessingError",
        "attempts": 1,
        "errorMessage": "grounded extraction failed",
    }


def test_worker_internal_failure_keeps_parallel_task_context():
    from semantica.semantic_worker import _response

    error = ProcessingError("parallel task 3 failed")
    error.parallel_context = {
        "taskId": "3",
        "windowStart": 100,
        "windowEnd": 200,
        "errorType": "ProcessingError",
        "errorMessage": "parallel task 3 failed",
    }
    response = _response("request-2", False, error=error)

    assert response["error"]["diagnostic"]["parallelTask"] == {
        "taskId": "3",
        "windowStart": 100,
        "windowEnd": 200,
        "errorType": "ProcessingError",
        "errorMessage": "parallel task 3 failed",
    }


def test_build_parallelism_accepts_host_ceiling_and_rejects_overflow():
    from pydantic import TypeAdapter, ValidationError
    from typing import Annotated
    from semantica.semantic_artifact_schema import SemanticArtifactBuildRequest

    field = SemanticArtifactBuildRequest.model_fields["parallelism"]
    adapter = TypeAdapter(Annotated[int, *field.metadata])
    assert adapter.validate_python(48) == 48
    with pytest.raises(ValidationError):
        adapter.validate_python(49)


def test_semantic_artifact_extraction_uses_canonical_semantica_extractors(monkeypatch):
    calls = []

    class Provider:
        receipts = [ModelReceipt(
            id="receipt:extraction",
            operation="structured_extraction",
            provider="test",
            model="model-1",
            input_digest="sha256:" + "1" * 64,
            output_digest="sha256:" + "2" * 64,
        )]

    def grounded(text, **kwargs):
        calls.append(("grounded", text, kwargs))
        entities = [
            Entity("Reflective roofs", "measure", 0, 16, 0.9, {"mention_id": "mention:0", "span_occurrence": 0}),
            Entity("pedestrians", "population", 30, 41, 0.9, {"mention_id": "mention:1", "span_occurrence": 0}),
        ]
        relations = [Relation(
            entities[0], "shades", entities[1], 0.9,
            "Reflective roofs do not shade pedestrians.",
            {"qualifiers": {"polarity": "negative"}, "evidence_start": 0, "evidence_end": 42,
             "evidence_occurrence": 0, "subject_id": "mention:0", "object_id": "mention:1"},
        )]
        return entities, relations, Provider()

    monkeypatch.setattr(semantic_publication_builder, "_project_model_provider", lambda _relay: Provider())
    monkeypatch.setattr(semantic_publication_builder, "extract_grounded_window", grounded)
    monkeypatch.setattr(
        semantic_publication_builder,
        "_embed_texts",
        lambda texts, _relay, *, read_texts=None: ([[0.1, 0.2] for _ in (texts if texts is not None else read_texts())], ModelReceipt(
            id="receipt:embedding",
            operation="embedding",
            provider="test",
            model="embedding-1",
            input_digest="sha256:" + "3" * 64,
            output_digest="sha256:" + "4" * 64,
        )),
    )

    result, embeddings, receipts = extract_source(
        "Reflective roofs do not shade pedestrians.", SimpleNamespace(model_id="model-1", extraction_window_chars=4096), object()
    )

    assert [name for name, *_ in calls] == ["grounded"]
    assert calls[0][2]["extraction_spec"] is None
    assert result["entities"][0]["name"] == "Reflective roofs"
    assert result["relations"][0]["evidence"] == "Reflective roofs do not shade pedestrians."
    assert embeddings == [{"start_char": 0, "end_char": 42}]
    assert {receipt.operation for receipt in receipts} == {"structured_extraction", "embedding"}


def test_semantic_artifact_has_no_parallel_structured_extractor():
    source = inspect.getsource(semantic_publication_builder)
    assert "def _structured_extract" not in source
    assert "return _structured_extract" not in source
    assert "ThreadPoolExecutor" not in source
    assert "ParallelismManager" in source


def test_project_model_provider_uses_host_admitted_output_limit(monkeypatch):
    request = {}

    def relay_json(_relay, payload, operation, *, business_context=None):
        request.update(payload)
        return {
            "choices": [{"finish_reason": "stop", "message": {"content": '{"entities": []}'}}],
            "model": "model-1",
        }, ModelReceipt(
            id="receipt:extraction",
            operation=operation,
            provider="test",
            model="model-1",
            input_digest="sha256:" + "1" * 64,
            output_digest="sha256:" + "2" * 64,
        )

    monkeypatch.setattr(semantic_publication_builder, "_relay_json", relay_json)
    provider = semantic_publication_builder._project_model_provider(
        SimpleNamespace(model_id="model-1", max_output_tokens=32768)
    )

    assert provider.generate("prompt", max_tokens=2048) == '{"entities": []}'
    assert request["max_tokens"] == 32768


def test_native_extraction_preserves_relay_cause_without_duplicate_outer_retry(monkeypatch):
    relay_failure = SemanticArtifactError(
        "structured_extraction relay returned HTTP 500: INTERNAL_ERROR",
        status=500,
        code="INTERNAL_ERROR",
        retryable=True,
    )

    calls = []

    def grounded(_text, **_kwargs):
        calls.append(_text)
        raise ProcessingError("typed extraction failed") from relay_failure

    monkeypatch.setattr(semantic_publication_builder, "extract_grounded_window", grounded)

    with pytest.raises(SemanticArtifactError) as failure:
        extract_source(
            "Retryable source text", SimpleNamespace(model_id="model-1", extraction_window_chars=4096), object()
        )

    assert failure.value.status == 500
    assert failure.value.code == "INTERNAL_ERROR"
    assert len(calls) == 1
    assert failure.value.diagnostic["parallelTask"]["attempts"] == 1
    assert failure.value.retryable is True


def test_native_parallel_map_propagates_permanent_failure_for_fail_fast():
    calls = []

    def grounded(item):
        calls.append(item)
        if item == "permanent":
            raise SemanticArtifactError("unauthorized", status=401, retryable=False)
        return item

    with pytest.raises(ProcessingError) as failure:
        semantic_publication_builder._native_parallel_map(
            ["permanent", "queued"], grounded, parallelism=1
        )

    assert failure.value.retryable is False
    assert calls == ["permanent"]


def test_provider_preserves_permanent_relay_failure_through_structured_wrapper():
    from semantica.semantic_extract.providers import BaseProvider

    class Provider(BaseProvider):
        def generate(self, _prompt, **_kwargs):
            raise SemanticArtifactError("unauthorized", status=401, retryable=False)

    with pytest.raises(ProcessingError) as failure:
        Provider().generate_structured("return JSON", max_retries=1)

    assert failure.value.retryable is False
    assert isinstance(failure.value.__cause__, SemanticArtifactError)


def test_provider_does_not_retry_or_raw_fallback_permanent_relay_failure():
    from semantica.semantic_extract.providers import BaseProvider

    calls = []

    class Provider(BaseProvider):
        def generate(self, _prompt, **_kwargs):
            calls.append("generate")
            raise SemanticArtifactError("quota unavailable", status=503, retryable=False)

    with pytest.raises(ProcessingError) as failure:
        Provider().generate_typed("return JSON", dict, max_retries=3)

    assert calls == ["generate"]
    assert failure.value.retryable is False
    assert isinstance(failure.value.__cause__, SemanticArtifactError)


def test_provider_treats_relay_error_body_as_permanent_before_sdk_retry():
    from semantica.semantic_extract.providers import BaseProvider

    calls = []

    class Provider(BaseProvider):
        def generate(self, _prompt, **_kwargs):
            calls.append("generate")
            error = RuntimeError("gateway rejected request")
            error.status_code = 503
            error.body = {"error": {"code": "DEFAULT_SERVICE_QUOTA_UNAVAILABLE", "retryable": False}}
            raise error

    with pytest.raises(ProcessingError) as failure:
        Provider().generate_typed("return JSON", dict, max_retries=3)

    assert calls == ["generate"]
    assert failure.value.retryable is False


def test_provider_does_not_manual_fallback_for_unauthorized_sdk_error():
    from semantica.semantic_extract.providers import BaseProvider

    calls = []

    class Provider(BaseProvider):
        def generate(self, _prompt, **_kwargs):
            calls.append("generate")
            error = RuntimeError("unauthorized")
            error.status_code = 401
            raise error

    with pytest.raises(ProcessingError) as failure:
        Provider().generate_typed("return JSON", dict, max_retries=3)

    assert calls == ["generate"]
    assert failure.value.retryable is False


@pytest.mark.parametrize('content,valid', [('{"value":7}', True), ('{"value":"bad"}', False), ('not JSON', False)])
def test_typed_relay_uses_json_object_and_local_schema_without_fallback(monkeypatch, content, valid):
    class Output(BaseModel):
        value: int

    calls = []
    def relay_json(relay, payload, operation, **kwargs):
        calls.append(payload)
        assert payload['response_format'] == {'type': 'json_object'}
        assert '"properties"' in payload['messages'][0]['content']
        assert '"value"' in payload['messages'][0]['content']
        receipt = ModelReceipt(id='test', operation=operation, provider='test', model='model-1', input_digest='sha256:' + 'a' * 64, output_digest='sha256:' + 'b' * 64)
        return {'model': 'model-1', 'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]}, receipt

    monkeypatch.setattr(semantic_publication_builder, '_relay_json', relay_json)
    provider = semantic_publication_builder._project_model_provider(SimpleNamespace(model_id='model-1', max_output_tokens=32768))
    if valid:
        assert provider.generate_typed('Extract JSON', Output).value == 7
    else:
        with pytest.raises(ProcessingError):
            provider.generate_typed('Extract JSON', Output)
    assert len(calls) == (1 if valid else 3)


def test_typed_provider_keeps_relay_failure_as_its_cause(monkeypatch):
    class Output(BaseModel):
        entities: list = []

    relay_failure = SemanticArtifactError(
        "structured_extraction relay returned HTTP 500: INTERNAL_ERROR",
        status=500,
        code="INTERNAL_ERROR",
        retryable=True,
    )
    monkeypatch.setattr(
        semantic_publication_builder,
        "_relay_json",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(relay_failure),
    )
    provider = semantic_publication_builder._project_model_provider(
        SimpleNamespace(model_id="model-1", max_output_tokens=393216)
    )

    with pytest.raises(ProcessingError) as failure:
        provider.generate_typed("extract entities", Output, max_retries=1)

    assert failure.value.__cause__ is relay_failure


def test_native_empty_result_cache_restores_rejections_and_receipts(tmp_path, monkeypatch):
    from tests.artifact_helpers import stub_native_provider
    from tests.test_semantic_artifact import _request
    from tests.artifact_helpers import native_extraction_owner
    from semantica.semantic_artifact_schema import SemanticArtifactBuildRequest

    text = "The committee supervises reporting."
    path = tmp_path / "source.txt"
    path.write_text(text)
    calls = []
    def respond(stage, prompt):
        calls.append(stage)
        return {"entities": [{"text": " committee ", "label": "ORG", "occurrence": 0,
                              "confidence": 0.9, "attributes": {}}]}
    stub_native_provider(monkeypatch, respond)
    with native_extraction_owner(tmp_path / "native", text=text) as store:
        args = (text, SimpleNamespace(model_id="test"), None, (0, len(text), text), [])
        first, first_receipts, reused = semantic_publication_builder._extract_window_context(*args)
        second, receipts, restored = semantic_publication_builder._extract_window_context(*args)
    assert first == second
    assert first['entities'] == first['relations'] == []
    # Empty entity extraction never invokes/adopts a relations operation.
    assert first['native_entity_refs'] == {} and len(first['native_operations']) == 1
    assert calls == ["entities"] and not reused and restored
    assert receipts[0].id == first_receipts[0].id
    assert receipts[0].metadata["rejected_count"] > 0
    assert not list(tmp_path.rglob("extraction-entities-*.json"))


def test_native_owner_restores_identity_rejection_and_grounded_mention(tmp_path, monkeypatch):
    from tests.artifact_helpers import stub_native_provider
    from tests.test_semantic_artifact import _request
    from tests.artifact_helpers import native_extraction_owner
    from semantica.semantic_artifact_schema import SemanticArtifactBuildRequest

    text = 'Our ESG Committee supervises reporting.'
    path = tmp_path / 'source.txt'
    path.write_text(text)
    calls = []

    def respond(stage, prompt):
        calls.append(stage)
        if stage == 'relations':
            return {'relations': []}
        return {'entities': [dict(text='ESG Committee', label='ORG', occurrence=0,
            confidence=.9, attributes={}, identity_profile=dict(
                owner='Acme', evidence=text, evidence_occurrence=0))]}

    stub_native_provider(monkeypatch, respond)
    with native_extraction_owner(tmp_path / "native", text=text) as store:
        args = (text, SimpleNamespace(model_id='test'), None, (0, len(text), text), [])
        first, first_receipts, reused = semantic_publication_builder._extract_window_context(*args)
        second, receipts, restored = semantic_publication_builder._extract_window_context(*args)
    assert first == second
    assert len(first['entities']) == 1
    assert 'identity_profile' not in first['entities'][0].metadata
    assert calls == ['entities', 'relations'] and not reused and restored
    assert [receipt.id for receipt in receipts] == [receipt.id for receipt in first_receipts]
    assert any(item.metadata.get('rejected_count', 0) > 0 for item in receipts)


def test_source_assembly_preserves_relations_when_distinct_refs_share_identity(tmp_path):
    from semantica.semantic_artifact_schema import SourceBuildInput
    from semantica.source import source_content_revision
    path = tmp_path / 'source.txt'
    text = 'Fund owns Bond.'
    path.write_text(text)
    source = SourceBuildInput(filePath=str(path), sourceId='source-1',
        materialRevision=source_content_revision(path), name=path.name, mimeType='text/plain')
    result = {'entities': [
        {'id': 'a', 'name': 'Fund', 'type': 'organization', 'occurrence': 0},
        {'id': 'duplicate', 'name': 'Fund', 'type': 'organization', 'occurrence': 0},
        {'id': 'b', 'name': 'Bond', 'type': 'asset', 'occurrence': 0},
    ], 'relations': [
        {'subject': 'a', 'object': 'duplicate', 'predicate': 'owns', 'evidence': text,
         'evidence_occurrence': 0, 'qualifiers': {'polarity': 'positive'}},
        {'subject': 'a', 'object': 'b', 'predicate': 'owns', 'evidence': text,
         'evidence_occurrence': 0, 'qualifiers': {'polarity': 'positive'}},
    ]}
    built = build_source_fixture(source, False, result,
        (text, {'format': 'text'}, 'native', source.material_revision, 'text', '1'))
    assert len(built['entities']) == 2
    assert len(built['relations']) == len(built['assertions']) == 2
    assert built['relations'][0].source_entity_id == built['relations'][0].target_entity_id
    assert not built['representation'].metadata.get('rejected_candidates')


def test_identity_remap_preserves_collapsed_facts_through_native_graph(monkeypatch):
    from semantica.kg import GraphBuilder
    from semantica.semantic_artifact_schema import KnowledgeEntity
    calls = []
    original = GraphBuilder._remap_relationship_endpoints
    def tracked(self, relationships, entities):
        calls.append(True)
        return original(self, relationships, entities)
    monkeypatch.setattr(GraphBuilder, '_remap_relationship_endpoints', tracked)
    assertions = [SimpleNamespace(id='a1', subject_id='first', object_entity_id='second', evidence_ids=['proof'])]
    relations = [SimpleNamespace(id='r1', source_entity_id='first', target_entity_id='second', evidence_ids=['proof'])]
    entities = [KnowledgeEntity(id='canonical', canonical_name='Example', type='CONCEPT', evidence_ids=['proof'],
                               metadata={'mention_ids': ['first', 'second']})]
    kept_assertions, kept_relations = semantic_publication_builder._remap_identity_facts(
        assertions, relations, {'first': 'canonical', 'second': 'canonical'}, entities)
    assert [item.id for item in kept_assertions] == ['a1']
    assert [item.id for item in kept_relations] == ['r1']
    assert kept_relations[0].source_entity_id == kept_relations[0].target_entity_id == 'canonical'
    assert kept_assertions[0].subject_id == kept_assertions[0].object_entity_id == 'canonical'
    assert calls


def test_planned_extraction_windows_are_stable_and_bounded():
    from semantica.semantic_source_artifact import _NativeSourceWindows
    windows = _NativeSourceWindows('alpha ' * 2000,
        semantic_publication_builder._SourceWindowAddresses())
    windows.ranges.append(0, len(windows.text))
    first = semantic_publication_builder._planned_extraction_windows(windows)
    second = semantic_publication_builder._planned_extraction_windows(windows)
    first_ranges = [first.ranges[index] for index in range(len(first))]
    second_ranges = [second.ranges[index] for index in range(len(second))]
    assert first_ranges == second_ranges
    assert first_ranges[0][0] == 0 and first_ranges[-1][1] == len(windows.text)
    assert all(0 < end - start <= semantic_publication_builder.EXTRACTION_PLAN_WINDOW_CHARS
        for start, end in first_ranges)
    assert all(left[1] == right[0] for left, right in zip(first_ranges, first_ranges[1:]))


@pytest.mark.parametrize('interrupt', [False, True])
def test_fixed_native_windows_publish_nonempty_results_and_restore(tmp_path, monkeypatch, interrupt):
    from tests.artifact_helpers import native_extraction_owner, stub_native_provider
    pipeline = semantic_publication_builder
    text = 'Acme owns Engine.' + ' ' * (4096-len('Acme owns Engine.')) + 'Beta owns Motor.'
    calls = []
    drain = pipeline._BuildDrain()

    def respond(stage, prompt):
        calls.append((stage, prompt))
        names = ('Acme', 'Engine') if 'Acme owns Engine.' in prompt else ('Beta', 'Motor')
        if stage == 'entities':
            return {'entities': [dict(text=name, label='ORG', occurrence=0,
                attributes={}, confidence=.9) for name in names]}
        return {'relations': [dict(subject_id='mention:0', predicate='owns',
            object_id='mention:1', evidence=names[0] + ' owns ' + names[1] + '.',
            evidence_occurrence=0, confidence=.9, qualifiers={'polarity': 'positive'},
            supporting_refs=[])]}

    stub_native_provider(monkeypatch, respond)
    actual_extract = pipeline._extract_window_context

    def extract(source, relay, spec, item, context, formula, *, references_only=False):
        result = actual_extract(source, relay, spec, item, context, formula,
            references_only=references_only)
        if interrupt and len(calls) == 2:
            drain.stop(pipeline.SemanticArtifactError('fixture interruption', code='BUILD_DRAINING'))
        return result

    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: [])
    relay = SimpleNamespace(model_id='test', context_window_tokens=16384, max_output_tokens=4096)
    from semantica.semantic_extract.methods import _llm_text_chunks
    items = [(chunk.start_index, chunk.end_index, chunk.text) for chunk in _llm_text_chunks(text, 4096)]
    if interrupt:
        with native_extraction_owner(tmp_path / 'native-split', text=text):
            token = pipeline._active_build_drain.set(drain)
            try:
                with pytest.raises(pipeline.SemanticArtifactError, match='draining'):
                    for item in items:
                        pipeline._extract_window(text, relay, None, [], item)
            finally:
                pipeline._active_build_drain.reset(token)
        assert len(calls) == 2
    with native_extraction_owner(tmp_path / 'native-split', text=text):
        results = [pipeline._extract_window(text, relay, None, [], item) for item in items]
        assembled, receipts = pipeline._assemble_grounded_windows(items, results)
        assert {entity['name'] for entity in assembled['entities']} == {'Acme', 'Engine', 'Beta', 'Motor'}
        assert all(text[entity['_start']:entity['_end']] == entity['name']
            for entity in assembled['entities'])
        assert len(assembled['relations']) == 2
        assert len(receipts) == len({receipt.id for receipt in receipts}) == 4
        operations = set(assembled['native_operations'])
    with native_extraction_owner(tmp_path / 'native-split', text=text):
        resumed = [pipeline._extract_window(text, relay, None, [], item) for item in items]
        restored, restored_receipts = pipeline._assemble_grounded_windows(items, resumed)
        assert restored == assembled
        assert restored_receipts == receipts
        assert set(restored['native_operations']) == operations
    assert len(calls) == 4
    assert len(set(calls)) == 4
