"""CI process isolation must preserve complete test coverage and failure gates."""
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
RUNNER = runpy.run_path(str(ROOT / '.github/scripts/run_full_suite.py'))


def test_partition_covers_every_module_once():
    paths = [ROOT / path for scope in ('root', 'packages')
             for _, selected in RUNNER['groups'](ROOT, scope) for path in selected]
    observed = [item for path in paths for item in
                ([path] if path.is_file() else path.rglob('test_*.py'))]
    assert len(observed) == len(set(observed))
    assert set(observed) == set((ROOT / 'tests').rglob('test_*.py'))
    assert all(len(selected) <= RUNNER['ROOT_BATCH_SIZE']
               for _, selected in RUNNER['groups'](ROOT, 'root'))
    assert all(Path(selected[0]).suffix == '.py'
               for name, selected in RUNNER['groups'](ROOT, 'packages')
               if name.startswith('triplet_store/'))


def test_failed_process_does_not_hide_remaining_groups(tmp_path, monkeypatch):
    namespace = RUNNER['run'].__globals__
    monkeypatch.setitem(namespace, 'groups', lambda *_: [('one', ['tests/test_one.py']),
                                                       ('two', ['tests/test_two.py'])])
    monkeypatch.setitem(namespace, 'windows_deselections', lambda *_: ['tests/test_one.py::windows'])
    calls = []

    def execute(command, **kwargs):
        calls.append(command)
        assert kwargs == dict(cwd=tmp_path, check=False)
        return SimpleNamespace(returncode=1 if len(calls) == 1 else 0)

    monkeypatch.setattr(namespace['subprocess'], 'run', execute)
    assert RUNNER['run'](tmp_path, 'root') == 1
    assert len(calls) == 2
    for command in calls:
        assert '--deselect' in command
        for name in RUNNER['DEDICATED_INTEGRATIONS']:
            assert f'--ignore=tests/integrations/{name}' in command


@pytest.mark.parametrize('scope, count', [('root', 4), ('packages', 1)])
def test_shards_cover_all_groups_once(scope, count):
    expected = RUNNER['groups'](ROOT, scope)
    shards = [RUNNER['shard_groups'](expected, index, count) for index in range(count)]
    observed = [name for shard in shards for name, _ in shard]
    assert len(observed) == len(set(observed))
    assert set(observed) == {name for name, _ in expected}
    assert max(map(len, shards)) - min(map(len, shards)) <= 1


@pytest.mark.parametrize('index,count', [(-1, 4), (4, 4), (0, 0)])
def test_invalid_shard_is_rejected(index, count):
    with pytest.raises(ValueError, match='shard'):
        RUNNER['shard_groups']([], index, count)


def test_ci_matrix_runs_complete_shards_and_preserves_build_gate():
    workflow = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())
    jobs = workflow['jobs']
    validation = jobs['validation']
    matrix = validation['strategy']['matrix']['include']
    assert validation['strategy']['fail-fast'] is False
    for scope in ('root', 'packages'):
        selected = [item for item in matrix if item['scope'] == scope]
        counts = {item['shards'] for item in selected}
        assert len(counts) == 1
        count = counts.pop()
        assert sorted(item['shard'] for item in selected) == list(range(count))
    suite_step = next(step for step in validation['steps']
                      if step.get('name') == 'Run full-suite shard')
    assert suite_step['timeout-minutes'] == 20
    assert '--shard-index ${{ matrix.shard }}' in suite_step['run']
    assert '--shard-count ${{ matrix.shards }}' in suite_step['run']
    assert 'validation' in jobs['build']['needs']
    gate = jobs['build']['steps'][0]
    assert gate['env']['VALIDATION_RESULT'] == '${{ needs.validation.result }}'
    assert gate['run'] == 'test "$VALIDATION_RESULT" = success'
