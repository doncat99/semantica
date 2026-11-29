"""The macOS release must audit real wheel contents, not the wheel directory."""
import importlib.util
from pathlib import Path
import zipfile

import pytest

SCRIPT = Path(__file__).parents[1] / '.github/scripts/build_macos_native_deps.py'
spec = importlib.util.spec_from_file_location('macos_native_deps', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_wheel_audit_rejects_forbidden_binary_inside_archive(tmp_path):
    wheel = tmp_path / 'numpy-2.5.3-cp312-cp312-macosx_11_0_arm64.whl'
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.writestr('numpy/_core/runtime.so', b'\0_caxpy_\0')
    with pytest.raises(ValueError, match='_caxpy'):
        module.audit_wheels(tmp_path)


def test_wheel_audit_rejects_empty_wheelhouse(tmp_path):
    with pytest.raises(ValueError, match='no wheels'):
        module.audit_wheels(tmp_path)


def test_build_requirements_come_from_pinned_source(tmp_path, monkeypatch):
    (tmp_path / 'pyproject.toml').write_text('[build-system]\nrequires=["setuptools>=70.1,<82", "cmake>=3.27", "ninja"]\n')
    calls = []
    monkeypatch.setattr(module, 'run', lambda args, **kwargs: calls.append(args))
    module.install_build_requirements(Path('/build/bin/python'), tmp_path, {})
    assert calls == [['/build/bin/python', '-m', 'pip', 'install', 'setuptools>=70.1,<82', 'cmake>=3.27', 'ninja']]
