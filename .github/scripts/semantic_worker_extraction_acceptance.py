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
    entities, relations, provider = extract_grounded_window(TEXT, model='model-1',
        provider_instance=Provider(), retries=0, native_store=store,
        accepted_cache=cache, extraction_binding=binding,
        native_ranges=[dict(nativeRef='#/document/text', start=0, end=len(TEXT), windowStart=0, windowEnd=len(TEXT))])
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
    return dict(scenarios=scenarios, isolated=True, externalModelCalls=0, topologyRecovery=topology)


if __name__ == '__main__':
    if sys.argv[1] == '--child':
        child(*sys.argv[2:])
    else:
        Path(sys.argv[1]).write_text(json.dumps(qualify()), encoding='utf-8')
