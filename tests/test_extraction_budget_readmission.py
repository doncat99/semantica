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




def test_readmission_backup_failure_and_reentry_do_not_touch_receipts(tmp_path, monkeypatch):
    text, binding, units = fixture(monkeypatch)
    units = [units[0]]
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






def test_fixed_reconciliation_is_offline_atomic_and_retains_completed_windows(tmp_path, monkeypatch):
    from semantica.semantic_source_artifact import _NativeSourceWindows
    text, binding, units = fixture(monkeypatch)
    # The first original window is already accepted; all its scheduling records
    # and native receipts must survive. The second window has an unfinished tree.
    units[0]['status'] = 'succeeded'
    units[1]['status'] = 'succeeded'
    units[2]['status'] = 'succeeded'
    units[3]['status'] = 'succeeded'
    pending = dict(id='sha256:'+'9'*64, start=len(text), end=9000,
        contextDigest='sha256:'+'8'*64, status='expanded', attempts=0, depth=0)
    units.append(pending)
    text += 'x'*(9000-len(text))
    windows = _NativeSourceWindows(text, [(0, 6), (6, 9000)])
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=16000, max_output_tokens=4000))
    monkeypatch.setattr(ExtractionRecords, 'window_completion', staticmethod(
        lambda _o,b,_f: ['accepted'] if (b['window_start'],b['window_end']) == (0,6) else None))
    with closing(OxigraphStore(tmp_path/'store')) as owner:
        ExtractionRecords.work_plan(owner, binding, False, dict(units=units))
        before = set(owner.store)
        def reconcile(**kwargs):
            return ExtractionRecords.reconcile_fixed_work_plan(owner, binding, False, windows, budget, **kwargs)
        dry = reconcile()
        assert dry['plans'] == 1 and not dry['gaps'] and set(owner.store) == before
        with monkeypatch.context() as patch:
            patch.setattr(ExtractionRecords, '_backup_work_plan', staticmethod(
                lambda *args: (_ for _ in ()).throw(RuntimeError('backup failed'))))
            with pytest.raises(RuntimeError, match='backup failed'):
                reconcile(execute=True)
        assert set(owner.store) == before
        result = reconcile(execute=True)
        assert result['manifest'][0]['backupPath']
        after = ExtractionRecords.work_plan(owner, binding, False)['units']
        for paid in units[:-1]:
            assert paid in after
        queued = [u for u in after if u['status'] != 'succeeded']
        assert [(u['start'],u['end']) for u in queued] == [(6,4102),(4102,8198),(8198,9000)]
        assert all(u['depth'] == 0 and not u.get('parentId') and u['requestBudget'] == budget for u in queued)
        assert reconcile(execute=True)['plans'] == 0
        completed = deepcopy(queued[0])
        completed['status'] = 'succeeded'
        ExtractionRecords.work_plan(owner, binding, False, dict(units=[completed]), expected=dict(units=after))
        monkeypatch.setattr(ExtractionRecords, 'window_completion', staticmethod(
            lambda _o,b,_f: ['accepted'] if (b['window_start'],b['window_end']) in {(0,6),(6,4102)} else None))
        assert reconcile(execute=True)['plans'] == 0


def test_fixed_reconciliation_refuses_to_repeat_partial_paid_batches(tmp_path, monkeypatch):
    from semantica.semantic_source_artifact import _NativeSourceWindows
    text, binding, units = fixture(monkeypatch)
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=16000, max_output_tokens=4000))
    with closing(OxigraphStore(tmp_path/'store')) as owner:
        ExtractionRecords.work_plan(owner, binding, False, dict(units=units))
        before = set(owner.store)
        windows = _NativeSourceWindows(text, [(0,len(text))])
        result = ExtractionRecords.reconcile_fixed_work_plan(owner, binding, False, windows, budget)
        assert result['gaps'][0]['reason'] == 'PARTIAL_ACCEPTED_WINDOW'
        with pytest.raises(ProcessingError, match='PARTIAL_ACCEPTED_WINDOW'):
            ExtractionRecords.reconcile_fixed_work_plan(owner, binding, False, windows, budget, execute=True)
        assert set(owner.store) == before


def test_fixed_readmission_is_explicit_idempotent_and_preserves_paid_work(monkeypatch):
    text, binding, units = fixture(monkeypatch)
    selected = [units[0], units[-1]]
    before = deepcopy(selected)
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=10000, max_output_tokens=1000))
    recovered, repairs, gaps = ExtractionRecords._readmit_work_units(selected, binding, text, [], budget)
    assert repairs and not gaps and selected == before
    assert recovered[-1] == before[-1]
    assert recovered[0]['id'] == before[0]['id']
    assert recovered[0]['requestBudget'] == budget
    assert ExtractionRecords._readmit_work_units(recovered, binding, text, [], budget) == (recovered, [], [])
    changed = dict(budget, inputTokenBudget=budget['inputTokenBudget']-1)
    after, repairs, gaps = ExtractionRecords._readmit_work_units(recovered, binding, text, [], changed)
    assert after == recovered and not repairs
    assert gaps == [dict(workUnitId=recovered[0]['id'], reason='INCONSISTENT_REQUEST_BUDGET')]


def test_dynamic_readmission_requires_reconciliation_without_reading_evidence(tmp_path, monkeypatch):
    text, binding, units = fixture(monkeypatch)
    monkeypatch.setattr(pipeline, '_window_grounding_context', lambda *_: pytest.fail('no historical execution replay'))
    budget = pipeline._model_request_budget(SimpleNamespace(context_window_tokens=10000, max_output_tokens=1000))
    with closing(OxigraphStore(tmp_path/'store')) as owner:
        ExtractionRecords.work_plan(owner, binding, False, dict(units=units))
        before = set(owner.store)
        dry = ExtractionRecords.readmit_work_plan(owner, binding, False, text, [], budget)
        assert any(g['reason'] == 'NON_FIXED_WORK_PLAN_REQUIRES_RECONCILIATION' for g in dry['gaps'])
        with pytest.raises(ProcessingError, match='NON_FIXED_WORK_PLAN_REQUIRES_RECONCILIATION'):
            ExtractionRecords.readmit_work_plan(owner, binding, False, text, [], budget, execute=True)
        assert set(owner.store) == before
