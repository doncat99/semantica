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


def test_torch_eigen_configuration_loads_function_probe_without_find_blas(tmp_path):
    if not shutil.which('cmake'):
        pytest.skip('CMake required for native configuration regression')
    (tmp_path / 'cmake').mkdir()
    (tmp_path / 'cmake/Dependencies.cmake').write_text('CHECK_FUNCTION_EXISTS(mmap HAVE_MMAP)\n')
    (tmp_path / 'CMakeLists.txt').write_text(
        'cmake_minimum_required(VERSION 3.27)\nproject(native_probe C)\n'
        'include(cmake/Dependencies.cmake)\n'
        'if(NOT HAVE_MMAP)\nmessage(FATAL_ERROR "mmap probe failed")\nendif()\n')
    module.prepare_torch_cmake(tmp_path)
    result = subprocess.run(['cmake', '-S', str(tmp_path), '-B', str(tmp_path / 'build')],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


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


def test_pdfium_build_removes_only_unused_appkit_link_at_source_owner(tmp_path, monkeypatch):
    source = tmp_path / 'pypdfium2'
    (source / 'setupsrc').mkdir(parents=True)
    (source / 'setupsrc/build_toolchained.py').write_text(
        'def patch_pdfium(*args):\n    shared_autopatches(PDFiumDir)\n')
    (source / 'pyproject.toml').write_text(
        '[build-system]\nrequires=["ctypesgen @ git+https://github.com/pypdfium2-team/ctypesgen@pypdfium2"]\n')
    pdfium = tmp_path / 'pdfium'
    pdfium.mkdir()
    build = pdfium / 'BUILD.gn'
    build.write_text('frameworks = [\n      "AppKit.framework",\n      "CoreFoundation.framework",\n]\n')
    module.prepare_pdfium_builder(source)
    calls = []
    monkeypatch.setattr(module, 'run', lambda args, **kwargs: calls.append(args))
    module.install_build_requirements(Path('/build/bin/python'), source, {})
    # The version present when pypdfium2 5.13.0 shipped still has Python packaging.
    assert calls[0][-1].endswith('@956523ebca0a5d6dcf93aa3eea2454e295470031')
    scope = {'PDFiumDir': pdfium, 'shared_autopatches': lambda root: None,
             'run_cmd': lambda *args, **kwargs: module.PDFIUM_REVISION}
    exec((source / 'setupsrc/build_toolchained.py').read_text(), scope)
    scope['patch_pdfium']()
    assert 'AppKit' not in build.read_text()
    assert 'CoreFoundation.framework' in build.read_text()
    build.write_text('frameworks = ["AppKit.framework"]')
    scope['run_cmd'] = lambda *args, **kwargs: 'wrong-revision'
    with pytest.raises(ValueError, match='PDFium source revision'):
        scope['patch_pdfium']()
    assert 'AppKit' in build.read_text()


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


def test_opencv_headless_source_excludes_native_image_bridges(tmp_path, monkeypatch):
    source = tmp_path / 'opencv'
    build = source / 'modules/imgcodecs/CMakeLists.txt'
    build.parent.mkdir(parents=True)
    bridges = (
        'if(APPLE OR APPLE_FRAMEWORK)\n'
        '  list(APPEND imgcodecs_srcs ${CMAKE_CURRENT_LIST_DIR}/src/apple_conversions.h)\n'
        '  list(APPEND imgcodecs_srcs ${CMAKE_CURRENT_LIST_DIR}/src/apple_conversions.mm)\n'
        'endif()\n'
        'if(APPLE AND (NOT IOS) AND (NOT XROS))\n'
        '  list(APPEND imgcodecs_srcs ${CMAKE_CURRENT_LIST_DIR}/src/macosx_conversions.mm)\n'
        '  list(APPEND IMGCODECS_LIBRARIES "-framework AppKit")\n'
        'endif()\n'
    )
    image_sources = 'list(APPEND imgcodecs_srcs src/loadsave.cpp src/grfmt_png.cpp)\n'
    build.write_text(image_sources + bridges)
    monkeypatch.setattr(module.subprocess, 'check_output', lambda *args, **kwargs:
                        'b4c5ec4042f097e2a5b386b9d413ec7333d0a184\n')
    module.prepare_opencv_source(source)
    assert build.read_text() == image_sources
    build.write_text(image_sources + bridges.replace('AppKit', 'ChangedAppKit'))
    with pytest.raises(ValueError, match='OpenCV image bridge build contract'):
        module.prepare_opencv_source(source)
    assert 'apple_conversions.mm' in build.read_text()
    monkeypatch.setattr(module.subprocess, 'check_output', lambda *args, **kwargs: 'wrong-revision\n')
    with pytest.raises(ValueError, match='OpenCV source revision'):
        module.prepare_opencv_source(source)
