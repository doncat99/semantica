from semantica.triplet_store.extraction_records import ExtractionRecords
"""Installed native extraction crash/recovery qualification; no external models."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

TEXT = 'Acme uses Engine.'


def child(root, fault='none', fault_stage='entities', source='source-1', recipe='recipe-1'):
    from semantica.semantic_extract.cache import ExtractionCache, SqliteCacheBackend
    from semantica.semantic_extract.grounded_window import extract_grounded_window
    from semantica.semantic_extract.providers import BaseProvider
    from semantica.triplet_store.oxigraph_store import OxigraphStore
    from semantica.utils.exceptions import ProcessingError

    root = Path(root)
    binding = dict(project='project-1', source=source, material='material-1',
        representation='representation-1', recipe=recipe, model='model-1',
        specification='specification-1', parser='parser-1', grounding='sha256:' + '3' * 64,
        window_start=0, window_end=len(TEXT))
    cache = ExtractionCache(backend=SqliteCacheBackend(str(root/'accepted.sqlite')))
    store = OxigraphStore(root/'facts')

    class Provider(BaseProvider):
        def __init__(self):
            super().__init__(model='model-1')
            self.receipts, self.rejections = [], []

        def generate(self, prompt, **kwargs):
            stage = kwargs['extraction_stage']
            if fault == 'relation-truncated' and stage == 'relations':
                from semantica.semantic_artifact_errors import ModelOutputError
                raise ModelOutputError('injected truncated relation output', code='MODEL_OUTPUT_TRUNCATED')
            with (root/'calls.jsonl').open('a') as stream:
                stream.write(json.dumps([source, recipe, stage])+'\n')
                stream.flush()
                os.fsync(stream.fileno())
            if fault == 'fixed-interrupt' and stage == 'relations':
                from semantica.semantic_artifact_errors import ModelOutputError
                raise ModelOutputError('injected relation truncation', code='MODEL_OUTPUT_TRUNCATED')
            if fault == 'fixed-reuse':
                raise AssertionError('completed fixed windows repeated a model call')
            self.receipts.append(dict(id=f'receipt:{source}:{recipe}:{stage}', provider='fixture',
                model='model-1', operation='structured_extraction', metadata={'extraction_stage':stage},
                input_digest='sha256:'+'1'*64, output_digest='sha256:'+'2'*64))
            if stage == 'entities':
                if recipe == 'empty':
                    return json.dumps({'entities': []})
                return json.dumps({'entities': [dict(text=name, label='ORG', occurrence=0,
                    confidence=.9, attributes={}) for name in ('Acme', 'Engine')]})
            return json.dumps({'relations': [dict(subject_id='mention:0',
                predicate='uses', object_id='mention:1', evidence=TEXT, supporting_refs=[],
                evidence_occurrence=0, confidence=.9, qualifiers={'polarity':'positive'})]})

    original_accept = cache.accept
    def accept(namespace, *args, **kwargs):
        value = original_accept(namespace, *args, **kwargs)
        if fault == 'after-accept' and namespace == fault_stage:
            os._exit(73)
        return value
    cache.accept = accept
    original_adopt = store.adopt_extraction
    def adopt(bound, stage, *args, **kwargs):
        value = original_adopt(bound, stage, *args, **kwargs)
        if fault == 'after-adopt' and stage == fault_stage:
            os._exit(73)
        return value
    store.adopt_extraction = adopt
    original_flush = store.flush
    def flush():
        if fault == 'flush':
            raise ProcessingError('injected native flush failure')
        return original_flush()
    store.flush = flush
    original_release = cache.release_accepted
    def release(namespace, *args, **kwargs):
        if fault == 'release' and namespace == fault_stage:
            raise ProcessingError('injected accepted release failure')
        return original_release(namespace, *args, **kwargs)
    cache.release_accepted = release
    if fault.startswith('fixed-'):
        from types import SimpleNamespace
        from semantica import semantic_publication_builder as builder
        from semantica.semantic_extract.methods import _llm_text_chunks, _extract_entities_chunked
        body = TEXT.ljust(4096) + TEXT
        items = [(c.start_index, c.end_index, c.text) for c in _llm_text_chunks(body, 4096)]
        relay = SimpleNamespace(model_id='model-1', context_window_tokens=16384, max_output_tokens=4096,
            extraction_window_chars=4096)
        builder._project_model_provider = lambda _: Provider()
        builder._window_grounding_context = lambda *_: []
        tokens = [
            (builder._native_build, builder._native_build.set((None, store, cache))),
            (builder._native_source_binding, builder._native_source_binding.set({
                k:v for k,v in binding.items() if k not in {'grounding', 'window_start', 'window_end'}})),
            (builder._native_source_ranges, builder._native_source_ranges.set(
                builder._native_grounding_ranges(dict(format='text', text=body), body))),
        ]
        try:
            values = _extract_entities_chunked('', 'fixture', relay.model_id, False, 4096,
                max_workers=1, chunks=items, chunk_runner=lambda item:
                    builder._extract_window(body, relay, None, [], item))
            result, receipts = builder._assemble_grounded_windows(items, values)
            assert len(result['entities']) == 4 and len(result['relations']) == 2
            assert all(body[e['_start']:e['_end']] == e['name'] for e in result['entities'])
            assert len(receipts) == 4
            if fault == 'fixed-reuse':
                assert all(value[2] for value in values)
        finally:
            for variable, token in reversed(tokens):
                variable.reset(token)
            store.close()
        print('fixed windows completed', flush=True)
        return
    entities, relations, provider = extract_grounded_window(TEXT, model='model-1',
        provider_instance=Provider(), retries=0, stage_runner=ExtractionRecords.stage_runner(
            store, cache, binding, model='model-1', text=TEXT,
            native_ranges=[dict(nativeRef='#/document/text', start=0, end=len(TEXT), windowStart=0, windowEnd=len(TEXT))]))
    if recipe == 'empty':
        assert entities == relations == []
    else:
        assert [item.text for item in entities] == ['Acme', 'Engine']
        assert len(relations) == 1 and relations[0].predicate == 'uses'
        assert relations[0].context == TEXT
    assert store.extraction_receipt(binding, 'entities') is not None
    if recipe != 'empty':
        assert store.extraction_receipt(binding, 'relations') is not None
    with sqlite3.connect(root/'accepted.sqlite') as db:
        assert db.execute('SELECT count(*) FROM cache WHERE accepted_digest IS NOT NULL').fetchone()[0] == 0
    print('completed', flush=True)



def qualify_topology(directory):
    from semantica.triplet_store.oxigraph_store import OxigraphStore
    from semantica.triplet_store.extraction_records import ExtractionRecords, F
    root = Path(directory)/'historical-topology'
    root.mkdir()
    path = root/'facts'
    parent = dict(id='sha256:'+'a'*64, start=0, end=24,
        contextDigest='sha256:'+'b'*64, status='expanded', attempts=2, depth=0)
    paid = dict(parent, id='sha256:'+'c'*64, parentId=parent['id'], end=12,
        status='succeeded', grounding='sha256:'+'d'*64)
    leaf = dict(parent, id='sha256:'+'e'*64, parentId=parent['id'], start=12)
    original = json.dumps(dict(units=[paid, leaf, parent]))
    owner = OxigraphStore(path)
    try:
        ox = owner._oxigraph
        graph = ExtractionRecords._plan_graph(owner, 'topology-acceptance')
        node = ox.NamedNode('urn:topology-acceptance:plan')
        predicate = ox.NamedNode(F+'workPlan')
        owner.store.add(ox.Quad(node, predicate, ox.Literal(original), graph))
        receipt = ox.Quad(ox.NamedNode('urn:topology-acceptance:paid'),
            ox.NamedNode(F+'receipt'), ox.Literal('retained'), graph)
        owner.store.add(receipt)
        owner.flush()
        before = set(owner.store)
    finally:
        owner.close()
    request = root/'request.json'
    request.write_text(json.dumps(dict(semanticStorePath=str(path))))
    def run(execute=False):
        result = subprocess.run([sys.executable, '-I', '-B', '-m', 'semantica.native_maintenance',
            '--repair-extraction-topology', '--request-file', str(request),
            *(['--execute'] if execute else [])], text=True, capture_output=True, timeout=30, check=True)
        return json.loads(result.stdout)
    dry = run()
    assert dry['plans'] == 1 and dry['gaps'] == [] and dry['budgetGapCount'] == 6, dry
    owner = OxigraphStore(path)
    try:
        assert set(owner.store) == before
    finally:
        owner.close()
    repaired = run(True)
    assert repaired['repairs'] == dict(depths=2, interruptedLeaves=1), repaired
    assert repaired['backupCount'] == 1 and repaired['budgetGapCount'] == 6, repaired
    backups = list((root/'extraction-ledger-backups').glob('*.json'))
    assert len(backups) == 1 and json.loads(backups[0].read_text())['original'] == original
    repeated = run(True)
    assert repeated['plans'] == 0 and repeated['gaps'] == [] and repeated['budgetGapCount'] == 6, repeated
    owner = OxigraphStore(path)
    try:
        assert receipt in set(owner.store)
        actual = json.loads(next(owner.store.quads_for_pattern(node, predicate, None, graph)).object.value)
        assert actual == dict(units=[dict(paid, depth=1), dict(leaf, depth=1, status='interrupted'), parent])
    finally:
        owner.close()
    return dict(repairedDepths=2, interruptedLeaves=1, deferredBudgetGaps=6,
        verifiedBackup=True, paidResultPreserved=True, separateProcessIdempotency=True,
        externalModelCalls=0)


def qualify_budget_readmission(directory):
    from types import SimpleNamespace
    from semantica.semantic_artifact_schema import ParseSourceRequest, ParsedSourceRef, stable_digest
    from semantica.semantic_source_artifact import parse_source_artifact, _source_reader_request, _NativeSourceLocations
    from semantica.source import source_content_revision
    from semantica.semantic_extraction_recipe import extraction_recipe
    from semantica.semantic_publication_builder import _window_grounding_context, _extraction_work_unit_id
    from semantica.triplet_store.extraction_records import ExtractionRecords, F
    from semantica.triplet_store.oxigraph_store import OxigraphStore
    root = Path(directory)/'budget-readmission'
    root.mkdir()
    source = root/'source.txt'
    source.write_text(TEXT, encoding='utf-8')
    parsed_request = ParseSourceRequest.model_validate(dict(source=dict(sourceId='source',
        filePath=str(source), materialRevision=source_content_revision(source),
        name='source.txt', mimeType='text/plain'), outputDir=str(root/'parsed'),
        forceOcr=False, documentProcessing={'mode':'local'}))
    parsed = parse_source_artifact(parsed_request)
    ref = ParsedSourceRef.model_validate({k:parsed[k] for k in ('sourceId', 'artifactPath',
        'artifactDigest', 'representationRevision', 'readerIndexPath', 'readerIndexDigest')})
    reader = _source_reader_request(parsed_request.source, ref)
    generation = dict(binding_id='fixture', model_id='fixture', context_window_tokens=16384, max_output_tokens=4096,
        extraction_window_chars=4096)
    recipe = extraction_recipe(SimpleNamespace(recipe=SimpleNamespace(extraction_spec=None),
        relays={'model':SimpleNamespace(**generation)}))
    binding = dict(project='project', source='source', material=parsed_request.source.material_revision,
        representation=ref.representation_revision, parser=parsed['processingRevision'],
        model='fixture', recipe=recipe, specification='none')
    context = list(_window_grounding_context(_NativeSourceLocations(reader), 0, len(TEXT)))
    def unit(digest, **values):
        return dict(id=_extraction_work_unit_id(binding, 0, len(TEXT), digest),
            start=0, end=len(TEXT), contextDigest=digest, status='queued', attempts=0, depth=0, **values)
    parent = unit(stable_digest(dict(start=0, end=len(TEXT))))
    leaf = unit(stable_digest(context), parentId=parent['id'], sequence=0)
    leaf['depth'] = 1
    owner = OxigraphStore(root/'facts')
    try:
        ox = owner._oxigraph
        graph = ExtractionRecords._plan_graph(owner, 'project')
        node = ExtractionRecords._work_plan_node(owner, binding, False)
        original = json.dumps(dict(units=[parent]))
        owner.store.add(ox.Quad(node, ox.NamedNode(F+'workPlan'), ox.Literal(original), graph))
        paid = ox.Quad(ox.NamedNode('urn:budget:paid'), ox.NamedNode(F+'receipt'), ox.Literal('preserved'), graph)
        owner.store.add(paid)
        owner.flush()
        before = set(owner.store)
    finally:
        owner.close()
    request = root/'request.json'
    request.write_text(json.dumps(dict(semanticStorePath=str(root/'facts'), binding=binding,
        formula=False, reader=reader.model_dump(mode='json', by_alias=True), generation=generation, extractionSpec=None)))
    def run(execute=False, operation='--readmit-extraction-budget'):
        response = subprocess.run([sys.executable, '-I', '-B', '-m', 'semantica.native_maintenance',
            operation, '--request-file', str(request),
            *(['--execute'] if execute else [])], capture_output=True, text=True, timeout=60)
        assert response.returncode == 0, response.stderr
        return json.loads(response.stdout)
    assert run()['plans'] == 1
    owner = OxigraphStore(root/'facts')
    try:
        assert set(owner.store) == before
    finally:
        owner.close()
    executed = run(True)
    assert executed['plans'] == 1 and executed['backupCount'] == 1 and not executed['gaps'], executed
    assert run(True)['plans'] == 0
    owner = OxigraphStore(root/'facts')
    try:
        assert paid in set(owner.store)
        units = ExtractionRecords.work_plan(owner, binding, False)['units']
        assert all(u.get('requestBudget') for u in units)
        # Historical dynamic scheduling is handled only by explicit fixed-plan
        # reconciliation; budget readmission must not replay the old algorithm.
        ExtractionRecords.work_plan(owner, binding, False, dict(units=[*units, leaf]),
            expected=dict(units=units))
    finally:
        owner.close()
    assert any(g['reason'] == 'NON_FIXED_WORK_PLAN_REQUIRES_RECONCILIATION' for g in run()['gaps'])
    fixed = '--reconcile-extraction-windows'
    assert run(operation=fixed)['plans'] == 1
    reconciled = run(True, operation=fixed)
    assert reconciled['plans'] == reconciled['backupCount'] == 1 and not reconciled['gaps'], reconciled
    assert run(True, operation=fixed)['plans'] == 0
    owner = OxigraphStore(root/'facts')
    try:
        assert paid in set(owner.store)
        units = ExtractionRecords.work_plan(owner, binding, False)['units']
        assert units and all(u['depth'] == 0 and not u.get('parentId') and
            u['end']-u['start'] <= 4096 and u.get('requestBudget') for u in units)
    finally:
        owner.close()
    return dict(separateProcessIdempotency=True, verifiedBackup=True, receiptsPreserved=True,
        fixedWindowReconciliation=True, externalModelCalls=0)


def qualify_fixed_windows(directory):
    root = Path(directory)/'fixed-windows'
    root.mkdir()
    for phase in ('fixed-interrupt', 'fixed-resume', 'fixed-reuse'):
        response = subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).resolve()),
            '--child', str(root), phase], capture_output=True, text=True, timeout=60)
        if phase == 'fixed-interrupt':
            assert response.returncode != 0 and 'injected relation truncation' in response.stderr, response.stderr
        else:
            assert response.returncode == 0, response.stderr
    calls = [json.loads(line)[2] for line in (root/'calls.jsonl').read_text().splitlines()]
    assert calls == ['entities', 'relations', 'relations', 'relations', 'entities', 'relations'], calls
    return dict(windows=2, maxCharacters=4096, separateProcessRecovery=True,
        completedEntitiesReused=True, completedWindowsReused=True, dynamicSplits=0, externalModelCalls=0)


def qualify():
    scenarios = []
    with tempfile.TemporaryDirectory(prefix='semantica-extraction-acceptance-') as directory:
        for stage in ('entities', 'relations'):
            for fault in ('after-accept', 'after-adopt'):
                root = Path(directory)/f'{stage}-{fault}'
                root.mkdir()
                def run(selected):
                    return subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).resolve()),
                        '--child', str(root), selected, stage], capture_output=True, text=True, timeout=60)
                interrupted = run(fault)
                assert interrupted.returncode == 73, interrupted.stderr
                resumed = run('none')
                assert resumed.returncode == 0, resumed.stderr
                repeated = run('none')
                assert repeated.returncode == 0, repeated.stderr
                calls = [json.loads(line) for line in (root/'calls.jsonl').read_text().splitlines()]
                assert calls == [['source-1', 'recipe-1', 'entities'], ['source-1', 'recipe-1', 'relations']], calls
                scenarios.append(dict(stage=stage, fault=fault, calls=len(calls), restartReused=True))
        topology = qualify_topology(directory)
        budgets = qualify_budget_readmission(directory)
        fixed = qualify_fixed_windows(directory)
    return dict(scenarios=scenarios, isolated=True, externalModelCalls=0, topologyRecovery=topology,
        budgetReadmission=budgets, fixedWindows=fixed)


if __name__ == '__main__':
    if sys.argv[1] == '--child':
        child(*sys.argv[2:])
    else:
        Path(sys.argv[1]).write_text(json.dumps(qualify()), encoding='utf-8')
