"""The macOS release must audit real wheel contents, not the wheel directory."""
import importlib.util
from pathlib import Path
import zipfile
import shutil
import subprocess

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





def test_wheel_audit_finishes_inventory_after_a_failure(tmp_path):
    for package in ('scipy', 'torch'):
        with zipfile.ZipFile(tmp_path / f'{package}-1.0.whl', 'w') as archive:
            archive.writestr(f'{package}/runtime.so', b'\0_caxpy_\0')
    with pytest.raises(ValueError, match='_caxpy'):
        module.audit_wheels(tmp_path)
    assert len(list(tmp_path.glob('*-audit.json'))) == 2




def test_native_builds_use_maintained_forks_with_exact_revisions():
    import re
    assert set(module.SOURCES) == {'torch', 'opencv_python_headless'}
    for url, branch, revision in module.SOURCES.values():
        assert url.startswith('https://github.com/doncat99/')
        assert branch == 'codex/semantica-macos-runtime'
        assert re.fullmatch('[0-9a-f]{40}', revision)


def test_source_clone_rejects_moved_branch_before_submodules(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(module, 'run', lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(module.subprocess, 'check_output', lambda *args, **kwargs: 'wrong-revision\n')
    with pytest.raises(ValueError, match='torch source revision mismatch'):
        module.clone_source('torch', tmp_path)
    assert len(calls) == 1
    assert calls[0][:2] == ['git', 'clone']


def test_source_clone_uses_exact_fork_without_rewriting_sources(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(module, 'run', lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(module.subprocess, 'check_output', lambda *args, **kwargs: module.SOURCES['torch'][2])
    assert module.clone_source('torch', tmp_path) == tmp_path / 'torch'
    assert calls[-1] == ['git', 'submodule', 'update', '--init', '--recursive', '--depth', '1']


def test_macos_torch_retains_mps_and_public_accelerate():
    env = module.torch_build_env({})
    assert env['USE_MPS'] == '1'
    assert env['BLAS'] == 'vecLib'
    assert 'CMAKE_DISABLE_FIND_PACKAGE_BLAS' not in env
    assert 'CMAKE_DISABLE_FIND_PACKAGE_LAPACK' not in env


def test_official_wheels_are_pinned_and_scipy_uses_the_openblas_distribution():
    assert set(module.OFFICIAL_WHEELS) == {'numpy', 'scipy', 'torchvision'}
    assert 'macosx_12_0' in module.OFFICIAL_WHEELS['scipy'][0]
    for url, digest in module.OFFICIAL_WHEELS.values():
        assert url.startswith('https://files.pythonhosted.org/')
        assert len(digest) == 64


def test_image_runtime_excludes_video_dependencies():
    env = module.opencv_build_env({})
    assert env['ENABLE_HEADLESS'] == '1'
    assert env['MACOSX_DEPLOYMENT_TARGET'] == '14.0'
    assert '-DWITH_FFMPEG=OFF' in env['CMAKE_ARGS']
    assert '-DWITH_AVIF=OFF' in env['CMAKE_ARGS']
    assert '-DBUILD_opencv_videoio=OFF' in env['CMAKE_ARGS']
    assert '-DBUILD_LIST=core,imgproc,imgcodecs,features2d,calib3d,python3' in env['CMAKE_ARGS']
