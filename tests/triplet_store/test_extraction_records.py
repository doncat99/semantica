"""Lossless typed native fields; no retained extraction quote or opaque body."""
import gc

import pytest

from semantica.semantic_extract.schema import ExtractionSpecification
from semantica.semantic_extract.types import Entity, Relation
from semantica.triplet_store.oxigraph_store import OxigraphStore
from semantica.triplet_store.extraction_records import ExtractionRecords, F
from semantica.utils.exceptions import ProcessingError


TEXT = "Acme owns Engine in 2026."
RANGES = [dict(nativeRef='#/document/text', start=0, end=len(TEXT), windowStart=0, windowEnd=len(TEXT))]


def binding():
    return dict(project="p", source="s", material="m", representation="r", recipe="recipe", model="model", specification="spec", parser="parser", grounding="grounding", window_start=100, window_end=100 + len(TEXT))


def entity(name, offset, index):
    return Entity(name, "ORG", offset, offset + len(name), .7, {"mention_id": "mention:" + str(index), "span_occurrence": 0, "model": "model", "provider": "fixture", "extraction_method": "llm_typed"})


def test_extraction_write_and_restart_use_the_same_fact_byte_budget(tmp_path):
    from semantica.triplet_store.extraction_records import MAX_BYTES
    store = OxigraphStore(tmp_path / 'facts')
    bound = binding()
    records = ExtractionRecords(store, bound, 'entities')
    records.grounding(RANGES, TEXT)
    values = [entity('Acme', 0, index) for index in range(280)]
    for index, value in enumerate(values):
        records.write_entity(value, index, TEXT, None)
    records.add(records.operation, 'nativeGroundingDigest', records.grounding(RANGES, TEXT))
    facts = [quad for quad in records.quads if quad.subject != records.operation]
    triple_bytes = len(" .\n".join(str(q.subject) + " " + str(q.predicate) + " " + str(q.object) for q in records.quads).encode())
    quad_bytes = sum(len(str(q).encode()) for q in facts)
    assert triple_bytes < MAX_BYTES - 4096
    assert quad_bytes > MAX_BYTES
    receipt = records.commit(len(values), 'paid')
    assert receipt['count'] == len(values)
    store.close()
    store = OxigraphStore(tmp_path / 'facts')
    assert store.extraction_receipt(bound, 'entities') == receipt
    assert store.read_extraction(bound, 'entities', text=TEXT, native_ranges=RANGES) == values
    # A real missing fact remains corruption, independently of byte accounting.
    node = ExtractionRecords(store, bound, 'entities').entity_node(values[0])
    missing = next(store.store.quads_for_pattern(node, store._oxigraph.NamedNode(F+'name'), None, None))
    store.store.remove(missing)
    assert store.extraction_receipt(bound, 'entities') == receipt
    with pytest.raises(ProcessingError, match='facts missing or corrupt'):
        store.audit_extraction(bound, 'entities')
    with pytest.raises(ProcessingError, match='missing'):
        store.read_extraction(bound, 'entities', text=TEXT, native_ranges=RANGES)
    store.close()


def test_extraction_atomic_payload_budget_rejects_before_writing(tmp_path):
    store = OxigraphStore(tmp_path / 'facts')
    bound = binding()
    records = ExtractionRecords(store, bound, 'entities')
    records.grounding(RANGES, TEXT)
    for index in range(420):
        records.write_entity(entity('Acme', 0, index), index, TEXT, None)
    with pytest.raises(ProcessingError, match='atomic byte budget'):
        records.commit(420, 'paid')
    assert store.extraction_receipt(bound, 'entities') is None
    assert not list(store.store.quads_for_pattern(None, None, None, records.graph))
    store.close()


def test_model_receipt_budget_metadata_roundtrips_after_restart(tmp_path):
    store = OxigraphStore(tmp_path / "receipt-budget")
    bound = binding()
    receipt = dict(id="paid-budget", operation="structured_extraction", provider="fixture",
                   model="model", input_digest="input", output_digest="output",
                   metadata={"estimatedInputTokens": 321, "inputTokenBudget": 8100,
                             "reservedOutputTokens": 1000, "capacityBufferTokens": 900})
    try:
        records = ExtractionRecords(store, bound, "entities")
        records.adopt([], text=TEXT, accepted_digest="accepted", native_ranges=RANGES,
                      receipts=[receipt])
        store.close()
        store = OxigraphStore(tmp_path / "receipt-budget")
        restored = ExtractionRecords(store, bound, "entities").read_receipts()
        assert restored[0]["metadata"] == receipt["metadata"]
    finally:
        store.close()


def test_native_entity_attributes_profile_and_qualified_relation_roundtrip(tmp_path):
    store = OxigraphStore(tmp_path / "facts")
    spec = ExtractionSpecification.model_validate(dict(id="spec", version="1", entity_types=[dict(name="ORG", description="organization", attributes={
        "tags": dict(type="string_list", description="tags"),
        "amounts": dict(type="number_list", description="amounts"),
        "count": dict(type="integer", description="count"),
        "enabled": dict(type="boolean", description="enabled"),
    })]))
    acme, engine = entity("Acme", 0, 0), entity("Engine", 10, 1)
    acme.attributes = dict(tags=["same", "same", "third"], amounts=[1.25, 2.5], count=9007199254740993, enabled=True)
    acme.metadata["identity_profile"] = dict(description="source identity", evidence=TEXT, evidence_occurrence=0, referent_kind="institution", owner="Acme", instance="2026", evidence_start=0, evidence_end=len(TEXT))
    bound = binding()
    entity_receipt = store.adopt_extraction(bound, "entities", [acme, engine], text=TEXT, native_ranges=RANGES, accepted_digest="entities-paid", extraction_spec=spec)
    restored = store.read_extraction(bound, "entities", text=TEXT, native_ranges=RANGES, extraction_spec=spec)
    assert restored == [acme, engine]
    relation = Relation(acme, "owns", engine, .8, TEXT, dict(provider="fixture", model="model", extraction_method="llm_typed_grounded", subject_id="mention:0", object_id="mention:1", evidence_start=0, evidence_end=len(TEXT), evidence_occurrence=0, qualifiers=dict(polarity="negative", condition="under contract", time="2026", unit="shares", value="10"), supporting_refs=["ref-1", "ref-2"]))
    relation_receipt = store.adopt_extraction(bound, "relations", [relation], text=TEXT, native_ranges=RANGES, accepted_digest="relations-paid")
    assert store.read_extraction(bound, "relations", text=TEXT, native_ranges=RANGES, entities=restored) == [relation]
    persisted = "\n".join(str(quad) for quad in store.store)
    assert TEXT not in persisted
    assert '"9007199254740993"' in persisted
    assert "opaque" not in persisted
    assert "source identity" in persisted

    ids = [ExtractionRecords(store, bound, 'entities').entity_node(value).value for value in (acme, engine)]
    generation = store.begin_publication('p', expected_generation=None, source_count=1, canonical_count=2)['generation']
    store.stage_publication_sources('p', generation, [dict(source='s', material='m', representation='r', recipe='recipe',
        operation_count=2, operations=[entity_receipt['operation_id'], relation_receipt['operation_id']])])
    store.stage_publication_canonical('p', generation, [dict(id='urn:canonical:'+str(index),
        representative=identity, members=[identity], selectors=[], member_count=len([identity]), selector_count=len([])) for index, identity in enumerate(ids)])
    relation_id = ExtractionRecords(store, bound, 'relations').node('relation:0').value
    from tests.triplet_store.test_canonical_fact_publication import prepare_native_fact_decisions
    prepare_native_fact_decisions(store, generation, [relation_id])
    indexes = dict(keyword=dict(kind='native-keyword', store_id='kw', recipe_digest='recipe'),
        semantic=dict(kind='native-vector', store_id='vectors', recipe_digest='recipe', space_id='space'))
    store.activate_publication('p', generation, indexes=indexes)
    before = store.read_native_records('p', generation, [ids[0]])[0]
    store.close()
    del store
    gc.collect()
    store = OxigraphStore(tmp_path / 'facts')
    assert store.read_native_records('p', generation, [ids[0]]) == [before]
    restored = store.read_extraction(bound, 'entities', text=TEXT, native_ranges=RANGES, extraction_spec=spec)
    assert restored == [acme, engine]
    assert store.read_extraction(bound, 'relations', text=TEXT, native_ranges=RANGES, entities=restored) == [relation]
    links = store.read_publication_scene('p', generation,
        dict(fields=['id', 'source', 'target', 'predicate', 'fields', 'sourceIds', 'evidenceIds'], kind='links', visibleIds=['urn:canonical:0', 'urn:canonical:1']))['links']
    assert len(links) == 1
    fields = links[0]['fields']
    assert fields[F+'polarity'] == [dict(type='iri', value=F+'negative')]
    for key, value in dict(condition='under contract', time='2026', unit='shares', qualifiedValue='10',
            provider='fixture', model='model', extractionMethod='llm_typed_grounded').items():
        assert fields[F+key][0]['value'] == value
    assert {item['value'] for item in fields[F+'supportingRef']} == {'ref-1', 'ref-2'}
    from semantica.triplet_store.publication_records import PublicationRecords
    reader = PublicationRecords(store, 'p')
    assert reader.record_binding(generation, relation_id) == dict(source='s', material='m', representation='r')
    assert reader.record_binding(generation, ids[0]) == dict(source='s', material='m', representation='r')
    profile = before['fields'][F+'identityProfile'][0]['value']
    assert store.read_native_records('p', generation, [profile])[0]['fields'][F+'description'][0]['value'] == 'source identity'
    evidence = fields[F+'evidence'][0]['value']
    evidence_fields = store.read_native_records('p', generation, [evidence])[0]['fields']
    assert evidence_fields[F+'origin'] == [dict(type='iri', value=F+'unknown')]
    native_range = evidence_fields[F+'nativeRange'][0]['value']
    range_fields = store.read_native_records('p', generation, [native_range])[0]['fields']
    assert range_fields[F+'nativeRef'][0]['value'] == '#/document/text'
    assert (range_fields[F+'start'][0]['value'], range_fields[F+'end'][0]['value']) == ('0', str(len(TEXT)))
    publication = [q for q in store.store if q.graph_name.value.startswith('urn:semantica:publication:')]
    assert not any(q.object.value in {TEXT, 'source identity', 'under contract', 'ref-1', 'Acme'} for q in publication)
    assert TEXT not in '\n'.join(str(q) for q in store.store)
    store.withdraw_publication('p', expected_generation=generation)
    with pytest.raises(ProcessingError, match='not ready'):
        store.read_native_records('p', generation, [ids[0]])
    store.close()


def test_unknown_metadata_and_attributes_never_partially_adopt(tmp_path):
    store, bound = OxigraphStore(tmp_path / "facts"), binding()
    value = entity("Acme", 0, 0)
    value.metadata["response_body"] = TEXT
    with pytest.raises(ProcessingError, match="Unknown"):
        store.adopt_extraction(bound, "entities", [value], text=TEXT, native_ranges=RANGES, accepted_digest="paid")
    assert store.extraction_receipt(bound, "entities") is None
    assert list(store.store) == []
    value.metadata.pop("response_body")
    value.attributes["unconfigured"] = "value"
    with pytest.raises(ProcessingError, match="specification"):
        store.adopt_extraction(bound, "entities", [value], text=TEXT, native_ranges=RANGES, accepted_digest="paid")
    assert list(store.store) == []


def test_missing_native_fact_is_a_recovery_error(tmp_path):
    store, bound = OxigraphStore(tmp_path / "facts"), binding()
    value = entity("Acme", 0, 0)
    store.adopt_extraction(bound, "entities", [value], text=TEXT, native_ranges=RANGES, accepted_digest="paid")
    quad = next(q for q in store.store if q.predicate.value == "urn:semantica:field:name")
    store.store.remove(quad)
    store.flush()
    assert store.extraction_receipt(bound, "entities") is not None
    with pytest.raises(ProcessingError, match="corrupt"):
        store.audit_extraction(bound, "entities")
    with pytest.raises(ProcessingError, match="missing"):
        store.read_extraction(bound, "entities", text=TEXT, native_ranges=RANGES)


def test_receipt_model_mismatch_does_not_publish(tmp_path):
    store, bound = OxigraphStore(tmp_path / "facts"), binding()
    receipt = dict(id="paid", operation="extract", provider="fixture", model="other-model", input_digest="input", output_digest="output")
    with pytest.raises(ProcessingError, match="model|Model"):
        store.adopt_extraction(bound, "entities", [], text=TEXT, native_ranges=RANGES, accepted_digest="paid", receipts=[receipt])
    assert list(store.store) == []


def test_receipt_link_loss_cannot_silently_drop_model_audit(tmp_path):
    store, bound = OxigraphStore(tmp_path / "facts"), binding()
    receipt = dict(id="paid", operation="extract", provider="fixture", model="model", input_digest="input", output_digest="output")
    store.adopt_extraction(bound, "entities", [], text=TEXT, native_ranges=RANGES, accepted_digest="paid", receipts=[receipt])
    quad = next(q for q in store.store if q.predicate.value == "urn:semantica:field:modelReceipt")
    store.store.remove(quad)
    store.flush()
    with pytest.raises(ProcessingError, match="model receipt links missing or corrupt"):
        store.read_extraction_receipts(bound, "entities")


def test_build_input_pages_projected_fields_without_hydrating_source(tmp_path):
    store, bound = OxigraphStore(tmp_path / 'facts'), binding()
    values = [entity('Acme', 0, index) for index in range(5)]
    store.adopt_extraction(bound, 'entities', values, text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    cursor, ids = None, []
    while True:
        page = store.read_extraction_records(bound, 'entities', after=cursor, limit=2, fields=[F+'name'])
        assert 0 < len(page['records']) <= 2
        assert all(record['fields'] == {F+'name': [dict(type='literal', value='Acme', datatype='http://www.w3.org/2001/XMLSchema#string')]} for record in page['records'])
        ids.extend(record['id'] for record in page['records'])
        cursor = page['next_cursor']
        if cursor is None:
            break
    assert ids == [ExtractionRecords(store, bound, 'entities').entity_node(value).value for value in values]
    store.close()
    store = OxigraphStore(tmp_path / 'facts')
    assert store.read_extraction_records(bound, 'entities', limit=2, fields=[F+'name'])['records'][0]['id'] == ids[0]
    store.close()


def test_build_input_scope_cursor_and_record_ownership_are_strict(tmp_path):
    store, bound = OxigraphStore(tmp_path / 'facts'), binding()
    store.adopt_extraction(bound, 'entities', [entity('Acme', 0, 0), entity('Engine', 10, 1)], text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    first = store.read_extraction_records(bound, 'entities', limit=1)
    other = dict(bound, representation='other')
    store.adopt_extraction(other, 'entities', [entity('Acme', 0, 0)], text=TEXT, native_ranges=RANGES, accepted_digest='other')
    with pytest.raises(ProcessingError, match='cursor'):
        store.read_extraction_records(other, 'entities', after=first['next_cursor'])
    with pytest.raises(ProcessingError, match='owned'):
        store.read_extraction_nodes(other, 'entities', [first['records'][0]['id']])
    with pytest.raises(ProcessingError, match='missing'):
        store.read_extraction_records(dict(bound, material='missing'), 'entities')
    store.close()


def test_build_input_pages_linked_records_and_byte_budgets_fail_closed(tmp_path):
    store, bound = OxigraphStore(tmp_path / 'facts'), binding()
    value = entity('Acme', 0, 0)
    store.adopt_extraction(bound, 'entities', [value], text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    page = store.read_extraction_records(bound, 'entities', fields=[F+'mention'])
    mention = page['records'][0]['fields'][F+'mention'][0]['value']
    record = store.read_extraction_nodes(bound, 'entities', [mention], fields=[F+'start', F+'end'])[0]
    assert set(record['fields']) == {F+'start', F+'end'}
    with pytest.raises(ProcessingError, match='byte budget'):
        store.read_extraction_records(bound, 'entities', max_bytes=1)
    with pytest.raises(ProcessingError, match='byte budget'):
        store.read_extraction_nodes(bound, 'entities', [mention], max_bytes=1)
    for options in (dict(limit=129), dict(limit=True), dict(fields=[]), dict(fields=['evil']), dict(after='other:cursor:0')):
        with pytest.raises(ProcessingError):
            store.read_extraction_records(bound, 'entities', **options)
    store.close()


def test_build_relation_page_keeps_qualifiers_supports_and_native_evidence(tmp_path):
    store, bound = OxigraphStore(tmp_path / 'facts'), binding()
    acme, engine = entity('Acme', 0, 0), entity('Engine', 10, 1)
    store.adopt_extraction(bound, 'entities', [acme, engine], text=TEXT, native_ranges=RANGES, accepted_digest='entities')
    relation = Relation(acme, 'owns', engine, .8, TEXT, dict(provider='fixture', model='model', extraction_method='llm_typed_grounded', subject_id='mention:0', object_id='mention:1', evidence_start=0, evidence_end=len(TEXT), evidence_occurrence=0, qualifiers=dict(polarity='negative', condition='under contract', time='2026', unit='shares', value='10'), supporting_refs=['ref-1', 'ref-2']))
    store.adopt_extraction(bound, 'relations', [relation], text=TEXT, native_ranges=RANGES, accepted_digest='relation')
    page = store.read_extraction_records(bound, 'relations', limit=1)
    fields = page['records'][0]['fields']
    assert page['next_cursor'] is None
    assert fields[F+'polarity'] == [dict(type='iri', value=F+'negative')]
    assert {v['value'] for v in fields[F+'supportingRef']} == {'ref-1', 'ref-2'}
    assert fields[F+'qualifiedValue'][0]['value'] == '10'
    evidence = store.read_extraction_nodes(bound, 'relations', [fields[F+'evidence'][0]['value']])[0]
    assert evidence['fields'][F+'start'][0]['value'] == '0'
    ranges = store.read_extraction_nodes(bound, 'relations', [v['value'] for v in evidence['fields'][F+'nativeRange']])
    assert ranges[0]['fields'][F+'nativeRef'][0]['value'] == '#/document/text'
    assert TEXT not in str(page) + str(evidence) + str(ranges)
    bad = next(q for q in store.store if q.predicate.value == F+'predicateName')
    store.store.remove(bad)
    with pytest.raises(ProcessingError, match='corrupt'):
        store.read_extraction_records(bound, 'relations')
    store.close()


def test_recipe_rebind_preserves_owned_facts_and_paid_identity(tmp_path):
    store = OxigraphStore(tmp_path / 'facts')
    previous = binding()
    current = dict(previous, recipe='producer-only')
    receipt = store.adopt_extraction(previous, 'entities', [entity('Acme', 0, 0)],
        text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    records = ExtractionRecords(store, previous, 'entities')
    before = {q for node in records.values(records.operation, 'ownedRecord')
              for q in store.store.quads_for_pattern(node, None, None, records.graph)}
    assert store.rebind_extraction(previous, current, 'entities') == receipt
    assert store.rebind_extraction(previous, current, 'entities') == receipt
    assert store.extraction_operation_id(current, 'entities') == receipt['operation_id']
    assert store.read_extraction(current, 'entities', text=TEXT, native_ranges=RANGES) == [entity('Acme', 0, 0)]
    after = {q for node in records.values(records.operation, 'ownedRecord')
             for q in store.store.quads_for_pattern(node, None, None, records.graph)}
    assert before == after
    assert store.extraction_receipt(previous, 'entities') is None
    with pytest.raises(ProcessingError, match='recipe'):
        store.rebind_extraction(current, dict(current, model='different'), 'entities')
    store.close()
    store = OxigraphStore(tmp_path / 'facts')
    assert store.extraction_receipt(current, 'entities') == receipt
    store.close()


def test_rebind_relations_and_publication_keep_physical_references(tmp_path):
    from semantica.triplet_store.publication_records import PublicationRecords
    store = OxigraphStore(tmp_path / 'facts')
    previous, current = binding(), dict(binding(), recipe='paid-producer')
    acme, engine = entity('Acme', 0, 0), entity('Engine', 10, 1)
    er = store.adopt_extraction(previous, 'entities', [acme, engine], text=TEXT, native_ranges=RANGES, accepted_digest='entities')
    relation = Relation(acme, 'owns', engine, .8, TEXT, dict(subject_id='mention:0', object_id='mention:1', evidence_start=0, evidence_end=len(TEXT), evidence_occurrence=0, qualifiers=dict(polarity='positive'), supporting_refs=[]))
    rr = store.adopt_extraction(previous, 'relations', [relation], text=TEXT, native_ranges=RANGES, accepted_digest='relations')
    ids = [ExtractionRecords(store, previous, 'entities').entity_node(value).value for value in (acme, engine)]
    generation = store.begin_publication('p', expected_generation=None, source_count=1, canonical_count=2)['generation']
    store.stage_publication_sources('p', generation, [dict(source='s', material='m', representation='r',
        recipe=previous['recipe'], operation_count=2, operations=[er['operation_id'], rr['operation_id']])])
    store.stage_publication_canonical('p', generation, [dict(id='urn:canonical:'+str(i),
        representative=identity, members=[identity], selectors=[], member_count=1, selector_count=0)
        for i, identity in enumerate(ids)])
    relation_id = ExtractionRecords(store, previous, 'relations').node('relation:0').value
    from tests.triplet_store.test_canonical_fact_publication import prepare_native_fact_decisions
    prepare_native_fact_decisions(store, generation, [relation_id])
    indexes = dict(keyword=dict(kind='native-keyword', store_id='kw', recipe_digest='recipe'),
        semantic=dict(kind='native-vector', store_id='vectors', recipe_digest='recipe', space_id='space'))
    store.activate_publication('p', generation, indexes=indexes)
    before = store.read_native_records('p', generation, ids)
    for stage in ('entities', 'relations'):
        store.rebind_extraction(previous, current, stage)
    assert store.read_extraction(current, 'relations', text=TEXT, native_ranges=RANGES, entities=[acme, engine]) == [relation]
    source = {k: current[k] for k in ('source', 'material', 'representation')}
    assert PublicationRecords(store, 'p').verify_operation(er['operation_id'], source).receipt() == er
    assert PublicationRecords(store, 'p').verify_operation(rr['operation_id'], source).receipt() == rr
    assert store.read_native_records('p', generation, ids) == before
    store.close()
    store = OxigraphStore(tmp_path / 'facts')
    assert store.read_native_records('p', generation, ids) == before
    store.close()


def test_rebind_collision_does_not_change_source(tmp_path):
    store = OxigraphStore(tmp_path / 'facts')
    previous, current = binding(), dict(binding(), recipe='different-paid-computation')
    for bound in (previous, current):
        store.adopt_extraction(bound, 'entities', [], text=TEXT, native_ranges=RANGES, accepted_digest=bound['recipe'])
    before = set(store.store)
    with pytest.raises(ProcessingError, match='another paid result'):
        store.rebind_extraction(previous, current, 'entities')
    assert set(store.store) == before
    store.close()


def test_preindex_results_require_explicit_migration_without_copy(tmp_path):
    store = OxigraphStore(tmp_path / 'facts')
    previous, current = binding(), dict(binding(), recipe='producer-only')
    receipt = store.adopt_extraction(previous, 'entities', [], text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    records = ExtractionRecords(store, previous, 'entities')
    store.store.update('CLEAR GRAPH ' + str(records.index_graph))
    assert store.extraction_receipt(previous, 'entities') is None
    with pytest.raises(ProcessingError, match='offline identity migration'):
        store.adopt_extraction(previous, 'entities', [], text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    assert store.rebind_extraction(previous, current, 'entities') == receipt
    store.close()


@pytest.mark.parametrize('defect', ['stale-handle', 'wrong-binding', 'orphan'])
def test_identity_proof_cache_never_accepts_stale_or_orphan_bindings(tmp_path, defect):
    from semantica.triplet_store.extraction_records import ExtractionIdentityStaleError
    store = OxigraphStore(tmp_path / 'facts')
    previous, current = binding(), dict(binding(), recipe='current-producer')
    receipt = store.adopt_extraction(previous, 'entities', [], text=TEXT,
        native_ranges=RANGES, accepted_digest='paid')
    original = ExtractionRecords(store, previous, 'entities')
    if defect == 'stale-handle':
        store.rebind_extraction(previous, current, 'entities')
        assert store.extraction_receipt(current, 'entities') == receipt
        with pytest.raises(ExtractionIdentityStaleError):
            original.receipt()
    elif defect == 'wrong-binding':
        forged = ExtractionRecords(store, current, 'entities')
        store.store.add(store._oxigraph.Quad(forged.logical,
            store._oxigraph.NamedNode(F+'physicalOperation'), original.operation, forged.index_graph))
        # Prime the physical proof with its legitimate logical binding.
        assert original.receipt() == receipt
        with pytest.raises(ExtractionIdentityStaleError, match='binding differs'):
            store.extraction_receipt(current, 'entities')
    else:
        store.store.update('DELETE WHERE { GRAPH ' + str(original.graph)
            + ' { ' + str(original.operation) + ' ?p ?o } }')
        with pytest.raises(ProcessingError, match='missing paid operation'):
            store.extraction_receipt(previous, 'entities')
    store.close()


def test_completion_lookup_after_restart_never_scans_owned_facts(tmp_path, monkeypatch):
    store = OxigraphStore(tmp_path / 'facts')
    bound = binding()
    expected = store.adopt_extraction(bound, 'entities', [entity('Acme', 0, 0)],
        text=TEXT, native_ranges=RANGES, accepted_digest='paid')
    store.close()
    store = OxigraphStore(tmp_path / 'facts')
    original = store.store.quads_for_pattern
    def point_reads_only(subject, predicate, value, graph):
        assert predicate is not None, 'completion lookup scanned fact payloads'
        assert predicate.value != F+'ownedRecord', 'completion lookup enumerated owned records'
        return original(subject, predicate, value, graph)
    monkeypatch.setattr(store.store, 'quads_for_pattern', point_reads_only)
    assert store.extraction_receipt(bound, 'entities') == expected
    # An unrelated write must not make the next hit scan facts either.
    store.begin_publication('p', expected_generation=None, source_count=0, canonical_count=0)
    assert store.extraction_receipt(bound, 'entities') == expected
    store.close()


@pytest.mark.parametrize('defect',['cancel','missing-address','invalid-address'])
def test_source_projection_completion_is_durable_and_rejects_corruption(tmp_path,monkeypatch,defect):
    from semantica.semantic_artifact_schema import DocumentRepresentation
    key='sha256:'+'a'*64
    revision='b3-'+'a'*64
    header=dict(representation=DocumentRepresentation(id='rep',source_id='ss',material_revision_id=revision,
        input_revision=revision,media_type='text/plain',content_hash=revision,parser='fixture',parser_version='1',
        recipe_id='fixture',recipe_digest='a'*64,origin='native',artifact_ref_id='artifact').model_dump(),
        artifact_id='artifact',operations=[])
    store=OxigraphStore(tmp_path/'projection')
    if defect=='cancel':
        def interrupted():
            yield header
            raise ProcessingError('canceled')
        with pytest.raises(ProcessingError,match='canceled'):
            ExtractionRecords.source_projection(store,'p',key,interrupted())
        assert ExtractionRecords.source_projection(store,'p',key) is None
        ExtractionRecords.source_projection(store,'p',key,[header])
    else:
        ExtractionRecords.source_projection(store,'p',key,[header])
    store.close()
    store=OxigraphStore(tmp_path/'projection')
    try:
        assert list(ExtractionRecords.source_projection(store,'p',key))==[header]
        if defect!='cancel':
            ox=store._oxigraph
            address=next(store.store.quads_for_pattern(None,ox.NamedNode(F+'address'),None,None))
            store.store.remove(address)
            if defect=='invalid-address':
                store.store.add(ox.Quad(address.subject,address.predicate,ox.Literal('{}'),address.graph_name))
            with pytest.raises(ProcessingError):
                list(ExtractionRecords.source_projection(store,'p',key))
    finally:
        store.close()


def test_source_projection_stream_exceeds_document_budget_with_bounded_batches(tmp_path):
    import json
    from semantica.semantic_artifact_schema import DocumentRepresentation, EvidenceSpan, DocumentLocator
    from semantica.triplet_store.extraction_records import MAX_PAGE_BYTES, MAX_PAGE_ROWS
    revision='b3-'+'a'*64
    key='sha256:'+'c'*64
    header=dict(representation=DocumentRepresentation(id='rep',source_id='ss',material_revision_id=revision,
        input_revision=revision,media_type='text/plain',content_hash=revision,parser='fixture',parser_version='1',
        recipe_id='fixture',recipe_digest='a'*64,origin='native',artifact_ref_id='artifact').model_dump(),
        artifact_id='artifact',operations=[])
    store=OxigraphStore(tmp_path/'projection')
    native=store.store
    written=read=0
    batches=[]
    class ObservedStore:
        def __getattr__(self,name):
            return getattr(native,name)
        def extend(self,quads):
            quads=list(quads)
            batches.append((len(quads),sum(len(q.object.value.encode()) for q in quads
                if q.predicate.value==F+'address')))
            return native.extend(quads)
        def quads_for_pattern(self,subject,predicate,obj,graph):
            nonlocal read
            if predicate.value==F+'address':
                read+=1
            return native.quads_for_pattern(subject,predicate,obj,graph)
    store.store=ObservedStore()
    def addresses():
        nonlocal written
        yield header
        for number in range(160):
            span=EvidenceSpan(id='e:'+str(number),representation_id='rep',quote='',
                locator=DocumentLocator(representation_id='rep',origin='native',quote='',
                    start_char=number,end_char=number+1,quality='precise'),
                metadata={'fixture':'x'*(112*1024)})
            fields=span.model_dump(exclude={'quote','locator'})
            fields['locator']=span.locator.model_dump(exclude={'quote'})
            value=dict(fields=fields,quote_length=1,quote_digest='sha256:'+'a'*64,passage=False)
            written+=len(json.dumps(value).encode())
            yield value
    try:
        ExtractionRecords.source_projection(store,'p',key,addresses())
        assert written>16*1024*1024
        assert all(rows<=MAX_PAGE_ROWS and size<=MAX_PAGE_BYTES for rows,size in batches)
        selected=list(ExtractionRecords.source_projection(store,'p',key,evidence_ids=['e:159']))
        assert selected[0]['fields']['id']=='e:159'
        assert read==1
        assert sum(1 for _ in ExtractionRecords.source_projection(store,'p',key))==161
        selected[0]['fields']['metadata']['fixture']='x'*MAX_PAGE_BYTES
        incomplete='sha256:'+'d'*64
        with pytest.raises(ProcessingError,match='address budget exceeded'):
            ExtractionRecords.source_projection(store,'p',incomplete,iter([header,selected[0]]))
        assert ExtractionRecords.source_projection(store,'p',incomplete) is None
    finally:
        store.store=native
        store.close()


def test_source_projection_point_reads_and_offline_index_preserve_addresses(tmp_path,monkeypatch):
    from semantica.semantic_artifact_schema import DocumentRepresentation, EvidenceSpan, DocumentLocator
    key='sha256:'+'b'*64
    revision='b3-'+'a'*64
    header=dict(representation=DocumentRepresentation(id='rep',source_id='ss',material_revision_id=revision,
        input_revision=revision,media_type='text/plain',content_hash=revision,parser='fixture',parser_version='1',
        recipe_id='fixture',recipe_digest='a'*64,origin='native',artifact_ref_id='artifact').model_dump(),
        artifact_id='artifact',operations=[])
    addresses=[header]
    for number in range(257):
        span=EvidenceSpan(id='e:'+str(number),representation_id='rep',quote='',
            locator=DocumentLocator(representation_id='rep',origin='native',quote='',
                start_char=number,end_char=number+1,quality='precise'))
        fields=span.model_dump(exclude={'quote','locator'})
        fields['locator']=span.locator.model_dump(exclude={'quote'})
        addresses.append(dict(fields=fields,quote_length=1,quote_digest='sha256:'+'a'*64,passage=number%2==0))
    store=OxigraphStore(tmp_path/'projection')
    ExtractionRecords.source_projection(store,'p',key,iter(addresses))
    ox=store._oxigraph
    native=store.store
    reads=[]
    class ObservedStore:
        def __getattr__(self,name):
            return getattr(native,name)
        def quads_for_pattern(self,subject,predicate,obj,graph):
            if predicate==ox.NamedNode(F+'address'):
                reads.append(subject)
            return native.quads_for_pattern(subject,predicate,obj,graph)
    store.store=ObservedStore()
    assert list(ExtractionRecords.source_projection(store,'p',key,header_only=True))==[header]
    assert len(reads)==1
    selected=list(ExtractionRecords.source_projection(store,'p',key,evidence_ids=['e:256','e:3','absent']))
    assert [value['fields']['id'] for value in selected]==['e:256','e:3']
    assert len(reads)==3  # No traversal of the other 255 addresses.
    original=set(native.quads_for_pattern(None,ox.NamedNode(F+'address'),None,None))
    for quad in list(native.quads_for_pattern(None,ox.NamedNode(F+'projectionIndexed'),None,None)):
        native.remove(quad)
    with pytest.raises(ProcessingError,match='offline address indexing'):
        list(ExtractionRecords.source_projection(store,'p',key,evidence_ids=['e:3']))
    ExtractionRecords.index_source_projection(store,'p',key)
    assert set(native.quads_for_pattern(None,ox.NamedNode(F+'address'),None,None))==original
    assert [v['fields']['id'] for v in ExtractionRecords.source_projection(store,'p',key,passages_only=True)]==[
        'e:'+str(i) for i in range(0,257,2)]
    assert list(ExtractionRecords.source_projection(store,'p',key,evidence_ids=['e:3']))==[addresses[4]]
    from semantica import semantic_worker_context
    calls=0
    def cancel_indexing():
        nonlocal calls
        calls+=1
        if calls==10:
            raise ProcessingError('canceled')
    with monkeypatch.context() as patch:
        patch.setattr(semantic_worker_context,'check_query_cancellation',cancel_indexing)
        with pytest.raises(ProcessingError,match='canceled'):
            ExtractionRecords.index_source_projection(store,'p',key)
    assert set(native.quads_for_pattern(None,ox.NamedNode(F+'address'),None,None))==original
    status=store.begin_publication('p',expected_generation=None,source_count=0,canonical_count=0)
    store.store=native
    del native
    store.close()
    store=OxigraphStore(tmp_path/'projection')
    with pytest.raises(ProcessingError,match='offline address indexing'):
        list(ExtractionRecords.source_projection(store,'p',key,evidence_ids=['e:3']))
    store.close()
    import json,subprocess,sys
    request=tmp_path/'index.json'
    request.write_text(json.dumps(dict(semanticStorePath=str(tmp_path/'projection'),
        publicationReference=status,inputKey=key)))
    result=subprocess.run([sys.executable,'-m','semantica.native_maintenance','--request-file',str(request),
        '--index-source-projection'],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['indexed'] is True
    store=OxigraphStore(tmp_path/'projection')
    assert set(store.store.quads_for_pattern(None,ox.NamedNode(F+'address'),None,None))==original
    assert list(ExtractionRecords.source_projection(store,'p',key,evidence_ids=['e:3']))==[addresses[4]]
    store.close()


def test_batch_admission_streams_receipts_within_per_record_byte_budget(tmp_path, monkeypatch):
    import semantica.triplet_store.extraction_records as module
    store = OxigraphStore(tmp_path / 'facts')
    try:
        identities = []
        for index in range(2):
            bound = dict(binding(), source=str(index) + 's' * 3000)
            records = ExtractionRecords(store, bound, 'entities')
            records.grounding(RANGES, TEXT)
            records.commit(0, 'paid')
            identities.append(records.operation.value)
        monkeypatch.setattr(module, 'MAX_PAGE_BYTES', 6000)
        for identity in identities:
            assert ExtractionRecords.from_operations(store, [identity], 'p', audit=True)
        admitted = ExtractionRecords.from_operations(store, identities, 'p', audit=True)
        assert [record.operation.value for record in admitted] == identities
        monkeypatch.setattr(module, 'MAX_PAGE_BYTES', 1000)
        with pytest.raises(ProcessingError, match='projection exceeds budget'):
            ExtractionRecords.from_operations(store, identities, 'p', audit=True)
    finally:
        store.close()


@pytest.mark.parametrize('missing_budget', [None, 'context', 'request'])
def test_work_plan_offline_upgrade_preserves_optional_operation_budgets(tmp_path, missing_budget):
    import json, hashlib
    bound = {k: v for k, v in binding().items() if k != 'grounding'}
    unit = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        status='running', attempts=1, depth=0)
    if missing_budget != 'context':
        unit['contextBudget'] = 1000
    if missing_budget != 'request':
        unit['requestBudget'] = dict(contextWindowTokens=10000, reservedOutputTokens=1000,
            capacityBufferTokens=900, inputTokenBudget=8100)
    store = OxigraphStore(tmp_path/'historical-ledger')
    try:
        node = ExtractionRecords._work_plan_node(store, bound, False)
        graph = store._oxigraph.NamedNode('urn:semantica:project:'+hashlib.sha256(b'p').hexdigest()+':extraction-index')
        old = store._oxigraph.Quad(node, store._oxigraph.NamedNode(F+'workPlan'),
            store._oxigraph.Literal(json.dumps({'units':[unit]})), graph)
        store.store.add(old)
        before = set(store.store)
        with pytest.raises(ProcessingError, match='offline.*upgrade'):
            ExtractionRecords.work_plan(store, bound, False)
        dry = ExtractionRecords.upgrade_work_plans(store, 'p')
        assert dry['plans'] == 1 and dry['targetRevision'] == 1
        assert set(store.store) == before
        assert dry['gaps'] == []
        ExtractionRecords.upgrade_work_plans(store, 'p', execute=True)
        assert ExtractionRecords.work_plan(store, bound, False) == {'units':[unit]}
        assert old not in set(store.store)
        assert ExtractionRecords.upgrade_work_plans(store, 'p', execute=True)['plans'] == 0
    finally:
        store.close()


def test_large_work_plan_uses_individual_records_and_scoped_updates(tmp_path):
    from copy import deepcopy
    import json
    bound = {k: v for k, v in binding().items() if k != 'grounding'}
    units = [dict(id='sha256:' + format(i, '064x'), start=i, end=i+1,
        contextDigest='sha256:'+'b'*64, contextBudget=1000, status='queued',
        attempts=0, depth=0) for i in range(980)]
    assert len(json.dumps(units).encode()) > 262144
    store = OxigraphStore(tmp_path/'large-ledger')
    try:
        ExtractionRecords.work_plan(store, bound, False, {'units': units})
        before = ExtractionRecords.work_plan(store, bound, False, root_id=units[819]['id'])
        assert before == {'units': [units[819]]}
        after = deepcopy(before)
        after['units'][0]['status'] = 'running'
        ExtractionRecords.work_plan(store, bound, False, after, expected=before)
        assert not list(store.store.quads_for_pattern(None, store._oxigraph.NamedNode(F+'workPlan'), None, None))
        store.close()
        store = OxigraphStore(tmp_path/'large-ledger')
        actual = ExtractionRecords.work_plan(store, bound, False)['units']
        assert len(actual) == 980
        assert sum(u['status'] == 'running' for u in actual) == 1
    finally:
        store.close()


def test_work_plan_survives_restart_and_rejects_identity_change(tmp_path):
    bound = {key: value for key, value in binding().items() if key != 'grounding'}
    plan = {'units': [{'id': 'sha256:' + 'a' * 64, 'start': 100, 'end': 124,
        'contextDigest': 'sha256:' + 'b' * 64,
        'status': 'queued', 'attempts': 0, 'depth': 0}]}
    store = OxigraphStore(tmp_path / 'ledger')
    assert ExtractionRecords.work_plan(store, bound, False) is None
    ExtractionRecords.work_plan(store, bound, False, plan)
    store.close()
    store = OxigraphStore(tmp_path / 'ledger')
    assert ExtractionRecords.work_plan(store, bound, False) == plan
    from copy import deepcopy
    baseline = deepcopy(plan)
    plan['units'][0]['status'] = 'running'
    plan['units'][0]['attempts'] = 1
    ExtractionRecords.work_plan(store, bound, False, plan, expected=baseline)
    assert ExtractionRecords.work_plan(store, bound, False) == plan
    changed = {**bound, 'material': 'different'}
    assert ExtractionRecords.work_plan(store, changed, False) is None
    plan['units'][0]['context'] = ['private quote']
    with pytest.raises(ProcessingError):
        ExtractionRecords.work_plan(store, bound, False, plan)
    store.close()


def test_oversized_work_plan_replacement_preserves_last_recoverable_plan(tmp_path):
    bound = {key: value for key, value in binding().items() if key != 'grounding'}
    unit = {'id': 'sha256:' + 'a' * 64, 'start': 100, 'end': 124,
        'contextDigest': 'sha256:' + 'b' * 64, 'status': 'succeeded',
        'attempts': 1, 'depth': 0}
    store = OxigraphStore(tmp_path / 'bounded-ledger')
    ExtractionRecords.work_plan(store, bound, False, {'units': [unit]})
    oversized = {**unit, 'children': [
        {'id': 'sha256:' + format(index, '064x'), 'start': 100 + index,
         'end': 124 + index, 'grounding': 'sha256:' + 'c' * 64,
         'contextDigest': 'sha256:' + 'd' * 64}
        for index in range(1, 2049)]}
    with pytest.raises(ProcessingError, match='byte budget'):
        ExtractionRecords.work_plan(store, bound, False, {'units': [oversized]},
            expected={'units': [unit]})
    store.close()

    store = OxigraphStore(tmp_path / 'bounded-ledger')
    assert ExtractionRecords.work_plan(store, bound, False) == {'units': [unit]}
    store.close()


def test_stale_work_plan_writer_cannot_requeue_expanded_work(tmp_path):
    from copy import deepcopy
    bound = {key: value for key, value in binding().items() if key != 'grounding'}
    units = [dict(id='sha256:' + character * 64, start=0, end=24,
        contextDigest='sha256:' + 'c' * 64, contextBudget=1000,
        status='queued', attempts=0, depth=0) for character in ('a', 'b')]
    store = OxigraphStore(tmp_path / 'concurrent-ledger')
    try:
        ExtractionRecords.work_plan(store, bound, False, {'units': units})
        first = ExtractionRecords.work_plan(store, bound, False)
        stale = deepcopy(first)
        baseline = deepcopy(first)
        first['units'][0]['status'] = 'expanded'
        ExtractionRecords.work_plan(store, bound, False, first, expected=baseline)
        stale['units'][1]['status'] = 'running'
        ExtractionRecords.work_plan(store, bound, False, stale, expected=baseline)
        actual = ExtractionRecords.work_plan(store, bound, False)
        assert [unit['status'] for unit in actual['units']] == ['expanded', 'running']
    finally:
        store.close()


def test_eight_stale_workers_commit_only_their_changed_units(tmp_path):
    from copy import deepcopy
    from concurrent.futures import ThreadPoolExecutor
    import threading

    bound = {key: value for key, value in binding().items() if key != 'grounding'}
    units = [dict(id='sha256:' + format(index, '064x'), start=index, end=index + 1,
        contextDigest='sha256:' + 'c' * 64, contextBudget=1000,
        status='queued', attempts=0, depth=0) for index in range(8)]
    store = OxigraphStore(tmp_path / 'eight-writers')
    try:
        ExtractionRecords.work_plan(store, bound, False, {'units': units})
        barrier = threading.Barrier(8)

        def advance(index):
            before = ExtractionRecords.work_plan(store, bound, False)
            after = deepcopy(before)
            after['units'][index]['status'] = 'running'
            barrier.wait(timeout=10)
            ExtractionRecords.work_plan(store, bound, False, after, expected=before)

        with ThreadPoolExecutor(max_workers=8) as workers:
            list(workers.map(advance, range(8)))
        assert all(unit['status'] == 'running' for unit in
            ExtractionRecords.work_plan(store, bound, False)['units'])
        prior = ExtractionRecords.work_plan(store, bound, False)
        first, stale = deepcopy(prior), deepcopy(prior)
        first['units'][0]['status'] = 'expanded'
        stale['units'][0]['status'] = 'failed'
        ExtractionRecords.work_plan(store, bound, False, first, expected=prior)
        with pytest.raises(ProcessingError, match='concurrent modification'):
            ExtractionRecords.work_plan(store, bound, False, stale, expected=prior)
        assert ExtractionRecords.work_plan(store, bound, False)['units'][0]['status'] == 'expanded'
    finally:
        store.close()


def test_stale_conflict_rejection_does_not_change_successful_result(tmp_path):
    from copy import deepcopy
    bound = {key: value for key, value in binding().items() if key != 'grounding'}
    unit = dict(id='sha256:' + 'a' * 64, start=0, end=24,
        contextDigest='sha256:' + 'b' * 64, contextBudget=1000,
        status='running', attempts=1, depth=0)
    store = OxigraphStore(tmp_path / 'terminal-conflict')
    try:
        before = {'units': [unit]}
        ExtractionRecords.work_plan(store, bound, False, before)
        completed = deepcopy(before)
        completed['units'][0].update(status='succeeded', grounding='sha256:' + 'c' * 64)
        ExtractionRecords.work_plan(store, bound, False, completed, expected=before)
        stale = deepcopy(before)
        stale['units'][0]['status'] = 'retrying'
        with pytest.raises(ProcessingError, match='concurrent modification'):
            ExtractionRecords.work_plan(store, bound, False, stale, expected=before)
        assert ExtractionRecords.work_plan(store, bound, False) == completed
    finally:
        store.close()


@pytest.mark.parametrize('invalid', [False, True])
def test_request_budget_is_validated_and_immutable(tmp_path, invalid):
    from copy import deepcopy
    bound = {k: v for k, v in binding().items() if k != 'grounding'}
    plan = {'units': [dict(id='sha256:'+'a'*64, start=0, end=24,
        contextDigest='sha256:'+'b'*64, contextBudget=1000, status='queued',
        attempts=0, depth=0, requestBudget=dict(contextWindowTokens=10000,
            reservedOutputTokens=1000, capacityBufferTokens=900, inputTokenBudget=8100))]}
    store = OxigraphStore(tmp_path/'immutable-budget')
    try:
        ExtractionRecords.work_plan(store, bound, False, plan)
        after = deepcopy(plan)
        after['units'][0]['requestBudget']['capacityBufferTokens'] = 901
        if not invalid:
            after['units'][0]['requestBudget']['inputTokenBudget'] -= 1
        with pytest.raises(ProcessingError, match='budget is invalid' if invalid else 'identity changed'):
            ExtractionRecords.work_plan(store, bound, False, after, expected=plan)
        assert ExtractionRecords.work_plan(store, bound, False) == plan
    finally:
        store.close()

@pytest.mark.parametrize('defect', ['cycle', 'outside-parent', 'orphan', 'expanded-leaf'])
def test_offline_upgrade_rejects_broken_topology_without_mutation(tmp_path, defect):
    from copy import deepcopy
    import json
    bound = {k: v for k, v in binding().items() if k != 'grounding'}
    root = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        contextBudget=1000, requestBudget=dict(contextWindowTokens=10000,
        reservedOutputTokens=1000, capacityBufferTokens=900, inputTokenBudget=8100),
        status='expanded', attempts=1, depth=0)
    child = dict(deepcopy(root), id='sha256:'+'c'*64, parentId=root['id'], status='queued', depth=1)
    if defect == 'cycle': root['parentId'] = child['id']
    if defect == 'outside-parent': child['end'] = 25
    if defect == 'orphan': child['parentId'] = 'sha256:'+'d'*64
    units = [root] if defect == 'expanded-leaf' else [root, child]
    store = OxigraphStore(tmp_path/'broken')
    try:
        node = ExtractionRecords._work_plan_node(store, bound, False)
        graph = ExtractionRecords._plan_graph(store, 'p')
        store.store.add(store._oxigraph.Quad(node, store._oxigraph.NamedNode(F+'workPlan'),
            store._oxigraph.Literal(json.dumps(dict(units=units))), graph))
        before = set(store.store)
        assert ExtractionRecords.upgrade_work_plans(store, 'p')['gaps']
        with pytest.raises(ProcessingError, match='recovery gap'):
            ExtractionRecords.upgrade_work_plans(store, 'p', execute=True)
        assert set(store.store) == before
    finally:
        store.close()


def test_current_ledger_readiness_validates_member_count(tmp_path):
    bound = {k: v for k, v in binding().items() if k != 'grounding'}
    unit = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        contextBudget=1000, requestBudget=dict(contextWindowTokens=10000,
        reservedOutputTokens=1000, capacityBufferTokens=900, inputTokenBudget=8100),
        status='queued', attempts=0, depth=0)
    store = OxigraphStore(tmp_path/'broken-current')
    try:
        ExtractionRecords.work_plan(store, bound, False, dict(units=[unit]))
        node = ExtractionRecords._work_plan_node(store, bound, False)
        graph = ExtractionRecords._plan_graph(store, 'p')
        store.store.update(f'DELETE WHERE {{ GRAPH {graph} {{ {node} <{F}workUnitCount> ?n }} }}; '
            f'INSERT DATA {{ GRAPH {graph} {{ {node} <{F}workUnitCount> 2 }} }}')
        with pytest.raises(ProcessingError, match='count'):
            ExtractionRecords.upgrade_work_plans(store, 'p')
    finally:
        store.close()


def test_offline_upgrade_backup_is_durable_before_atomic_replacement(tmp_path, monkeypatch):
    import json
    bound = {k: v for k, v in binding().items() if k != 'grounding'}
    unit = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        contextBudget=1000, requestBudget=dict(contextWindowTokens=10000,
        reservedOutputTokens=1000, capacityBufferTokens=900, inputTokenBudget=8100),
        status='queued', attempts=0, depth=0)
    store = OxigraphStore(tmp_path/'facts')
    try:
        node = ExtractionRecords._work_plan_node(store, bound, False)
        graph = ExtractionRecords._plan_graph(store, 'p')
        literal = json.dumps(dict(units=[unit]))
        old = store._oxigraph.Quad(node, store._oxigraph.NamedNode(F+'workPlan'), store._oxigraph.Literal(literal), graph)
        store.store.add(old)
        original = ExtractionRecords._write_work_units
        def crash(*args, **kwargs):
            backups = list((tmp_path/'extraction-ledger-backups').glob('*.json'))
            assert len(backups) == 1
            assert json.loads(backups[0].read_text())['original'] == literal
            raise RuntimeError('before atomic replacement')
        with monkeypatch.context() as patch:
            patch.setattr(ExtractionRecords, '_write_work_units', crash)
            with pytest.raises(RuntimeError, match='atomic replacement'):
                ExtractionRecords.upgrade_work_plans(store, 'p', execute=True)
        assert old in set(store.store)
        assert ExtractionRecords.work_plan_revision == 1
        result = ExtractionRecords.upgrade_work_plans(store, 'p', execute=True)
        assert result['manifest'][0]['backupPath']
        assert old not in set(store.store)
        assert ExtractionRecords.work_plan(store, bound, False) == dict(units=[unit])
        assert len(list((tmp_path/'extraction-ledger-backups').glob('*.json'))) == 1
    finally:
        store.close()


def test_topology_repair_precedes_budget_conversion_and_preserves_paid_work(tmp_path):
    import json
    root = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        status='expanded', attempts=2, depth=0)
    paid = dict(root, id='sha256:'+'c'*64, parentId=root['id'], end=12,
        status='succeeded', grounding='sha256:'+'d'*64, depth=0)
    unfinished = dict(root, id='sha256:'+'e'*64, parentId=root['id'], start=12, depth=0)
    store = OxigraphStore(tmp_path/'topology')
    try:
        node = ExtractionRecords._work_plan_node(store, {k:v for k,v in binding().items() if k != 'grounding'}, False)
        graph = ExtractionRecords._plan_graph(store, 'p')
        predicate = store._oxigraph.NamedNode(F+'workPlan')
        original = store._oxigraph.Quad(node, predicate, store._oxigraph.Literal(json.dumps(
            dict(units=[root, paid, unfinished]))), graph)
        store.store.add(original)
        before = set(store.store)
        dry = ExtractionRecords.repair_work_topologies(store, 'p')
        assert dry['plans'] == 1 and dry['gaps'] == []
        assert dry['repairs'] == {'depths': 2, 'interruptedLeaves': 1}
        assert dry['budgetGapCount'] == 6
        assert set(store.store) == before
        result = ExtractionRecords.repair_work_topologies(store, 'p', execute=True)
        assert result['manifest'][0]['backupPath']
        actual = json.loads(next(store.store.quads_for_pattern(node, predicate, None, graph)).object.value)['units']
        assert actual[0] == root
        assert actual[1] == dict(paid, depth=1)
        assert actual[2] == dict(unfinished, depth=1, status='interrupted')
        assert ExtractionRecords.upgrade_work_plans(store, 'p')['gaps'] == []
        assert ExtractionRecords.repair_work_topologies(store, 'p', execute=True)['plans'] == 0
    finally:
        store.close()


@pytest.mark.parametrize('defect', ['missing-parent', 'cycle', 'range-gap', 'completion'])
def test_topology_repair_keeps_unprovable_tree_unchanged(tmp_path, defect):
    import json
    root = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        status='expanded', attempts=2, depth=0)
    child = dict(root, id='sha256:'+'c'*64, parentId=root['id'], depth=0)
    if defect == 'missing-parent': child['parentId'] = 'sha256:'+'d'*64
    if defect == 'cycle': root['parentId'] = child['id']
    if defect == 'range-gap': child['end'] = 12
    if defect == 'completion': child['grounding'] = 'sha256:'+'e'*64
    store = OxigraphStore(tmp_path/'ambiguous')
    try:
        graph = ExtractionRecords._plan_graph(store, 'p')
        node = store._oxigraph.NamedNode('urn:test:plan')
        store.store.add(store._oxigraph.Quad(node, store._oxigraph.NamedNode(F+'workPlan'),
            store._oxigraph.Literal(json.dumps(dict(units=[root, child]))), graph))
        before = set(store.store)
        assert ExtractionRecords.repair_work_topologies(store, 'p')['gaps']
        with pytest.raises(ProcessingError, match='topology recovery gap'):
            ExtractionRecords.repair_work_topologies(store, 'p', execute=True)
        assert set(store.store) == before
    finally:
        store.close()


def test_topology_maintenance_preflights_all_graphs_before_writes(tmp_path):
    import json
    from semantica.native_maintenance import upgrade_extraction_ledger
    path = tmp_path/'multi'
    store = OxigraphStore(path)
    try:
        for project, parent in [('good', None), ('bad', 'sha256:'+'c'*64)]:
            unit = dict(id='sha256:'+'a'*64, start=0, end=24,
                contextDigest='sha256:'+'b'*64, status='expanded', attempts=2, depth=4)
            if parent:
                unit['parentId'] = parent
            store.store.add(store._oxigraph.Quad(store._oxigraph.NamedNode('urn:plan:'+project),
                store._oxigraph.NamedNode(F+'workPlan'),
                store._oxigraph.Literal(json.dumps(dict(units=[unit]))),
                ExtractionRecords._plan_graph(store, project)))
        store.flush()
        before = set(store.store)
    finally:
        store.close()
    with pytest.raises(ProcessingError, match='recovery gap'):
        upgrade_extraction_ledger(dict(semanticStorePath=str(path)), execute=True, topology_only=True)
    store = OxigraphStore(path)
    try:
        assert set(store.store) == before
    finally:
        store.close()
    assert not (tmp_path/'extraction-ledger-backups').exists()


def test_topology_maintenance_restart_preserves_results_and_budget_gaps(tmp_path, monkeypatch):
    import json
    import subprocess
    import sys
    from pathlib import Path
    from semantica.native_maintenance import upgrade_extraction_ledger
    path = tmp_path/'restart'
    store = OxigraphStore(path)
    root = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
        status='expanded', attempts=2, depth=0)
    child = dict(root, id='sha256:'+'c'*64, parentId=root['id'], depth=0)
    try:
        node = store._oxigraph.NamedNode('urn:test:plan')
        graph = ExtractionRecords._plan_graph(store, 'p')
        literal = json.dumps(dict(units=[child, root]))
        store.store.add(store._oxigraph.Quad(node, store._oxigraph.NamedNode(F+'workPlan'),
            store._oxigraph.Literal(literal), graph))
        receipt = store._oxigraph.Quad(store._oxigraph.NamedNode('urn:paid:receipt'),
            store._oxigraph.NamedNode(F+'grounding'), store._oxigraph.Literal('completed-paid-work'), graph)
        store.store.add(receipt)
        store.flush()
        before = set(store.store)
    finally:
        store.close()
    request = dict(semanticStorePath=str(path))
    backup = ExtractionRecords._backup_work_plan
    def crash(*args, **kwargs):
        saved = backup(*args, **kwargs)
        assert json.loads(Path(saved).read_text())['original'] == literal
        raise RuntimeError('simulated interruption after backup')
    with monkeypatch.context() as patch:
        patch.setattr(ExtractionRecords, '_backup_work_plan', crash)
        with pytest.raises(RuntimeError, match='after backup'):
            upgrade_extraction_ledger(request, execute=True, topology_only=True)
    store = OxigraphStore(path)
    try:
        assert set(store.store) == before
    finally:
        store.close()
    request_file = tmp_path/'request.json'
    request_file.write_text(json.dumps(request))
    def run_separate_process():
        completed = subprocess.run([sys.executable, '-m', 'semantica.native_maintenance',
            '--repair-extraction-topology', '--execute', '--request-file', str(request_file)],
            capture_output=True, text=True, timeout=20, check=True)
        return json.loads(completed.stdout)
    result = run_separate_process()
    assert result['repairs'] == dict(depths=1, interruptedLeaves=1)
    assert result['backupCount'] == 1 and result['budgetGapCount'] == 4
    again = run_separate_process()
    assert again['plans'] == 0 and again['gaps'] == [] and again['budgetGapCount'] == 4
    store = OxigraphStore(path)
    try:
        assert receipt in set(store.store)
        actual = json.loads(next(store.store.quads_for_pattern(node,
            store._oxigraph.NamedNode(F+'workPlan'), None, graph)).object.value)
        assert actual == dict(units=[dict(child, depth=1, status='interrupted'), root])
    finally:
        store.close()
    assert upgrade_extraction_ledger(request)['gaps'] == []


def test_topology_budget_only_plan_is_not_rewritten(tmp_path):
    import json
    store = OxigraphStore(tmp_path/'budget-only')
    try:
        graph = ExtractionRecords._plan_graph(store, 'p')
        unit = dict(id='sha256:'+'a'*64, start=0, end=24, contextDigest='sha256:'+'b'*64,
            status='queued', attempts=0, depth=0)
        store.store.add(store._oxigraph.Quad(store._oxigraph.NamedNode('urn:test:plan'),
            store._oxigraph.NamedNode(F+'workPlan'),
            store._oxigraph.Literal(json.dumps(dict(units=[unit]))), graph))
        before = set(store.store)
        result = ExtractionRecords.repair_work_topologies(store, 'p', execute=True)
        assert result['plans'] == 0 and result['gaps'] == [] and result['budgetGapCount'] == 2
        assert set(store.store) == before
    finally:
        store.close()
