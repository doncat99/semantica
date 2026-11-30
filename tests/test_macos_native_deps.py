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



def test_torchvision_delocation_keeps_one_relocatable_torch_owner(tmp_path):
    import os
    import sys
    import ctypes
    if sys.platform != 'darwin':
        pytest.skip('requires Mach-O linker and loader')
    pytest.importorskip('delocate')
    installed = tmp_path / 'installed'
    torch_lib = installed / 'torch/lib'
    vision = installed / 'torchvision'
    torch_lib.mkdir(parents=True)
    vision.mkdir()
    (tmp_path / 'torch.c').write_text('int torch_value(void) { return 42; }\n')
    (tmp_path / 'vision.c').write_text('extern int torch_value(void); int vision_value(void) { return torch_value(); }\n')
    subprocess.run(['clang', '-dynamiclib', str(tmp_path / 'torch.c'), '-install_name',
                    '@rpath/libtorch_probe.dylib', '-o', str(torch_lib / 'libtorch_probe.dylib')], check=True)
    env = module.torchvision_build_env(os.environ.copy())
    subprocess.run(['clang', '-dynamiclib', str(tmp_path / 'vision.c'), '-L' + str(torch_lib),
                    '-ltorch_probe', *env['LDFLAGS'].split(), '-o', str(vision / 'image.so')], check=True)
    wheels = tmp_path / 'wheels'
    wheels.mkdir()
    wheel = wheels / 'torchvision-0.26.0-cp312-cp312-macosx_11_0_arm64.whl'
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.write(vision / 'image.so', 'torchvision/image.so')
        archive.writestr('torchvision-0.26.0.dist-info/WHEEL',
                          'Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: cp312-cp312-macosx_11_0_arm64\n')
        archive.writestr('torchvision-0.26.0.dist-info/RECORD', '')
    output = tmp_path / 'output'
    output.mkdir()
    isolated = subprocess.run([str(Path(sys.executable).parent / 'delocate-wheel'),
                               '-w', str(output), str(wheel)], capture_output=True, text=True)
    assert isolated.returncode != 0
    assert 'libtorch_probe.dylib not found' in isolated.stderr
    linked = tmp_path / 'linked-torch-lib'
    linked.symlink_to(torch_lib, target_is_directory=True)
    module.delocate_wheels(Path(sys.executable), wheels, output, os.environ.copy(), linked)
    relocated = tmp_path / 'relocated'
    with zipfile.ZipFile(next(output.glob('*.whl'))) as archive:
        assert not any('libtorch' in name for name in archive.namelist())
        archive.extractall(relocated)
    shutil.copytree(installed / 'torch', relocated / 'torch')
    shutil.rmtree(installed)
    library = ctypes.CDLL(str(relocated / 'torchvision/image.so'))
    assert library.vision_value() == 42


def test_scipy_c_and_fortran_shims_have_private_symbols(tmp_path):
    import os
    import ctypes
    import shlex
    import sys
    if sys.platform != 'darwin' or not shutil.which('gfortran'):
        pytest.skip('requires Mach-O and GNU Fortran')
    # Match SciPy's generated C wrapper and ODRPACK's fixed-format caller.
    (tmp_path / 'shim.c').write_text(
        '#define F_FUNC(f,F) f##_\n'
        'double scipy_dasum_(double *x) { return *x; }\n'
        'double F_FUNC(dasum,DASUM)(double *x) { return scipy_dasum_(x); }\n')
    (tmp_path / 'caller.f').write_text(
        '      DOUBLE PRECISION FUNCTION PROBE(X)\n'
        '      DOUBLE PRECISION X,DASUM\n'
        '      EXTERNAL DASUM\n'
        '      PROBE=DASUM(X)\n'
        '      END\n')
    env = getattr(module, 'scipy_build_env', lambda env: env)(os.environ.copy())
    subprocess.run(['clang', '-c', str(tmp_path / 'shim.c'),
                    *shlex.split(env.get('CFLAGS', '')), '-o', str(tmp_path / 'shim.o')], check=True)
    library_path = tmp_path / 'scipy.so'
    subprocess.run(['gfortran', '-dynamiclib', *shlex.split(env.get('FFLAGS', '')),
                    str(tmp_path / 'caller.f'), str(tmp_path / 'shim.o'), '-o', str(library_path)], check=True)
    symbols = subprocess.check_output(['nm', '-j', str(library_path)], text=True).splitlines()
    assert '_dasum_' not in symbols
    assert '_semantica_dasum_' in symbols
    library = ctypes.CDLL(str(library_path))
    library.probe_.restype = ctypes.c_double
    value = ctypes.c_double(42)
    assert library.probe_(ctypes.byref(value)) == 42


def test_wheel_audit_finishes_inventory_after_a_failure(tmp_path):
    for package in ('scipy', 'torch'):
        with zipfile.ZipFile(tmp_path / f'{package}-1.0.whl', 'w') as archive:
            archive.writestr(f'{package}/runtime.so', b'\0_caxpy_\0')
    with pytest.raises(ValueError, match='_caxpy'):
        module.audit_wheels(tmp_path)
    assert len(list(tmp_path.glob('*-audit.json'))) == 2



def test_opencv_source_build_disables_gui_blas_video_and_retains_image_ops():
    env = module.opencv_build_env({})
    assert env['ENABLE_HEADLESS'] == '1'
    flags = env['CMAKE_ARGS'].split()
    for flag in ('-DWITH_LAPACK=OFF', '-DWITH_ACCELERATE=OFF', '-DWITH_OPENCL=OFF',
                 '-DWITH_FFMPEG=OFF', '-DWITH_AVFOUNDATION=OFF', '-DWITH_QT=OFF',
                 '-DWITH_COCOA=OFF', '-DBUILD_opencv_highgui=OFF', '-DBUILD_opencv_videoio=OFF'):
        assert flag in flags
    modules = next(flag.split('=', 1)[1].split(',') for flag in flags if flag.startswith('-DBUILD_LIST='))
    # The pinned Python stub generator unconditionally refines Feature2D and camera APIs.
    assert {'core', 'imgproc', 'imgcodecs', 'python3', 'features2d', 'calib3d'} <= set(modules)




def test_native_builds_use_maintained_forks_with_exact_revisions():
    import re
    assert set(module.SOURCES) == {'numpy', 'scipy', 'torch', 'torchvision', 'opencv_python_headless', 'pypdfium2'}
    for url, branch, revision in module.SOURCES.values():
        assert url.startswith('https://github.com/doncat99/')
        assert branch == 'codex/semantica-macos-runtime'
        assert re.fullmatch('[0-9a-f]{40}', revision)


def test_source_clone_rejects_moved_branch_before_submodules(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(module, 'run', lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(module.subprocess, 'check_output', lambda *args, **kwargs: 'wrong-revision\n')
    with pytest.raises(ValueError, match='numpy source revision mismatch'):
        module.clone_source('numpy', tmp_path)
    assert len(calls) == 1
    assert calls[0][:2] == ['git', 'clone']


def test_source_clone_uses_exact_fork_without_rewriting_sources(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(module, 'run', lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(module.subprocess, 'check_output', lambda *args, **kwargs: module.SOURCES['scipy'][2])
    assert module.clone_source('scipy', tmp_path) == tmp_path / 'scipy'
    assert calls[-1] == ['git', 'submodule', 'update', '--init', '--recursive', '--depth', '1']
