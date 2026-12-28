"""CI process isolation must preserve complete test coverage and failure gates."""
from pathlib import Path
import runpy
from types import SimpleNamespace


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
