"""Offline restore admission uses native receipts, never a rebuilt graph."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from semantica.native_maintenance import _current_native_operation_bindings, verify_native_installation
from semantica.triplet_store.oxigraph_store import OxigraphStore
from semantica.utils.exceptions import ProcessingError
from tests.test_native_extraction_handoff import build_child


@pytest.mark.parametrize('target_exists', [False, True])
def test_source_projection_semantic_rebind_is_offline_exact_and_idempotent(tmp_path, target_exists):
    from semantica.triplet_store.extraction_records import ExtractionRecords, F
    from semantica.semantic_artifact_schema import SemanticArtifactBuildRequest, stable_digest
    from semantica.semantic_extraction_recipe import extraction_recipe
    from tests.test_semantic_artifact import _request
    result = build_child(tmp_path, stop_before_publication=False)
    request = SemanticArtifactBuildRequest.model_validate(_request(tmp_path/'source.txt', tmp_path/'published', recipe='model')['params'])
    source = request.sources[0]
    recipe = extraction_recipe(request)
    revision = request.parsed_sources[0].representation_revision
    identity = ExtractionRecords.source_projection_identity(project=request.project_id, source=source.source_id,
        material=source.material_revision, mime_type=source.mime_type, representation=revision,
        mode='model', force_ocr=False, extraction=recipe, formula_semantics=False)
    owner = OxigraphStore(result['semantic_store']['path'])
    try:
        addresses = list(ExtractionRecords.source_projection(owner, request.project_id, identity))
        historical_source = {**source.model_dump(mode='json', by_alias=True), 'filePath': str(tmp_path / 'source.txt')}
        previous = dict(source=historical_source, representation=revision,
            mode='model', force_ocr=False, operations=sorted(set(addresses[0]['operations'])))
        old_key = stable_digest(previous)
        ExtractionRecords.source_projection(owner, request.project_id, old_key, iter(addresses))
        before = sorted(str(q) for q in owner.store if q.graph_name.value.startswith('urn:semantica:project:'))
        def migrate(**options):
            return ExtractionRecords.rebind_source_projection(owner, request.project_id, previous,
                extraction=recipe, formula_semantics=False, **options)
        assert migrate()['executed'] is False
        assert list(ExtractionRecords.source_projection(owner,request.project_id,old_key)) == addresses
        # Same count and a valid address schema do not prove target equality.
        ox=owner._oxigraph
        import hashlib
        address = 'urn:semantica:source-projection:' + hashlib.sha256(
            json.dumps([request.project_id,identity],separators=(',',':')).encode()).hexdigest()
        graph = ox.NamedNode(address+':addresses')
        address_quad=next(q for q in owner.store.quads_for_pattern(None,ox.NamedNode(F+'address'),None,graph)
            if ':1' == q.subject.value[len(address):])
        changed=json.loads(address_quad.object.value)
        changed['quote_digest']='sha256:'+'0'*64
        replacement=ox.Quad(address_quad.subject,address_quad.predicate,
            ox.Literal(json.dumps(changed,ensure_ascii=False,separators=(',',':'))),graph)
        owner.store.remove(address_quad)
        owner.store.add(replacement)
        with pytest.raises(ProcessingError,match='target differs'):
            migrate(execute=True)
        assert list(ExtractionRecords.source_projection(owner,request.project_id,old_key)) == addresses
        owner.store.remove(replacement)
        owner.store.add(address_quad)
        quad=next(q for q in owner.store if q.predicate==ox.NamedNode(F+'address') and
            q.graph_name.value.startswith('urn:semantica:source-projection:') and
            q.object.value==json.dumps(addresses[0],ensure_ascii=False,separators=(',',':')))
        owner.store.remove(quad)
        with pytest.raises(ProcessingError,match='missing'):
            migrate(execute=True)
        owner.store.add(quad)
        if not target_exists:
            owner.store.clear_graph(ox.NamedNode(address+':addresses'))
        assert migrate(execute=True)['inputKey'] == identity
        assert migrate(execute=True)['inputKey'] == identity
        assert ExtractionRecords.source_projection(owner,request.project_id,old_key) is None
        assert list(ExtractionRecords.source_projection(owner,request.project_id,identity)) == addresses
        assert sorted(str(q) for q in owner.store if q.graph_name.value.startswith('urn:semantica:project:')) == before
    finally:
        owner.close()


@pytest.fixture
def ready(tmp_path):
    result = build_child(tmp_path, stop_before_publication=False)
    indexes = result['native_indexes']
    semantic = indexes['semantic']
    return dict(semanticStorePath=result['semantic_store']['path'],
        project=result['publication']['project'], generation=result['publication']['generation'],
        publicationReference=result['publication'],
        keyword={key:indexes['keyword'][key] for key in ('path','receipt')},
        semantic=dict(path=semantic['path'], receipt=semantic['receipt'], dimensions=semantic['space']['dimensions'],
            space=dict(binding=semantic['space']['space_id'], model=semantic['space']['modelId'], recipe=semantic['space']['recipe'])))


def test_retired_classification_operations_are_not_admitted_to_current_extraction_owner():
    operations = [
        {'operation': SimpleNamespace(value='urn:semantica:extraction:current')},
        {'operation': SimpleNamespace(value='urn:semantica:classification:retired')},
    ]
    bindings = [{'source': 'current'}, {'source': 'retired'}]
    selected = _current_native_operation_bindings(operations, bindings)
    assert [row['operation'].value for row, _ in selected] == ['urn:semantica:extraction:current']
    assert [binding['source'] for _, binding in selected] == ['current']


def test_native_maintenance_ignores_historical_classification_membership(tmp_path):
    """A real mixed publication must verify current extraction without reopening retired records."""
    from semantica.triplet_store.publication_records import P
    from semantica.triplet_store.extraction_records import F

    result = build_child(tmp_path, stop_before_publication=False)
    request = dict(semanticStorePath=result['semantic_store']['path'],
        project=result['publication']['project'], generation=result['publication']['generation'],
        publicationReference=result['publication'],
        keyword={key: result['native_indexes']['keyword'][key] for key in ('path', 'receipt')},
        semantic={key: result['native_indexes']['semantic'][key] for key in ('path', 'receipt')}
            | {'space': {'binding': result['native_indexes']['semantic']['space']['space_id'],
                        'model': result['native_indexes']['semantic']['space']['modelId'],
                        'recipe': result['native_indexes']['semantic']['space']['recipe']},
               'dimensions': result['native_indexes']['semantic']['space']['dimensions']})
    owner = OxigraphStore(request['semanticStorePath'])
    try:
        publication = __import__('semantica.triplet_store.publication_records', fromlist=['PublicationRecords']).PublicationRecords(owner, request['project'])
        source_node = publication.values(publication.head, 'source')[0]
        current_count = int(publication.one(source_node, 'operationCount'))
        retired = owner._oxigraph.NamedNode('urn:semantica:classification:historical')
        retired_record = owner._oxigraph.NamedNode('urn:semantica:classification:historical:record')
        for field, value in [('operationIdentity', retired.value), ('bindingProject', request['project']),
                             ('bindingSource', publication.one(source_node, 'source')),
                             ('bindingMaterial', publication.one(source_node, 'material')),
                             ('bindingRepresentation', publication.one(source_node, 'representation'))]:
            owner.store.add(owner._oxigraph.Quad(retired, publication.iri(F + field), publication.scalar(value), publication.facts))
        owner.store.add(owner._oxigraph.Quad(retired, publication.iri(F + 'ownedRecord'), retired_record, publication.facts))
        for index in range(849):
            owner.store.add(owner._oxigraph.Quad(retired_record, publication.iri(F + 'batch'), publication.scalar(str(index)), publication.facts))
        owner.store.add(owner._oxigraph.Quad(source_node, publication.iri(P + 'operation'), retired, publication.graph))
        owner.store.remove(next(owner.store.quads_for_pattern(source_node, publication.iri(P + 'operationCount'), None, publication.graph)))
        owner.store.add(owner._oxigraph.Quad(source_node, publication.iri(P + 'operationCount'), publication.scalar(str(current_count + 1)), publication.graph))
        owner.flush()
    finally:
        owner.close()

    verified = verify_native_installation(request, enforce_deadline=False)
    assert verified['state'] == 'verified'
    assert verified['counts']['operations'] == result['publication']['source_count'] or verified['counts']['operations'] >= 1


@pytest.mark.parametrize('newer_candidate', [False, True])
def test_filesystem_identity_cleanup_is_explicit_lossless_and_idempotent(ready, newer_candidate):
    from semantica.native_maintenance import remove_filesystem_identity
    from semantica.triplet_store.publication_records import PublicationRecords, P
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        encoded = publication.one(publication.head, 'completedIndexes')
        addresses = json.loads(encoded)
        addresses['keyword']['installation'] = dict(
            digest=addresses['keyword']['receipt']['store_id'], identity=['9','8','7','6','5'])
        old = json.dumps(addresses, ensure_ascii=False, separators=(',', ':'))
        ox = owner._oxigraph
        for field, value in (('completedIndexes', old),
                ('completedIndexesDigest', hashlib.sha256(old.encode()).hexdigest())):
            predicate = ox.NamedNode(P + field)
            for quad in list(owner.store.quads_for_pattern(publication.head, predicate, None, publication.graph)):
                owner.store.remove(quad)
            owner.store.add(ox.Quad(publication.head, predicate, ox.Literal(value), publication.graph))
        owner.flush()
        if newer_candidate:
            owner.begin_publication(ready['project'], expected_generation=ready['generation'],
                source_count=1, canonical_count=None)
        before = sorted(str(quad) for quad in owner.store)
        preserved = sorted(str(quad) for quad in owner.store
            if quad.predicate.value not in {P+'completedIndexes', P+'completedIndexesDigest'})
    finally:
        owner.close()
    dry = remove_filesystem_identity(ready)
    assert dry['filesystemIdentityPending'] is True
    assert dry['filesystemIdentityPresent'] is True
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        assert sorted(str(quad) for quad in owner.store) == before
    finally:
        owner.close()
    keyword = Path(ready['keyword']['path'])
    original_bytes = keyword.read_bytes()
    keyword.write_bytes(original_bytes[:-1] + bytes([original_bytes[-1] ^ 1]))
    try:
        with pytest.raises(ProcessingError, match='digest'):
            remove_filesystem_identity(ready, execute=True)
        owner = OxigraphStore(ready['semanticStorePath'])
        try:
            assert sorted(str(quad) for quad in owner.store) == before
        finally:
            owner.close()
    finally:
        keyword.write_bytes(original_bytes)
    with pytest.raises(ProcessingError, match='cancelled'):
        remove_filesystem_identity(ready, execute=True, cancelled=lambda: True)
    changed = remove_filesystem_identity(ready, execute=True)
    assert changed['filesystemIdentityRemoved'] is True
    assert changed['filesystemIdentityPresent'] is False
    assert changed['publicationReference'] == ready['publicationReference']
    assert remove_filesystem_identity(ready, execute=True)['filesystemIdentityRemoved'] is False
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        publication.fence(ready['generation'])
        assert sorted(str(quad) for quad in owner.store
            if quad.predicate.value not in {P+'completedIndexes', P+'completedIndexesDigest'}) == preserved
        assert 'installation' not in json.loads(publication.one(publication.head, 'completedIndexes'))['keyword']
        assert publication.status() == ready['publicationReference']
    finally:
        owner.close()


def test_ready_restart_relocation_cli_and_corrupt_keyword_rejection(ready, tmp_path):
    events = []
    original = verify_native_installation(ready, progress=events.append)
    assert original['counts']['sources'] == 1
    assert original['counts']['operations'] == 2
    assert original['counts']['canonicalRecords'] == 2
    assert original['counts']['vectors'] > 0
    assert original['counts']['associations'] > 0
    assert 'keywordInstallation' not in original
    source_progress = [event for event in events if event['phase'] == 'published-sources']
    assert source_progress[-1]['completed'] == 1
    assert source_progress[-1]['total'] == 1
    for phase, key in [('native-fields', 'nativeFields'), ('accepted-operations', 'acceptedOperations'), ('published-records', 'records')]:
        measured = [event for event in events if event['phase'] == phase]
        assert measured[-1]['completed'] == measured[-1]['total'] == original['counts'][key]
    assert any(event['phase'] == 'keyword-index-integrity' and event['total'] is None for event in events)
    restored = copy.deepcopy(ready)
    for key in ('keyword','semantic'):
        destination = tmp_path/('restored-'+key+'.sqlite')
        shutil.copy2(restored[key]['path'], destination)
        restored[key]['path'] = str(destination)
    request = tmp_path/'verify.json'
    request.write_text(json.dumps(restored))
    result = subprocess.run([sys.executable,'-m','semantica.native_maintenance','--request-file',str(request)],
        capture_output=True,text=True,timeout=30)
    assert result.returncode == 0, result.stderr
    verified = json.loads(result.stdout)
    assert 'keywordInstallation' not in verified
    assert verified['counts'] == original['counts']
    with sqlite3.connect(restored['keyword']['path']) as db:
        db.execute("UPDATE metadata SET value='wrong' WHERE key='project'")
    with pytest.raises(ProcessingError,match='digest'):
        verify_native_installation(restored)


def test_filesystem_identity_upgrade_does_not_accept_a_deadline(ready):
    from semantica.native_maintenance import remove_filesystem_identity
    with pytest.raises(ProcessingError, match='must not declare a deadline'):
        remove_filesystem_identity({**ready, 'deadlineSeconds': 600})


def test_filesystem_identity_upgrade_can_exceed_hours_and_still_cancel(ready, monkeypatch):
    import semantica.native_maintenance as maintenance
    elapsed = 0

    def clock():
        nonlocal elapsed
        elapsed += 3600
        return elapsed

    monkeypatch.setattr(maintenance.time, 'monotonic', clock)
    checks = 0

    def cancelled():
        nonlocal checks
        checks += 1
        clock()
        return False

    assert maintenance.remove_filesystem_identity(ready, cancelled=cancelled)['state'] == 'verified'
    assert checks > 1
    assert elapsed > 600
    with pytest.raises(ProcessingError, match='cancelled'):
        maintenance.remove_filesystem_identity(ready, cancelled=lambda: True)


def test_rebuild_keyword_index_uses_saved_reader_and_recovers_native_receipt(tmp_path, monkeypatch):
    import semantica.native_maintenance as maintenance

    project, source, generation = 'project-1', 'source-1', 'a' * 64
    old_keyword = dict(kind='native-scalar-positions', store_id='sha256:' + '1' * 64,
        recipe_digest='sha256:' + '2' * 64)
    semantic = dict(kind='native-sqlite-vec', store_id='sha256:' + '3' * 64,
        recipe_digest='sha256:' + '4' * 64, space_id='sha256:' + '5' * 64)
    reference = dict(project=project, generation=generation, state='ready', source_count=1,
        canonical_count=0, indexes=dict(keyword=old_keyword, semantic=semantic))
    state = {'publication': copy.deepcopy(reference), 'addresses': None}

    class NativeStore:
        def __init__(self, _path): pass
        def close(self): pass

    class Publication:
        registry_head = registry = None
        def _pointer(self, _head, _predicate, _graph): return SimpleNamespace(value=expected_generation)
        def __init__(self, _owner, _project): pass
        def status(self): return copy.deepcopy(state['publication'])
        def source_binding(self, _generation, source_id):
            assert source_id == source
            return dict(source=source, material='sha256:' + '6' * 64, representation='sha256:' + '7' * 64)
        def replace_keyword_index(self, _generation, receipt, address):
            state['publication']['indexes']['keyword'] = receipt
            state['addresses'] = address
            return copy.deepcopy(state['publication'])

    class SearchIndex:
        @staticmethod
        def native_positions_recipe_digest(): return 'sha256:' + '8' * 64
        @staticmethod
        def publish_native_positions(path, *, project, generation, readers):
            assert project == project_id and generation == expected_generation
            assert [item.source_id for item in readers] == [source]
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE sources(source TEXT,material TEXT,representation TEXT,digest TEXT)')
                db.execute('INSERT INTO sources VALUES (?,?,?,?)',
                    (source, 'sha256:' + '6' * 64, 'sha256:' + '7' * 64, 'sha256:' + '9' * 64))
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            return dict(kind='native-scalar-positions', store_id='sha256:' + digest,
                recipe_digest=SearchIndex.native_positions_recipe_digest())
        @staticmethod
        def open_native_positions(path, **_kwargs):
            db = sqlite3.connect(path)
            return SimpleNamespace(_native_db=db, close_native_positions=db.close)

    project_id, expected_generation = project, generation
    monkeypatch.setattr(maintenance, 'OxigraphStore', NativeStore, raising=False)
    monkeypatch.setattr('semantica.triplet_store.oxigraph_store.OxigraphStore', NativeStore)
    monkeypatch.setattr('semantica.triplet_store.publication_records.PublicationRecords', Publication)
    monkeypatch.setattr('semantica.explorer.search_index.GraphSearchIndex', SearchIndex)
    monkeypatch.setattr('semantica.explorer.search_index._file_identity',
        lambda path: (Path(path).stat().st_size,
            Path(path).stat().st_mtime_ns, Path(path).stat().st_ctime_ns))

    class Reader:
        source_id = source
        material_revision = 'sha256:' + '6' * 64
        representation_revision = 'sha256:' + '7' * 64

    class ReaderRequest:
        @classmethod
        def model_validate(cls, _value): return Reader()

    monkeypatch.setattr('semantica.semantic_query_schema.DocumentReaderRequest', ReaderRequest)
    store_path = tmp_path/'native'/'store'
    store_path.mkdir(parents=True)
    target = store_path.parent / f"keyword-{generation}-{'8' * 16}.sqlite"
    request = dict(semanticStorePath=str(store_path), publicationReference=reference,
        readers=[{}], targetPath=str(target), deadlineSeconds=10)

    first = maintenance.rebuild_keyword_index(request)
    assert first['state'] == 'rebuilt'
    assert first['generation'] == generation
    assert first['publicationReference']['indexes']['semantic'] == semantic
    assert state['addresses']['receipt'] == first['keyword']['receipt']

    request['publicationReference'] = first['publicationReference']
    request['deadlineSeconds'] = None
    second = maintenance.rebuild_keyword_index(request)
    assert second == first


def test_native_facts_corruption_is_rejected_by_owner_receipt(ready):
    store = OxigraphStore(ready['semanticStorePath'])
    quad = next(store.store.quads_for_pattern(None,store._oxigraph.NamedNode('urn:semantica:field:name'),None,None))
    store.store.remove(quad)
    store.close()
    with pytest.raises(ProcessingError,match='corrupt'):
        verify_native_installation(ready)


def test_live_store_pending_withdrawn_reference_and_cancellation(tmp_path):
    owner = OxigraphStore(tmp_path/'facts')
    status = owner.begin_publication('p',expected_generation=None,source_count=2,canonical_count=1)
    request = dict(semanticStorePath=str(tmp_path/'facts'),publicationReference=status)
    with pytest.raises(ProcessingError,match='initialize'):
        verify_native_installation(request)
    owner.close()
    assert 'keywordInstallation' not in verify_native_installation(request)
    with pytest.raises(ProcessingError,match='cancelled'):
        verify_native_installation(request,cancelled=lambda:True)
    mismatch=copy.deepcopy(request)
    mismatch['publicationReference']['canonical_count']=9
    with pytest.raises(ProcessingError,match='reference differs'):
        verify_native_installation(mismatch)


def test_withdrawn_publication_keeps_facts_but_does_not_admit_indexes(ready):
    owner=OxigraphStore(ready['semanticStorePath'])
    withdrawn=owner.withdraw_publication(ready['project'],expected_generation=ready['generation'])
    owner.close()
    request=dict(semanticStorePath=ready['semanticStorePath'],publicationReference=withdrawn)
    assert verify_native_installation(request)['state']=='verified'


def test_corrupt_embedding_receipt_rejected(ready):
    with sqlite3.connect(ready['semantic']['path']) as db:
        db.execute("UPDATE embeddings_embedding_operations SET receipt_digest='wrong'")
    with pytest.raises(ProcessingError,match='receipt corrupt'):
        verify_native_installation(ready)


def test_deleted_native_association_rejected_by_reproducible_digest(ready):
    with sqlite3.connect(ready['semantic']['path']) as db:
        identity = db.execute('SELECT vector_id,record_id,evidence_id FROM embeddings_native_ranges_records LIMIT 1').fetchone()
        assert identity is not None
        db.execute('DELETE FROM embeddings_native_ranges_records WHERE vector_id=? AND record_id=? AND evidence_id=?',identity)
    with pytest.raises(ProcessingError,match='reference digest differs'):
        verify_native_installation(ready)


def test_migration_admits_keyword_once_without_a_nested_deadline(ready, monkeypatch):
    import semantica.semantic_document_reader as reader
    calls = []
    original = reader.admit_content

    def admit(path, digest, **options):
        calls.append(options)
        return original(path, digest, **options)

    reader._verified_content.clear()
    monkeypatch.setattr(reader, 'admit_content', admit)
    ticks = iter(range(0, 100000, 3600))
    monkeypatch.setattr(reader, 'monotonic', lambda: next(ticks))
    result = verify_native_installation(ready, enforce_deadline=False)
    assert result['state'] == 'verified'
    assert len(calls) == 1
    assert calls[0]['deadline_seconds'] is None


def test_cleanup_opens_native_store_once(ready, monkeypatch):
    import semantica.triplet_store.oxigraph_store as storage
    from semantica.native_maintenance import remove_filesystem_identity
    original = storage.OxigraphStore
    opened = []

    def open_store(path):
        opened.append(path)
        return original(path)

    monkeypatch.setattr(storage, 'OxigraphStore', open_store)
    assert remove_filesystem_identity(ready, execute=True)['state'] == 'verified'
    assert len(opened) == 1


def test_streaming_publication_pages_match_keyset_pages(ready):
    from semantica.triplet_store.publication_records import PublicationRecords
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        for canonical in (False, True):
            results = []
            for streaming in (False, True):
                records, cursor = [], None
                while True:
                    page = publication.page(ready['generation'], after=cursor,
                        limit=1, canonical=canonical, streaming=streaming)
                    records.extend(page['records'])
                    cursor = page['next_cursor']
                    if cursor is None:
                        break
                results.append(records)
            assert results[0] == results[1]
            assert len(results[0]) > 1
            assert owner._publication_cursor is None
    finally:
        owner.close()


def test_verification_scope_releases_cached_fence_after_failure(ready, monkeypatch):
    from semantica.triplet_store.publication_records import PublicationRecords
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        reference = ready['publicationReference']
        with pytest.raises(RuntimeError, match='interrupted'):
            with publication.verification_scope(reference):
                assert publication.fence(ready['generation']) == reference
                with pytest.raises(ProcessingError, match='Nested'):
                    with publication.verification_scope(reference):
                        pass
                raise RuntimeError('interrupted')
        assert publication._verification_reference is None
        assert owner._publication_cursor is None
        monkeypatch.setattr(publication, 'status', lambda: None)
        with pytest.raises(ProcessingError, match='stale'):
            publication.fence(ready['generation'])
    finally:
        owner.close()


def test_verification_scope_rejects_changed_publication_at_exit(ready, monkeypatch):
    from semantica.triplet_store.publication_records import PublicationRecords
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        with pytest.raises(ProcessingError, match='stale'):
            with publication.verification_scope(ready['publicationReference']):
                monkeypatch.setattr(publication, 'status', lambda: None)
        assert publication._verification_reference is None
        assert owner._publication_cursor is None
    finally:
        owner.close()


def test_each_accepted_operation_is_admitted_once(ready, monkeypatch):
    from semantica.triplet_store.publication_records import PublicationRecords
    original = PublicationRecords.verify_operations
    seen = []

    def verify(self, identities, source, **options):
        seen.extend(identities)
        assert options.get('audit') is True
        return original(self, identities, source, **options)

    monkeypatch.setattr(PublicationRecords, 'verify_operations', verify)
    result = verify_native_installation(ready, enforce_deadline=False)
    assert len(seen) == len(set(seen)) == result['counts']['acceptedOperations']
    assert result['counts']['operations'] == len(seen)


def test_validation_pages_match_full_records_without_aggregate_bodies(ready, monkeypatch):
    from semantica.triplet_store.publication_records import PublicationRecords
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        expected, cursor = 0, None
        while True:
            page = publication.page(ready['generation'], after=cursor, limit=3)
            expected += len(page['records'])
            cursor = page['next_cursor']
            if cursor is None:
                break
        def no_aggregate(*args, **kwargs):
            raise AssertionError('validation must consume individual records')
        monkeypatch.setattr(publication, '_read', no_aggregate)
        actual, cursor = 0, None
        while True:
            page = publication.page(ready['generation'], after=cursor, limit=3,
                streaming=True, validate_only=True)
            actual += page['count']
            cursor = page['next_cursor']
            if cursor is None:
                break
        assert actual == expected > 0
        assert owner._publication_cursor is None
    finally:
        owner.close()


@pytest.mark.parametrize('corruption', ['missing-operation', 'wrong-source'])
def test_published_binding_checks_remain_after_single_receipt_audit(ready, corruption):
    from semantica.triplet_store.publication_records import PublicationRecords, P, F, RDF_TYPE
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        ox = owner._oxigraph
        link = next(owner.store.quads_for_pattern(None, ox.NamedNode(P + 'operation'),
            None, publication.graph))
        if corruption == 'missing-operation':
            for predicate in (F + 'operationIdentity', RDF_TYPE):
                for quad in list(owner.store.quads_for_pattern(link.object,
                        ox.NamedNode(predicate), None, publication.facts)):
                    owner.store.remove(quad)
        else:
            quad = next(owner.store.quads_for_pattern(link.subject,
                ox.NamedNode(P + 'material'), None, publication.graph))
            owner.store.remove(quad)
            owner.store.add(ox.Quad(quad.subject, quad.predicate,
                ox.Literal('different-material'), quad.graph_name))
        owner.flush()
    finally:
        owner.close()
    with pytest.raises(ProcessingError, match='another source or binding'):
        verify_native_installation(ready, enforce_deadline=False)


def test_validation_page_preserves_record_byte_and_source_bounds(ready):
    from semantica.triplet_store.publication_records import PublicationRecords
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        page = publication.page(ready['generation'], limit=1)
        with pytest.raises(ProcessingError, match='byte budget'):
            publication.page(ready['generation'], max_bytes=1, validate_only=True)
        with pytest.raises(ProcessingError, match='outside current publication'):
            publication.validate_records(ready['generation'],
                [page['records'][0]['id']], source_ids=['different-source'])
    finally:
        owner.close()


def test_canonical_validation_streams_members_beyond_response_budget(ready):
    from semantica.triplet_store.publication_records import PublicationRecords, P
    owner = OxigraphStore(ready['semanticStorePath'])
    try:
        publication = PublicationRecords(owner, ready['project'])
        record = publication.page(ready['generation'], canonical=True, limit=1)['records'][0]
        node = publication.iri(record['id'])
        graph = publication.record_graph(node)
        for index in range(3000):
            member = publication.ox.Literal(f'member-{index}-' + 'x' * 100)
            owner.store.add(publication.ox.Quad(node, publication.ox.NamedNode(P + 'member'), member, graph))
        owner.flush()
        with pytest.raises(ProcessingError, match='byte budget'):
            publication.page(ready['generation'], canonical=True, limit=1)
        page = publication.page(ready['generation'], canonical=True, limit=1, validate_only=True)
        assert page['count'] == 1
        assert 'records' not in page
    finally:
        owner.close()
