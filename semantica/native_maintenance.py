"""Offline integrity admission for native stores, including restored installations.

Verification never repairs data. Explicit source address indexing only adds lookup edges.
The caller stops the owning process,
verifies its archive byte manifest and supplies the exact publication receipt.
Opening Oxigraph takes its exclusive writer lock; a live owner is rejected.
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
from contextlib import ExitStack
from itertools import islice
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from .utils.exceptions import ProcessingError

def verify_native_installation(request, *, cancelled=lambda: False, progress=lambda counts: None, enforce_deadline=True, _execute_cleanup=None):
    """Traverse native receipts incrementally; never build an aggregate graph.

    Request and final result are <=64KiB. SQLite page cache is 2MiB, hash reads 256KiB,
    RDF pages <=128 rows and existing typed receipt budgets remain enforced.
    Oxigraph queries can be interrupted by terminating the subprocess. Offline
    profile migration disables elapsed-time limits and retains cancellation.
    """
    from .triplet_store.oxigraph_store import OxigraphStore
    from .triplet_store.publication_records import PublicationRecords, P, F, RDF_TYPE
    from .explorer.search_index import GraphSearchIndex, _file_identity

    fields = {'semanticStorePath', 'project', 'generation', 'publicationReference', 'keyword', 'semantic', 'deadlineSeconds'}
    if (not isinstance(request, dict) or set(request) - fields
            or not {'semanticStorePath', 'publicationReference'} <= set(request)
            or len(json.dumps(request).encode()) > 65536):
        raise ProcessingError('Invalid native maintenance request')
    seconds = request.get('deadlineSeconds', 600)
    if enforce_deadline and (type(seconds) is not int or not 1 <= seconds <= 600):
        raise ProcessingError('Native maintenance deadline must be 1..600 seconds')
    if not enforce_deadline and 'deadlineSeconds' in request:
        raise ProcessingError('Unbounded verification must not declare a deadline')
    deadline = time.monotonic() + seconds if enforce_deadline else None
    counts = dict(sources=0, operations=0, acceptedOperations=0, nativeFields=0,
        canonicalRecords=0, records=0, vectors=0, embeddingOperations=0, associations=0)

    def check():
        if cancelled() or (deadline is not None and time.monotonic() >= deadline):
            raise ProcessingError('Native maintenance cancelled or deadline exceeded')

    def path(value, directory=False):
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ProcessingError('Native maintenance requires absolute installed paths')
        result = Path(value)
        if result.is_symlink() or (not result.is_dir() if directory else not result.is_file()):
            raise ProcessingError('Native maintenance carrier missing or symlinked')
        return result

    def sqlite_integrity(db):
        db.execute('PRAGMA cache_size=-2048')
        db.set_progress_handler(lambda: (check(), 0)[1], 1000)
        rows = db.execute('PRAGMA integrity_check')
        if rows.fetchone() != ('ok',) or rows.fetchone() is not None:
            raise ProcessingError('Native SQLite integrity check failed')

    reference = request['publicationReference']
    if (not isinstance(reference, dict) or set(reference) != {'project','generation','state','source_count','canonical_count','indexes'}
            or reference['state'] not in {'pending','ready','withdrawn'}
            or request.get('project', reference['project']) != reference['project']
            or request.get('generation', reference['generation']) != reference['generation']):
        raise ProcessingError('Native maintenance requires the complete publication reference')
    check()
    owner = OxigraphStore(path(request['semanticStorePath'], True))
    keyword_owner = vector_owner = None
    verification = ExitStack()
    try:
        publication = PublicationRecords(owner, reference['project'])
        verification.enter_context(publication.verification_scope(reference))
        generation = reference['generation']
        # Pending builds can contain accepted paid work not yet referenced by
        # publication membership. Verify those canonical owner operations too.
        progress(dict(phase='counting-native-fields', completed=0, total=None, counts=dict(counts)))
        native_total = sum(int(next(iter(owner.store.query(
            f'SELECT (COUNT(*) AS ?count) WHERE {{ GRAPH {graph} {{ ?s ?p ?o }} }}')))['count'].value)
            for graph in (publication.facts, publication.graph))
        check()
        progress(dict(phase='native-fields', completed=0, total=native_total, counts=dict(counts)))
        for graph in (publication.facts, publication.graph):
            for quad in owner.store.quads_for_pattern(None,None,None,graph):
                check()
                if len(str(quad).encode()) > 262144:
                    raise ProcessingError('Native stored field exceeds verification budget')
                counts['nativeFields'] += 1
                if counts['nativeFields'] % 4096 == 0:
                    progress(dict(phase='native-fields', completed=counts['nativeFields'], total=native_total, counts=dict(counts)))
        progress(dict(phase='native-fields', completed=counts['nativeFields'], total=native_total, counts=dict(counts)))
        progress(dict(phase='counting-accepted-operations', completed=0, total=None, counts=dict(counts)))
        operation_total = int(next(iter(owner.store.query(f'''SELECT (COUNT(DISTINCT ?operation) AS ?count) WHERE {{ GRAPH {publication.facts} {{
            ?operation ?operationPredicate ?operationValue .
            FILTER(?operationPredicate IN (<{F}operationIdentity>, <{RDF_TYPE}>))
            FILTER(REGEX(STR(?operation), "^urn:semantica:extraction:[0-9a-f]{{64}}$")) }} }}''')))['count'].value)
        check()
        progress(dict(phase='accepted-operations', completed=0, total=operation_total, counts=dict(counts)))
        operation_after = ''
        while True:
            check()
            operations = list(owner.store.query(f'''SELECT DISTINCT ?operation WHERE {{ GRAPH {publication.facts} {{
                ?operation ?operationPredicate ?operationValue .
                FILTER(?operationPredicate IN (<{F}operationIdentity>, <{RDF_TYPE}>))
                FILTER(REGEX(STR(?operation), "^urn:semantica:extraction:[0-9a-f]{{64}}$"))
                FILTER(STR(?operation) > {publication.ox.Literal(operation_after)}) }}}} ORDER BY ?operation LIMIT 128'''))
            if not operations:
                break
            bindings = []
            for row in operations:
                check()
                operation = row['operation']
                source = {}
                for field in ('source','material','representation'):
                    predicate = publication.ox.NamedNode(F+'binding'+field[0].upper()+field[1:])
                    values = []
                    for quad in owner.store.quads_for_pattern(operation,predicate,None,publication.facts):
                        values.append(quad.object.value)
                        if len(values) > 1:
                            break
                    if len(values) != 1:
                        raise ProcessingError('Native accepted operation binding incomplete: ' + operation.value)
                    source[field] = values[0]
                bindings.append(source)
                counts['acceptedOperations'] += 1
            publication.verify_operations(
                [row['operation'].value for row in operations], bindings, audit=True)
            check()
            operation_after = operations[-1]['operation'].value
            progress(dict(phase='accepted-operations', completed=counts['acceptedOperations'], total=operation_total, counts=dict(counts)))
        # Stream each source and its operation references. Operation receipts
        # validate typed facts, native grounding and paid-result digests.
        after = ''
        while True:
            check()
            query = f'''SELECT ?node ?source WHERE {{ GRAPH {publication.graph} {{
                {publication.head} <{P}source> ?node . ?node <{P}source> ?source . }}
                FILTER(STR(?source) > {publication.ox.Literal(after)}) }} ORDER BY ?source LIMIT 128'''
            batch = list(owner.store.query(query))
            if not batch:
                break
            for row in batch:
                check()
                source = {field: publication.one(row['node'], field) for field in ('source','material','representation','recipe')}
                operation_after, operation_count = '', 0
                while True:
                    check()
                    operations = list(owner.store.query(f'''SELECT ?operation WHERE {{ GRAPH {publication.graph} {{
                        {row['node']} <{P}operation> ?operation . }}
                        FILTER(STR(?operation) > {publication.ox.Literal(operation_after)}) }} ORDER BY ?operation LIMIT 128'''))
                    if not operations:
                        break
                    for operation in operations:
                        check()
                        operation_count += 1
                        counts['operations'] += 1
                    # Every operation was fully audited above, including pending paid work.
                    # Recheck publication bindings here without reopening its receipt.
                    for operation in operations:
                        node = operation['operation']
                        for field, expected in dict(operationIdentity=node.value,
                                bindingSource=source['source'], bindingMaterial=source['material'],
                                bindingRepresentation=source['representation']).items():
                            values = list(islice(owner.store.quads_for_pattern(node,
                                publication.ox.NamedNode(F + field), None, publication.facts), 2))
                            if len(values) != 1 or values[0].object.value != expected:
                                raise ProcessingError('Publication operation belongs to another source or binding')
                    operation_after = operations[-1]['operation'].value
                if reference['state'] == 'ready' and operation_count != int(publication.one(row['node'], 'operationCount')):
                    raise ProcessingError('Native publication source operation count differs')
                counts['sources'] += 1
            after = batch[-1]['source'].value
            progress(dict(phase='published-sources', completed=counts['sources'], total=reference['source_count'], counts=dict(counts)))
        if reference['state'] == 'ready':
            progress(dict(phase='counting-published-records', completed=0, total=None, counts=dict(counts)))
            record_total = int(next(iter(owner.store.query(f'''SELECT (COUNT(DISTINCT ?record) AS ?count) WHERE {{
                GRAPH {publication.graph} {{ {publication.head} <{P}source> ?source . ?source <{P}operation> ?operation }}
                GRAPH {publication.facts} {{ ?operation <{F}ownedRecord> ?record }} }}''')))['count'].value)
            check()
            if counts['sources'] != reference['source_count']:
                raise ProcessingError('Native publication source count differs')
            for canonical in (False, True):
                cursor = None
                while True:
                    check()
                    page = publication.page(generation, after=cursor, canonical=canonical,
                        streaming=True, validate_only=True)
                    counts['canonicalRecords' if canonical else 'records'] += page['count']
                    cursor = page['next_cursor']
                    progress(dict(phase='canonical-records' if canonical else 'published-records',
                        completed=counts['canonicalRecords' if canonical else 'records'],
                        total=reference['canonical_count'] if canonical else record_total, counts=dict(counts)))
                    if cursor is None:
                        break
            if counts['canonicalRecords'] != reference['canonical_count']:
                raise ProcessingError('Native canonical publication count differs')
            keyword, semantic = request.get('keyword'), request.get('semantic')
            if (not isinstance(keyword, dict) or set(keyword) != {'path','receipt'}
                    or keyword['receipt'] != reference['indexes']['keyword']
                    or not isinstance(semantic, dict) or set(semantic) != {'path','receipt','space','dimensions'}
                    or semantic['receipt'] != reference['indexes']['semantic']):
                raise ProcessingError('Ready native publication requires exact index installations')
            keyword_path = path(keyword['path'])
            before = _file_identity(keyword_path)
            try:
                keyword_owner = GraphSearchIndex.open_native_positions(keyword_path,
                    project=reference['project'], generation=generation, receipt=keyword['receipt'],
                    deadline_seconds=None if deadline is None else max(0, deadline - time.monotonic()),
                    check=check, progress=lambda completed, total: progress(dict(
                        phase='keyword-index-digest', completed=completed, total=total, counts=dict(counts))))
            except ValueError as error:
                raise ProcessingError(str(error)) from error
            progress(dict(phase='keyword-index-integrity', completed=0, total=None, counts=dict(counts)))
            sqlite_integrity(keyword_owner._native_db)
            keyword_sources = 0
            for source, material, representation in keyword_owner._native_db.execute('SELECT source,material,representation FROM sources'):
                check()
                binding = publication.source_binding(generation, source)
                if binding['material'] != material or binding['representation'] != representation:
                    raise ProcessingError('Native keyword source binding differs')
                keyword_sources += 1
            if keyword_sources != counts['sources'] or _file_identity(keyword_path) != before:
                raise ProcessingError('Native keyword source coverage or installation changed')
            progress(dict(phase='keyword-index-sources', completed=keyword_sources, total=reference['source_count'], counts=dict(counts)))
            progress(dict(phase='semantic-index-integrity', completed=0, total=None, counts=dict(counts)))
            vector_owner = _verify_vectors(path(semantic['path']), semantic, reference, publication, counts, check, sqlite_integrity, progress)
        else:
            if request.get('keyword') is not None or request.get('semantic') is not None or reference['indexes']:
                raise ProcessingError('Non-ready publication cannot admit query indexes')
        check()
        if publication.status() != reference:
            raise ProcessingError('Native publication changed during verification')
        result = dict(state='verified', project=reference['project'], generation=generation,
            publicationReference=reference, counts=counts)
        if len(json.dumps(result).encode()) > 65536:
            raise ProcessingError('Native maintenance response exceeds budget')
        if _execute_cleanup is not None:
            check()
            if publication.fence(generation, reference['state']) != reference:
                raise ProcessingError('Native publication changed before metadata cleanup')
            changed = publication.remove_filesystem_identity(generation, execute=_execute_cleanup)
            result.update(filesystemIdentityRemoved=bool(changed and _execute_cleanup),
                filesystemIdentityPending=bool(changed and not _execute_cleanup),
                filesystemIdentityPresent=publication.remove_filesystem_identity(generation))
        return result
    finally:
        try:
            verification.close()
        finally:
            if keyword_owner is not None:
                keyword_owner.close_native_positions()
            if vector_owner is not None:
                vector_owner.close()
            owner.close()


def upgrade_saved_source(request):
    """Explicit v2 -> current artifact migration; never an ordinary reader path.

    Preserve the historical representation identity and immutable original. Only
    redundant serialized mirrors are removed from the new native carrier.
    """
    from types import SimpleNamespace
    from .semantic_document_reader import _identity
    from .semantic_source_artifact import _write_parsed_source_artifact, _has_representation_identity, _safe_id
    from .source import normalized_processing_profile
    from .parse.document_contract import document_suffix
    if not isinstance(request, dict) or set(request) != {'artifactPath', 'artifactDigest', 'targetPath'}:
        raise ValueError('Invalid saved source upgrade request')
    source, target = Path(request['artifactPath']), Path(request['targetPath'])
    if (not source.is_absolute() or source.is_symlink() or not source.is_file()
            or not target.is_absolute() or target.is_symlink() or source.resolve() == target.resolve()):
        raise ValueError('Saved source upgrade requires distinct installed and staging paths')
    before = _identity(source)
    with source.open('rb') as stream:
        raw = stream.read(64 * 1024 * 1024 + 1)
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError('Saved source upgrade exceeds 64MiB budget')
    if 'sha256:' + hashlib.sha256(raw).hexdigest() != request['artifactDigest']:
        raise ValueError('Saved source upgrade artifact digest differs')
    payload = json.loads(raw)
    del raw
    document = payload.get('document')
    if (payload.get('protocol') != 'semantica.parsed-source.v2'
            or not isinstance(document, dict) or not _has_representation_identity(document)
            or not isinstance(payload.get('sourceId'), str) or not payload['sourceId']
            or document.get('content_hash') != payload.get('materialRevision')
            or not isinstance(payload.get('materialRevision'), str)
            or not isinstance(payload.get('mimeType'), str)
            or type(payload.get('forceOcr')) is not bool
            or not isinstance(payload.get('name'), str)
            or not isinstance(payload.get('parser'), str) or not payload['parser']
            or not isinstance(payload.get('parserVersion'), str) or not payload['parserVersion']
            or payload.get('origin') not in {'native', 'ocr', 'mixed', 'external', 'adapter'}
            or payload.get('processingRevision') != 'semantica-document-processing-v1'):
        raise ValueError('Unsupported or invalid historical saved source')
    previous_profile = payload.get('documentProcessing')
    if (not isinstance(previous_profile, dict) or previous_profile.get('pdfTextOrder') != 'coordinates'
            or previous_profile.get('processingRevision') != payload['processingRevision']):
        raise ValueError('Unsupported historical processing profile')
    profile = normalized_processing_profile({k: previous_profile[k] for k in
        ('mode', 'endpoint', 'bindingId', 'remoteCancellation') if previous_profile.get(k) is not None})
    suffix = document_suffix(source, payload['name'], payload['mimeType'], False)
    # Record the actual historical recipe, not today's implementation provenance.
    provenance = dict(protocol=payload['protocol'], processingRevision=payload['processingRevision'],
        profile=previous_profile, parser=payload['parser'], parserVersion=payload['parserVersion'],
        mimeType=payload['mimeType'], suffix=suffix, forceOcr=payload['forceOcr'])
    processing = 'sha256:' + hashlib.sha256(json.dumps(provenance, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()
    if document.get('format') == 'docling':
        if not isinstance(document.get('document'), dict):
            raise ValueError('Historical Docling native document is missing')
        for key in ('text', 'plain_text', 'doctags', 'reader', 'source'):
            document.pop(key, None)
    elif document.get('format') == 'plain-text':
        if not isinstance(document.get('text'), str):
            raise ValueError('Historical text scalar is missing')
        document.pop('source', None)
        document['format'] = 'text'
    else:
        raise ValueError('Unsupported historical native document format')
    current = {k: payload[k] for k in ('materialRevision', 'mimeType', 'forceOcr',
        'parser', 'parserVersion', 'origin')}
    current.update(protocol='semantica.parsed-source.v3', documentProcessing=profile,
        processingRevision=processing, document=document)
    source_id = payload['sourceId']
    output = target.parent / f'parsed-{_safe_id(source_id)}.json'
    if output.is_symlink() or output.resolve() == source.resolve():
        raise ValueError('Saved source upgrade output aliases its original')
    # Delegate serialization and indexing to the sole current native writer.
    operation = SimpleNamespace(output_dir=str(target.parent), source=SimpleNamespace(source_id=source_id))
    result = _write_parsed_source_artifact(operation, current)
    if _identity(source) != before:
        raise ValueError('Saved source changed during offline upgrade')
    result.update(sourceExtension=suffix, documentParserDigest=processing, forceOcr=payload['forceOcr'])
    return result


def rebuild_reader_index(request):
    """Offline projection upgrade, one bounded saved representation at a time.

    Never invokes a parser or model; only the canonical address writer is used.
    Originals stay immutable, and the caller adopts the new index atomically.
    """
    from .semantic_document_reader import write_reader_artifact, _identity
    from .semantic_query_schema import DocumentReaderRequest
    if not isinstance(request, dict) or set(request) != {'reader', 'targetPath'}:
        raise ValueError('Invalid reader index rebuild request')
    reader = DocumentReaderRequest.model_validate(request['reader'])
    source = Path(reader.artifact.path)
    target = Path(request['targetPath'])
    if (not source.is_absolute() or source.is_symlink() or not source.is_file()
            or not target.is_absolute() or target.is_symlink()
            or source.resolve() == target.resolve()):
        raise ValueError('Reader upgrade requires distinct installed and staging paths')
    before = _identity(source)
    # Explicit offline maintenance may traverse one complete document, never a project.
    with source.open('rb') as stream:
        raw = stream.read(64 * 1024 * 1024 + 1)
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError('Reader upgrade exceeds 64MiB per-document budget')
    if 'sha256:' + hashlib.sha256(raw).hexdigest() != reader.artifact.digest:
        raise ValueError('Reader artifact digest differs')
    payload = json.loads(raw)
    del raw
    if (payload.get('materialRevision') != reader.material_revision
            or payload.get('document', {}).get('representation_revision') != reader.representation_revision):
        raise ValueError('Reader representation identity differs')
    artifact_digest, index_digest, header = write_reader_artifact(target, payload)
    if artifact_digest != reader.artifact.digest or _identity(source) != before:
        raise ValueError('Reader upgrade changed representation digest or installation identity')
    return dict(artifactDigest=artifact_digest, readerIndexDigest=index_digest,
        readerIndexPath=str(target.with_suffix('.reader.sqlite')), readerHeader=header)


def rebuild_keyword_index(request, *, cancelled=lambda: False, progress=lambda counts: None):
    """Rebuild only the native lexical projection from installed readers."""
    from .explorer.search_index import GraphSearchIndex, _file_identity
    from .semantic_query_schema import DocumentReaderRequest
    from .triplet_store.oxigraph_store import OxigraphStore
    from .triplet_store.publication_records import PublicationRecords

    fields = {'semanticStorePath', 'publicationReference', 'readers', 'targetPath', 'deadlineSeconds'}
    if (not isinstance(request, dict) or set(request) != fields
            or len(json.dumps(request, ensure_ascii=False).encode()) > 65536
            or not isinstance(request['readers'], list) or len(request['readers']) > 512):
        raise ProcessingError('Invalid keyword index rebuild request')
    seconds = request['deadlineSeconds']
    if seconds is not None and (type(seconds) is not int or not 1 <= seconds <= 600):
        raise ProcessingError('Keyword index rebuild deadline must be null or 1..600 seconds')
    deadline = None if seconds is None else time.monotonic() + seconds

    def check():
        if cancelled() or (deadline is not None and time.monotonic() >= deadline):
            raise ProcessingError('Keyword index rebuild cancelled or deadline exceeded')

    store_path = Path(request['semanticStorePath'])
    if store_path.is_symlink() or not store_path.is_dir():
        raise ProcessingError('Keyword index rebuild requires an installed semantic store')
    store_path = store_path.resolve()
    reference = request['publicationReference']
    if (not isinstance(reference, dict) or set(reference) != {'project', 'generation', 'state', 'source_count', 'canonical_count', 'indexes'}
            or reference['state'] != 'ready' or type(reference['source_count']) is not int
            or not isinstance(reference['generation'], str)
            or len(reference['generation']) != 64
            or any(character not in '0123456789abcdef' for character in reference['generation'])):
        raise ProcessingError('Keyword index rebuild requires a complete ready publication')
    recipe = GraphSearchIndex.native_positions_recipe_digest()
    target = Path(request['targetPath'])
    expected_name = f"keyword-{reference['generation']}-{recipe.removeprefix('sha256:')[:16]}.sqlite"
    if (not target.is_absolute() or target.parent.resolve() != store_path.parent
            or target.name != expected_name or target.parent.is_symlink() or target.is_symlink()):
        raise ProcessingError('Keyword index rebuild target is outside its canonical project store')

    owner = OxigraphStore(store_path)
    try:
        publication = PublicationRecords(owner, reference['project'])
        active_generation = publication._pointer(publication.registry_head, 'active', publication.registry)
        if active_generation is None or active_generation.value != reference['generation']:
            raise ProcessingError('Native active publication differs from the host receipt')
        # The latest pointer may name an interrupted pending build. Startup
        # migration repairs only the active ready generation named by the host.
        publication.generation = active_generation
        actual = publication.status()
        expected_identity = {key: reference[key] for key in ('project', 'generation', 'state', 'source_count', 'canonical_count')}
        if (actual is None or any(actual.get(key) != value for key, value in expected_identity.items())
                or actual['indexes']['semantic'] != reference['indexes']['semantic']):
            raise ProcessingError('Native publication identity changed before keyword rebuild')
        if actual['indexes']['keyword'].get('kind') != 'native-scalar-positions':
            raise ProcessingError('Native keyword publication kind changed before keyword rebuild')

        readers = []
        seen = set()
        for raw in request['readers']:
            check()
            reader = DocumentReaderRequest.model_validate(raw)
            if reader.source_id in seen:
                raise ProcessingError('Keyword index rebuild contains duplicate source readers')
            seen.add(reader.source_id)
            binding = publication.source_binding(reference['generation'], reader.source_id)
            if (binding['material'] != reader.material_revision
                    or binding['representation'] != reader.representation_revision):
                raise ProcessingError('Keyword reader differs from published source identity')
            readers.append(reader)
        if len(readers) != reference['source_count']:
            raise ProcessingError('Keyword readers do not cover the complete publication')

        def installed_receipt(index_path):
            before = _file_identity(index_path)
            digest = hashlib.sha256()
            with index_path.open('rb') as stream:
                while block := stream.read(262144):
                    check()
                    digest.update(block)
            receipt = dict(kind='native-scalar-positions', store_id='sha256:' + digest.hexdigest(), recipe_digest=recipe)
            lexical_owner = GraphSearchIndex.open_native_positions(index_path, project=reference['project'],
                generation=reference['generation'], receipt=receipt)
            count = 0
            try:
                for source, material, representation in lexical_owner._native_db.execute(
                        'SELECT source,material,representation FROM sources'):
                    check()
                    binding = publication.source_binding(reference['generation'], source)
                    if binding['material'] != material or binding['representation'] != representation:
                        raise ProcessingError('Keyword index source binding differs')
                    count += 1
            finally:
                lexical_owner.close_native_positions()
            if count != reference['source_count'] or _file_identity(index_path) != before:
                raise ProcessingError('Keyword index source coverage or installation changed')
            return receipt, before

        if target.exists():
            receipt, identity = installed_receipt(target)
        else:
            staging = target.with_name(f'.{target.name}.upgrade')
            if staging.is_symlink():
                raise ProcessingError('Stale keyword rebuild stage is a symbolic link')
            staging.unlink(missing_ok=True)
            try:
                check()
                receipt = GraphSearchIndex.publish_native_positions(staging, project=reference['project'],
                    generation=reference['generation'], readers=readers)
                check()
                os.replace(staging, target)
                receipt, identity = installed_receipt(target)
            finally:
                staging.unlink(missing_ok=True)

        address = dict(path=str(target), receipt=receipt)
        if actual['indexes']['keyword'] != receipt:
            if (actual['generation'] != reference['generation']
                    or actual['indexes']['semantic'] != reference['indexes']['semantic']):
                raise ProcessingError('Native keyword publication changed during recovery')
            updated = publication.replace_keyword_index(reference['generation'], receipt, address)
        else:
            updated = actual
        if (updated['generation'] != reference['generation'] or updated['indexes']['keyword'] != receipt
                or updated['indexes']['semantic'] != reference['indexes']['semantic']):
            raise ProcessingError('Native keyword index adoption did not preserve publication identity')
        return dict(state='rebuilt', project=reference['project'], generation=reference['generation'],
            publicationReference=updated, keyword=dict(path=str(target), receipt=receipt))
    finally:
        owner.close()


def _verify_vectors(path, semantic, reference, publication, counts, check, sqlite_integrity, progress):
    from .vector_store.sqlite_vec_store import SQLiteVecStore
    from .vector_store import sqlite_vec_store as module
    dimensions, space = semantic['dimensions'], semantic['space']
    if (type(dimensions) is not int or not 1 <= dimensions <= 8192 or not isinstance(space, dict)
            or set(space) != {'binding','model','recipe'} or semantic['receipt']['space_id'] != space['binding']):
        raise ProcessingError('Native embedding installation space differs')
    owner = SQLiteVecStore(str(path), 'embeddings', dimensions, 'cosine', read_only=True)
    try:
        conn = owner._conn
        sqlite_integrity(conn)
        expected = json.dumps(space, sort_keys=True, separators=(',', ':'))
        if conn.execute('SELECT identity,dimension FROM embedding_space WHERE id=1').fetchone() != (expected, dimensions):
            raise ProcessingError('Native embedding space identity differs')
        project, generation, receipt = reference['project'], reference['generation'], semantic['receipt']
        row = conn.execute('SELECT generation,count,digest,recipe FROM embeddings_native_publications WHERE project=?', (project,)).fetchone()
        if row is None or (row[0],row[2],row[3]) != (generation,receipt['store_id'],receipt['recipe_digest']):
            raise ProcessingError('Native vector publication receipt differs')
        digest, count = owner.native_publication_digest(conn,project,generation,check=check)
        if digest != receipt['store_id'] or count != row[1]:
            raise ProcessingError('Native vector publication reference digest differs')
        operation_total = conn.execute('SELECT count(*) FROM embeddings_embedding_operations').fetchone()[0]
        progress(dict(phase='embedding-operation-receipts', completed=0, total=operation_total, counts=dict(counts)))
        # Revalidate accepted vectors one vector (<=32KiB) at a time; no matrix.
        for identity, count, digest, encoded, receipt_digest, accepted in conn.execute(
                'SELECT id,count,digest,receipt,receipt_digest,accepted_digest FROM embeddings_embedding_operations'):
            check()
            if (type(count) is not int or not 1 <= count <= 256 or len(encoded.encode()) > 65536
                    or not accepted or hashlib.sha256(encoded.encode()).hexdigest() != receipt_digest):
                raise ProcessingError('Native embedding operation receipt corrupt')
            hasher = hashlib.sha256()
            vectors = conn.execute('''SELECT vectors.embedding FROM json_each(?) offsets
                LEFT JOIN embeddings vectors ON vectors.id=? || ':' || offsets.value
                ORDER BY CAST(offsets.key AS INTEGER)''', (json.dumps(list(range(count))), identity))
            for vector in vectors:
                check()
                if vector[0] is None or len(vector[0]) != dimensions*4 or not module.np.all(module.np.isfinite(module.np.frombuffer(vector[0], dtype=module.np.float32))):
                    raise ProcessingError('Native accepted embedding vector missing or corrupt')
                hasher.update(vector[0])
            if hasher.hexdigest() != digest:
                raise ProcessingError('Native accepted embedding operation digest differs')
            counts['embeddingOperations'] += 1
            progress(dict(phase='embedding-operation-receipts', completed=counts['embeddingOperations'], total=operation_total, counts=dict(counts)))
        bindings = OrderedDict()
        operation_counts = OrderedDict()
        binding_bytes = 0
        vector_total = row[1]
        progress(dict(phase='embedding-ranges', completed=0, total=vector_total, counts=dict(counts)))
        for identity, source, material, representation, ranges in conn.execute(
                'SELECT vector_id,source,material,representation,ranges FROM embeddings_native_ranges WHERE project=? AND generation=?', (project,generation)):
            check()
            if len(ranges.encode()) > 65536 or not 1 <= len(json.loads(ranges)) <= 128:
                raise ProcessingError('Native vector range exceeds budget')
            binding = bindings.get(source)
            if binding is None:
                binding = publication.source_binding(generation, source)
                size = len(json.dumps([source, binding]).encode())
                if size > 262144:
                    raise ProcessingError('Native vector source binding exceeds budget')
                while bindings and (len(bindings) >= 128 or binding_bytes + size > 262144):
                    old_source, old_binding = bindings.popitem(last=False)
                    binding_bytes -= len(json.dumps([old_source, old_binding]).encode())
                bindings[source] = binding
                binding_bytes += size
            else:
                bindings.move_to_end(source)
            if binding['material'] != material or binding['representation'] != representation:
                raise ProcessingError('Native vector source binding differs')
            operation, separator, offset = identity.rpartition(':')
            adopted = operation_counts.get(operation)
            if adopted is None:
                adopted = conn.execute('SELECT count FROM embeddings_embedding_operations WHERE id=?', (operation,)).fetchone()
                if adopted is not None and len(operation.encode()) <= 4096:
                    if len(operation_counts) >= 128:
                        operation_counts.popitem(last=False)
                    operation_counts[operation] = adopted
            if not separator or not offset.isdecimal() or adopted is None or not 0 <= int(offset) < adopted[0]:
                raise ProcessingError('Native vector reference lacks accepted operation')
            counts['vectors'] += 1
            progress(dict(phase='embedding-ranges', completed=counts['vectors'], total=vector_total, counts=dict(counts)))
        if counts['vectors'] != row[1]:
            raise ProcessingError('Native vector publication count differs')
        association_total = conn.execute('SELECT count(*) FROM embeddings_native_ranges_records WHERE project=? AND generation=?', (project,generation)).fetchone()[0]
        progress(dict(phase='embedding-evidence-links', completed=0, total=association_total, counts=dict(counts)))
        associations = conn.execute('''SELECT links.vector_id,links.record_id,links.evidence_id,links.source,ranges.vector_id
            FROM embeddings_native_ranges_records links LEFT JOIN embeddings_native_ranges ranges
            ON ranges.project=links.project AND ranges.generation=links.generation
                AND ranges.vector_id=links.vector_id AND ranges.source=links.source
            WHERE links.project=? AND links.generation=?''', (project,generation))
        while batch := list(islice(associations, 64)):
            grouped = {}
            for vector, record, evidence, source, admitted in batch:
                check()
                if admitted is None:
                    raise ProcessingError('Native vector association has no scoped range')
                grouped.setdefault(source, []).extend([record, evidence])
            for source, identities in grouped.items():
                unique = list(dict.fromkeys(identities))
                check()
                if publication.validate_records(generation, unique, source_ids=[source]) != len(unique):
                    raise ProcessingError('Native vector association has missing native records')
            counts['associations'] += len(batch)
            progress(dict(phase='embedding-evidence-links', completed=counts['associations'], total=association_total, counts=dict(counts)))
        conn.set_progress_handler(None,0)
        return owner
    except BaseException:
        owner.close()
        raise


def index_native_source_projection(request, *, rebind=False, execute=False):
    """Explicit offline migration of one completed projection's lookup edges."""
    from .triplet_store.oxigraph_store import OxigraphStore
    from .triplet_store.publication_records import PublicationRecords
    from .triplet_store.extraction_records import ExtractionRecords

    fields = ({'semanticStorePath','publicationReference','previous','extraction','formulaSemantics'}
        if rebind else {'semanticStorePath','publicationReference','inputKey'})
    if (not isinstance(request,dict) or set(request)!=fields
            or len(json.dumps(request).encode())>65536):
        raise ProcessingError('Invalid source projection indexing request')
    path=request['semanticStorePath']
    if not isinstance(path,str) or not Path(path).is_absolute() or Path(path).is_symlink() or not Path(path).is_dir():
        raise ProcessingError('Source indexing requires an absolute existing store path')
    reference=request['publicationReference']
    if not isinstance(reference,dict) or not isinstance(reference.get('project'),str):
        raise ProcessingError('Source indexing requires the exact publication reference')
    owner=OxigraphStore(path)
    try:
        if PublicationRecords(owner,reference['project']).status()!=reference:
            raise ProcessingError('Native publication reference differs from installed owner')
        if rebind:
            return ExtractionRecords.rebind_source_projection(owner, reference['project'], request['previous'],
                extraction=request['extraction'], formula_semantics=request['formulaSemantics'], execute=execute)
        ExtractionRecords.index_source_projection(owner,reference['project'],request['inputKey'])
        return dict(indexed=True,publicationReference=reference,inputKey=request['inputKey'])
    finally:
        owner.close()


def remove_filesystem_identity(request, *, execute=False, cancelled=lambda: False, progress=lambda counts: None):
    """Approved host revision maintenance, never an implicit query-time repair."""
    return verify_native_installation(request, cancelled=cancelled, progress=progress,
        enforce_deadline=False, _execute_cleanup=execute)


def remove_source_classification_records(request, *, execute=False, cancelled=lambda: False, progress=lambda counts: None):
    """Remove retired classification records from one exact active publication.

    This offline migration is resumable and idempotent. Runtime publication
    readers do not interpret retired records; they require this owner to remove
    them before the current native contract validates the publication.
    """
    from .triplet_store.oxigraph_store import OxigraphStore
    from .triplet_store.publication_records import PublicationRecords, P

    if (not isinstance(request, dict) or set(request) != {'semanticStorePath', 'publicationReference'}
            or len(json.dumps(request).encode()) > 65536):
        raise ProcessingError('Retired-record cleanup requires the exact native publication')
    raw_path = request['semanticStorePath']
    reference = request['publicationReference']
    if (not isinstance(raw_path, str) or not Path(raw_path).is_absolute() or Path(raw_path).is_symlink()
            or not Path(raw_path).is_dir() or not isinstance(reference, dict)
            or set(reference) != {'project', 'generation', 'state', 'source_count', 'canonical_count', 'indexes'}
            or reference['state'] != 'ready'):
        raise ProcessingError('Retired-record cleanup requires a complete ready publication')
    prefix = 'urn:semantica:classification:'
    owner = OxigraphStore(Path(raw_path))
    updated_sources = planned_operations = removed_operations = removed_quads = 0
    try:
        publication = PublicationRecords(owner, reference['project'])
        if publication.active_status() != reference:
            raise ProcessingError('Retired-record cleanup publication is no longer active')

        graphs = [publication.facts, owner._oxigraph.NamedNode(publication.facts.value + ':classification-index')]
        graphs.extend(graph for graph in owner.store.named_graphs()
            if isinstance(graph, owner._oxigraph.NamedNode)
            and graph.value.startswith(publication.registry.value + ':generation:'))
        graphs = list(dict.fromkeys(graphs))

        operation_predicate = owner._oxigraph.NamedNode(P + 'operation')
        count_predicate = owner._oxigraph.NamedNode(P + 'operationCount')
        prefix_literal = str(owner._oxigraph.Literal(prefix))

        def check():
            if cancelled():
                raise ProcessingError('Retired-record cleanup cancelled')

        def source_page(graph, after):
            cursor = f'FILTER(STR(?source) > {owner._oxigraph.Literal(after)})' if after else ''
            return list(owner.store.query(f'''SELECT DISTINCT ?source WHERE {{ GRAPH {graph} {{
                ?source <{P}operation> ?operation .
                FILTER(STRSTARTS(STR(?operation), {prefix_literal})) }} {cursor} }}
                ORDER BY ?source LIMIT 128'''))

        # Update each source membership atomically with its exact operation count.
        for graph in graphs:
            after = ''
            while True:
                check()
                page = source_page(graph, after)
                if not page:
                    break
                for row in page:
                    check()
                    source = row['source']
                    count_rows = list(islice(owner.store.quads_for_pattern(source, count_predicate, None, graph), 2))
                    if len(count_rows) != 1 or not isinstance(count_rows[0].object, owner._oxigraph.Literal):
                        raise ProcessingError('Retired-record cleanup found an invalid source operation count')
                    raw_count = count_rows[0].object.value
                    if not raw_count.isdecimal():
                        raise ProcessingError('Retired-record cleanup found an invalid source operation count')
                    expected = int(raw_count)
                    counts = next(iter(owner.store.query(f'''SELECT (COUNT(?operation) AS ?allCount)
                        (SUM(IF(STRSTARTS(STR(?operation), {prefix_literal}), 1, 0)) AS ?retiredCount)
                        WHERE {{ GRAPH {graph} {{ {source} <{P}operation> ?operation }} }}''')))
                    actual = int(counts['allCount'].value)
                    retired = int(counts['retiredCount'].value)
                    if actual != expected or not 1 <= retired <= actual:
                        raise ProcessingError('Retired-record cleanup found an inconsistent operation plan')
                    planned_operations += retired
                    if execute:
                        next_count = str(actual - retired)
                        old_literal = str(count_rows[0].object)
                        new_literal = str(owner._oxigraph.Literal(next_count))
                        owner.store.update(f'''DELETE {{ GRAPH {graph} {{ {source} <{P}operationCount> {old_literal} .
                            {source} <{P}operation> ?operation }} }}
                            INSERT {{ GRAPH {graph} {{ {source} <{P}operationCount> {new_literal} }} }}
                            WHERE {{ GRAPH {graph} {{ {source} <{P}operationCount> {old_literal} .
                            {source} <{P}operation> ?operation .
                            FILTER(STRSTARTS(STR(?operation), {prefix_literal})) }} }}''')
                        owner.flush()
                        verified = next(iter(owner.store.query(f'''SELECT (COUNT(?operation) AS ?count) WHERE {{
                            GRAPH {graph} {{ {source} <{P}operation> ?operation }} }}''')))
                        if int(verified['count'].value) != actual - retired:
                            raise ProcessingError('Retired-record source count postcondition failed')
                        updated_sources += 1
                        removed_operations += retired
                    after = source.value
                progress(dict(phase='source-memberships', completed=updated_sources,
                    total=None, removedOperations=removed_operations))

        def remove_prefixed_nodes(graph, position):
            nonlocal removed_quads
            after = ''
            while True:
                check()
                if position == 'subject':
                    pattern = f'?node ?predicate ?object'
                else:
                    pattern = f'?subject ?predicate ?node'
                cursor = f'FILTER(STR(?node) > {owner._oxigraph.Literal(after)})' if after else ''
                rows = list(owner.store.query(f'''SELECT DISTINCT ?node WHERE {{ GRAPH {graph} {{ {pattern} .
                    FILTER(isIRI(?node) && STRSTARTS(STR(?node), {prefix_literal})) }} {cursor} }}
                    ORDER BY ?node LIMIT 128'''))
                if not rows:
                    break
                for row in rows:
                    check()
                    node = row['node']
                    quads = (owner.store.quads_for_pattern(node, None, None, graph) if position == 'subject'
                        else owner.store.quads_for_pattern(None, None, node, graph))
                    for quad in quads:
                        check()
                        owner.store.remove(quad)
                        removed_quads += 1
                    after = node.value
                owner.flush()
                progress(dict(phase=f'removing-classification-{position}-references',
                    completed=removed_quads, total=None, removedOperations=removed_operations))

        if execute:
            for graph in graphs:
                remove_prefixed_nodes(graph, 'subject')
                remove_prefixed_nodes(graph, 'object')

        remaining = 0
        for graph in graphs:
            for position in ('subject', 'object'):
                query = ('?node ?predicate ?object' if position == 'subject' else '?subject ?predicate ?node')
                if owner.store.query(f'''ASK {{ GRAPH {graph} {{ {query} .
                    FILTER(isIRI(?node) && STRSTARTS(STR(?node), {prefix_literal})) }} }}'''):
                    remaining += 1
        if execute and remaining:
            raise ProcessingError('Retired-record cleanup retained native records')
        with publication.verification_scope(reference):
            pass
        return dict(state='cleaned' if not remaining else 'pending', project=reference['project'],
            generation=reference['generation'], updatedSources=updated_sources,
            plannedOperations=planned_operations, removedOperations=removed_operations, removedQuads=removed_quads,
            remainingReferences=remaining, executed=execute)
    finally:
        owner.close()


def readmit_extraction_budget(request, *, execute=False, cancelled=lambda: False):
    """Offline selected-operation admission. No transport or credentials exist here."""
    return _maintain_selected_extraction(request, execute=execute, cancelled=cancelled)


def reconcile_extraction_windows(request, *, execute=False, cancelled=lambda: False):
    """Offline conversion to the current native fixed-window scheduler."""
    return _maintain_selected_extraction(request, execute=execute, cancelled=cancelled, fixed_windows=True)


def _maintain_selected_extraction(request, *, execute=False, cancelled=lambda: False, fixed_windows=False):
    from types import SimpleNamespace
    from .semantic_query_schema import DocumentReaderRequest
    from .semantic_document_reader import read_source_header
    from .semantic_source_artifact import _NativeSourceText, _NativeSourceLocations, _digest_file
    from .semantic_publication_builder import _model_request_budget
    from .semantic_extraction_recipe import extraction_recipe
    from .semantic_extract.schema import ExtractionSpecification
    from .triplet_store.oxigraph_store import OxigraphStore
    from .triplet_store.extraction_records import ExtractionRecords
    if (not isinstance(request, dict) or set(request) !=
            {'semanticStorePath', 'binding', 'formula', 'reader', 'generation', 'extractionSpec'}
            or type(request['formula']) is not bool):
        raise ProcessingError('Budget readmission requires exact selected input identities')
    path = Path(request['semanticStorePath'])
    if not path.is_absolute() or path.is_symlink() or not path.is_dir():
        raise ProcessingError('Budget readmission requires an installed native store')
    generation = request['generation']
    if (not isinstance(generation, dict) or set(generation) !=
            {'binding_id', 'model_id', 'context_window_tokens', 'max_output_tokens', 'extraction_window_chars'}
            or generation['extraction_window_chars'] != 4096):
        raise ProcessingError('Invalid budget readmission generation identity')
    relay = SimpleNamespace(**generation)
    capacity = _model_request_budget(relay)
    spec = ExtractionSpecification.model_validate(request['extractionSpec']) if request['extractionSpec'] is not None else None
    recipe = extraction_recipe(SimpleNamespace(recipe=SimpleNamespace(extraction_spec=spec), relays={'model': relay}))
    binding = request['binding']
    reader = DocumentReaderRequest.model_validate(request['reader'])
    if (binding.get('recipe') != recipe or binding.get('model') != relay.model_id
            or binding.get('source') != reader.source_id or binding.get('material') != reader.material_revision
            or binding.get('representation') != reader.representation_revision
            or binding.get('specification') != (spec.digest if spec else 'none')):
        raise ProcessingError('Budget readmission does not match the selected extraction recipe')
    for artifact in (reader.artifact, reader.reader_index):
        if _digest_file(Path(artifact.path)) != artifact.digest:
            raise ProcessingError('Budget readmission source artifact digest differs')
    header = read_source_header(reader)['header']
    if header['processingRevision'] != binding.get('parser'):
        raise ProcessingError('Budget readmission parser identity differs')
    owner = OxigraphStore(path)
    try:
        text = _NativeSourceText(reader, header['sourceCharCount'])
        if fixed_windows:
            from .semantic_publication_builder import _source_windows
            windows = _source_windows(SimpleNamespace(reader=reader, text=text))
            result = ExtractionRecords.reconcile_fixed_work_plan(owner, binding, request['formula'],
                windows, capacity, execute=execute, cancelled=cancelled)
        else:
            result = ExtractionRecords.readmit_work_plan(owner, binding, request['formula'],
                text, _NativeSourceLocations(reader), capacity, execute=execute, cancelled=cancelled)
        manifests = result.pop('manifest')
        return dict(**result, storePath=str(path),
            backupCount=sum('backupPath' in r for r in manifests),
            backupDirectory=str(path.parent/'extraction-ledger-backups') if execute and manifests else None)
    finally:
        owner.close()


def upgrade_extraction_ledger(request, *, execute=False, topology_only=False, cancelled=lambda: False):
    """Offline ledger contract operation, isolated from ordinary worker reads."""
    from .triplet_store.oxigraph_store import OxigraphStore
    from .triplet_store.extraction_records import ExtractionRecords, F
    if not isinstance(request, dict) or set(request) != {'semanticStorePath'}:
        raise ProcessingError('Extraction ledger maintenance requires the exact store path')
    path = Path(request['semanticStorePath'])
    if not path.is_absolute() or path.is_symlink() or not path.is_dir():
        raise ProcessingError('Extraction ledger maintenance requires an installed native store')
    owner = OxigraphStore(path)
    try:
        ox = owner._oxigraph
        graphs = []
        for graph in owner.store.named_graphs():
            if cancelled():
                raise ProcessingError('Extraction ledger upgrade cancelled')
            if isinstance(graph, ox.NamedNode) and graph.value.startswith('urn:semantica:project:') and graph.value.endswith(':extraction-index'):
                graphs.append(graph)
                if len(graphs) > 128:
                    raise ProcessingError('Extraction ledger maintenance exceeds graph budget')
        operation = (ExtractionRecords.repair_work_topologies if topology_only
            else ExtractionRecords.upgrade_work_plans)
        results = [operation(owner, None, _graph=g, cancelled=cancelled) for g in graphs]
        gaps = [gap for r in results for gap in r['gaps']]
        if execute and gaps:
            raise ProcessingError('Extraction ledger recovery gap: '+gaps[0]['reason'])
        if execute:
            results = [operation(owner, None, execute=True, _graph=graph,
                cancelled=cancelled) for graph in graphs]
            owner.flush()
            for graph in graphs:
                checked = operation(owner, None, _graph=graph, cancelled=cancelled)
                if checked['plans'] or checked['gaps']:
                    raise ProcessingError('Extraction ledger conversion postconditions failed')
        manifests = [item for result in results for item in result['manifest']]
        # Full identity-bound manifests are durable beside the store; keep the
        # control-plane acknowledgement bounded independently of plan count.
        detail = dict(repairs={key: sum(r['repairs'][key] for r in results)
            for key in ('depths', 'interruptedLeaves')},
            budgetGapCount=sum(r['budgetGapCount'] for r in results)) if topology_only else {}
        return dict(targetRevision=1, plans=sum(r['plans'] for r in results), gaps=gaps, **detail,
            backupCount=sum('backupPath' in item for item in manifests),
            backupDirectory=str(path.parent/'extraction-ledger-backups') if execute and manifests else None,
            executed=execute, storePath=str(path))
    finally:
        owner.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request-file', required=True)
    parser.add_argument('--index-source-projection',action='store_true',
        help='Explicit offline address indexing; never invoked during ordinary verification')
    parser.add_argument('--rebind-source-projection', action='store_true',
        help='Offline semantic rebind of a reviewed historical projection; dry-run unless --execute')
    parser.add_argument('--index-embedding-scope', action='store_true',
        help='Explicit offline upgrade of the accepted embedding range lookup index')
    parser.add_argument('--rebuild-keyword-index', action='store_true',
        help='Rebuild a stale derived keyword index from installed document readers')
    parser.add_argument('--rebuild-reader-index', action='store_true')
    parser.add_argument('--upgrade-saved-source', action='store_true')
    parser.add_argument('--remove-filesystem-identity', action='store_true',
        help='Offline removal of obsolete saved stat credentials; dry-run unless --execute')
    parser.add_argument('--remove-retired-classification-records', action='store_true',
        help='Offline removal of retired publication records; dry-run unless --execute')
    parser.add_argument('--upgrade-extraction-ledger', action='store_true')
    parser.add_argument('--readmit-extraction-budget', action='store_true')
    parser.add_argument('--reconcile-extraction-windows', action='store_true')
    parser.add_argument('--repair-extraction-topology', action='store_true',
        help='Offline topology repair independent of missing model budgets')
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if sum((args.index_source_projection, args.rebind_source_projection, args.index_embedding_scope,
            args.rebuild_keyword_index, args.rebuild_reader_index, args.upgrade_saved_source,
            args.remove_filesystem_identity, args.remove_retired_classification_records,
            args.upgrade_extraction_ledger, args.repair_extraction_topology,
            args.readmit_extraction_budget, args.reconcile_extraction_windows)) > 1:
        parser.error('Choose exactly one maintenance operation')
    with open(args.request_file, 'rb') as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ProcessingError('Native maintenance request exceeds 64KiB')
    request=json.loads(raw)
    if args.reconcile_extraction_windows:
        result = reconcile_extraction_windows(request, execute=args.execute)
    elif args.readmit_extraction_budget:
        result = readmit_extraction_budget(request, execute=args.execute)
    elif args.upgrade_extraction_ledger or args.repair_extraction_topology:
        result = upgrade_extraction_ledger(request, execute=args.execute,
            topology_only=args.repair_extraction_topology)
    elif args.remove_filesystem_identity:
        last_phase = None
        last_percentage = None
        last_emitted = 0.0

        def emit_progress(value):
            nonlocal last_phase, last_percentage, last_emitted
            total = value['total']
            percentage = value['completed'] * 100 // total if total else None
            now = time.monotonic()
            if (value['phase'] == last_phase and percentage == last_percentage
                    and now - last_emitted < 1):
                return
            last_phase, last_percentage, last_emitted = value['phase'], percentage, now
            print(json.dumps({'type': 'progress', **value}, separators=(',', ':')), flush=True)
        result = remove_filesystem_identity(request, execute=args.execute, progress=emit_progress)
        print(json.dumps({'type': 'result', **result}, separators=(',', ':')), flush=True)
        return
    elif args.remove_retired_classification_records:
        last_phase = None
        last_percentage = None
        last_emitted = 0.0

        def emit_progress(value):
            nonlocal last_phase, last_percentage, last_emitted
            total = value['total']
            percentage = value['completed'] * 100 // total if total else None
            now = time.monotonic()
            if (value['phase'] == last_phase and percentage == last_percentage
                    and now - last_emitted < 1):
                return
            last_phase, last_percentage, last_emitted = value['phase'], percentage, now
            print(json.dumps({'type': 'progress', **value}, separators=(',', ':')), flush=True)

        result = remove_source_classification_records(request, execute=args.execute, progress=emit_progress)
        print(json.dumps({'type': 'result', **result}, separators=(',', ':')), flush=True)
        return
    elif args.upgrade_saved_source:
        result = upgrade_saved_source(request)
    elif args.rebuild_reader_index:
        result = rebuild_reader_index(request)
    elif args.rebuild_keyword_index:
        result = rebuild_keyword_index(request)
    elif args.index_embedding_scope:
        from .vector_store.sqlite_vec_store import SQLiteVecStore
        from .triplet_store.oxigraph_store import OxigraphStore
        if set(request) != {'semanticStorePath', 'vectorStorePath'}:
            raise ProcessingError('Embedding index migration requires exact native store paths')
        owner = OxigraphStore(request['semanticStorePath'])
        try:
            result = SQLiteVecStore.migrate_embedding_scope_index(request['vectorStorePath'], execute=args.execute)
        finally:
            owner.close()
    else:
        result = (index_native_source_projection(request, rebind=args.rebind_source_projection, execute=args.execute)
            if args.index_source_projection or args.rebind_source_projection else verify_native_installation(request))
    sys.stdout.write(json.dumps(result, separators=(',', ':'))+'\n')


if __name__ == '__main__':
    main()
