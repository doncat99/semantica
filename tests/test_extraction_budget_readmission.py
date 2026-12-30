"""Offline evidence proof and preservation at the native ledger owner."""
import json
from contextlib import closing
from copy import deepcopy
from types import SimpleNamespace

import pytest

from semantica import semantic_publication_builder as pipeline
from semantica.triplet_store.extraction_records import ExtractionRecords, F
from semantica.triplet_store.oxigraph_store import OxigraphStore
from semantica.utils.exceptions import ProcessingError


def fixture(monkeypatch):
    text = 'report'
    records = [dict(ref=str(i), quote='x'*100) for i in range(4)]
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *a: records)
    binding = dict(project='project', source='source', material='material',
        representation='representation', recipe='recipe', model='model', specification='none', parser='parser')
    digest = pipeline.stable_digest
    identity = lambda value: pipeline._extraction_work_unit_id(binding, 0, len(text), value)
    def unit(context, **values):
        value = digest(context)
        return dict(id=identity(value), start=0, end=len(text), contextDigest=value,
            status='queued', attempts=0, depth=0, **values)
    root = unit(dict(start=0, end=len(text)))
    parent = unit(records, parentId=root['id'], sequence=0, contextBudget=1000)
    parent['depth'] = 1
    parent['status'] = 'expanded'
    budget = pipeline._context_size(dict(text=text, structure=records[:2]))
    wrong = unit(records[1], parentId=parent['id'], sequence=0, contextBudget=budget)
    wrong['depth'] = 2
    actual = unit(records[:2], parentId=root['id'], sequence=1)
    actual.update(attempts=1, depth=1)
    paid = unit(records[2:], parentId=parent['id'], sequence=1, contextBudget=budget, grounding='sha256:'+'f'*64)
    paid.update(status='succeeded', depth=2, attempts=2)
    return text, binding, [root, parent, wrong, actual, paid]


def test_readmission_replays_wrong_record_registration_preserving_actual_paid_work(tmp_path, monkeypatch):
    text, binding, units = fixture(monkeypatch)
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=10000, max_output_tokens=1000))
    before = deepcopy(units)
    recovered, repairs, gaps = ExtractionRecords._readmit_work_units(units, binding, text, [], budget)
    assert gaps == [] and repairs
    assert units == before
    assert len(recovered) == len(units)-1
    assert len({u['id'] for u in recovered}) == len(recovered)
    actual = next(u for u in recovered if u['id'] == units[3]['id'])
    assert actual['attempts'] == 1 and actual['parentId'] == units[1]['id']
    paid = next(u for u in recovered if u['id'] == units[-1]['id'])
    assert paid == units[-1]
    again, repairs, gaps = ExtractionRecords._readmit_work_units(recovered, binding, text, [], budget)
    assert again == recovered and not repairs and not gaps


def test_readmission_backup_failure_and_reentry_do_not_touch_receipts(tmp_path, monkeypatch):
    text, binding, units = fixture(monkeypatch)
    # Historical append order differs from the indexed reader's canonical order.
    units.reverse()
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=10000, max_output_tokens=1000))
    with closing(OxigraphStore(tmp_path/'store')) as owner:
        ox = owner._oxigraph
        node = ExtractionRecords._work_plan_node(owner, binding, False)
        graph = ExtractionRecords._plan_graph(owner, binding['project'])
        literal = ox.Literal(json.dumps(dict(units=units)))
        owner.store.add(ox.Quad(node, ox.NamedNode(F+'workPlan'), literal, graph))
        receipt = ox.Quad(ox.NamedNode('urn:paid'), ox.NamedNode(F+'receipt'), ox.Literal('keep'), graph)
        owner.store.add(receipt)
        before = set(owner.store)
        dry = ExtractionRecords.readmit_work_plan(owner, binding, False, text, [], budget)
        assert not dry['gaps'] and dry['plans'] == 1 and set(owner.store) == before
        backup = ExtractionRecords._backup_work_plan
        with monkeypatch.context() as patch:
            def interrupt(*args):
                backup(*args)
                raise RuntimeError('after verified backup')
            patch.setattr(ExtractionRecords, '_backup_work_plan', interrupt)
            with pytest.raises(RuntimeError, match='verified backup'):
                ExtractionRecords.readmit_work_plan(owner, binding, False, text, [], budget, execute=True)
        assert set(owner.store) == before
        result = ExtractionRecords.readmit_work_plan(owner, binding, False, text, [], budget, execute=True)
        assert result['plans'] == 1 and result['manifest'][0]['backupPath']
        assert receipt in set(owner.store)
        assert ExtractionRecords.readmit_work_plan(owner, binding, False, text, [], budget, execute=True)['plans'] == 0


def test_readmission_unknown_digest_keeps_original_ledger(tmp_path, monkeypatch):
    text, binding, units = fixture(monkeypatch)
    units[2]['contextDigest'] = 'sha256:'+'a'*64
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=10000, max_output_tokens=1000))
    original = deepcopy(units)
    _, _, gaps = ExtractionRecords._readmit_work_units(units, binding, text, [], budget)
    assert gaps and units == original


def test_readmitted_split_plan_requires_explicit_reconciliation_without_calls(tmp_path, monkeypatch):
    from tests.artifact_helpers import native_extraction_owner
    text, binding, units = fixture(monkeypatch)
    relay = SimpleNamespace(model_id='model', context_window_tokens=10000, max_output_tokens=1000)
    budget = pipeline._model_request_budget(relay)
    recovered, _, gaps = ExtractionRecords._readmit_work_units(units, binding, text, [], budget)
    assert not gaps
    calls = []
    def extract(_text, _relay, _spec, item, context, _formula, **kwargs):
        calls.append(pipeline.stable_digest(context))
        return dict(native_binding={**binding, 'window_start':item[0], 'window_end':item[1],
            'grounding':pipeline.stable_digest(context)}, native_ranges=[]), [], False
    def completion(_owner, selected, _formula, groundings=None):
        return None if groundings is None else [{**selected, 'grounding':g} for g in groundings]
    monkeypatch.setattr(pipeline, '_extract_window_context', extract)
    monkeypatch.setattr(ExtractionRecords, 'window_completion', staticmethod(completion))
    with native_extraction_owner(tmp_path/'execution', text=text) as owner:
        token = pipeline._native_source_binding.set({k:v for k,v in binding.items() if k != 'model'})
        try:
            ExtractionRecords.work_plan(owner, binding, False, dict(units=recovered))
            with pytest.raises(pipeline.SemanticArtifactError) as failure:
                pipeline._extract_window(text, relay, None, [], (0, len(text), text))
            assert failure.value.code == 'EXTRACTION_WORK_PLAN_UNRESOLVABLE'
            assert failure.value.diagnostic['reason'] == 'NON_FIXED_WORK_PLAN'
            assert calls == []
            after = ExtractionRecords.work_plan(owner, binding, False)['units']
            assert after == recovered
            assert next(u for u in after if u['id'] == units[-1]['id']) == next(u for u in recovered if u['id'] == units[-1]['id'])
        finally:
            pipeline._native_source_binding.reset(token)
