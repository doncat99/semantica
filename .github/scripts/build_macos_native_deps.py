"""Build and audit the exact macOS scientific wheels in an isolated toolchain."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[2]
OPENBLAS_URL = 'https://files.pythonhosted.org/packages/fb/4d/13b7ac90331a8a63b02079724a79f5a5de51f2cebeaca4faf66216e34c6e/scipy_openblas32-0.3.34.481.3-py3-none-macosx_11_0_arm64.whl'
OPENBLAS_SHA256 = '813bb8101da2f64555c4a5e71c3714539d92b0b4f1841ec12b80d50e56cde46c'
SOURCES = {
    'opencv_python_headless': ('https://github.com/opencv/opencv-python.git', '92', '4ddfc013fd1f13d9b9e379dbebf2cdbeb052e7f8'),
    'torch': ('https://github.com/pytorch/pytorch.git', 'v2.11.0', '70d99e998b4955e0049d13a98d77ae1b14db1f45'),
    'torchvision': ('https://github.com/pytorch/vision.git', 'v0.26.0', '336d36e8db990a905498c73933e35231876e28bc'),
    'pypdfium2': ('https://github.com/pypdfium2-team/pypdfium2.git', '5.13.0', 'a4659102e4c258ee18c661232c0f9763f6c85ad0'),
}
PDFIUM_REVISION = '5e6d1de5071fb1d0730e45604a6885eed7f2d6b1'
# Match the installable generator available when pypdfium2 5.13.0 shipped.
CTYPESGEN_REVISION = '956523ebca0a5d6dcf93aa3eea2454e295470031'
OPENCV_REVISION = 'b4c5ec4042f097e2a5b386b9d413ec7333d0a184'


def run(args: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    print('+', ' '.join(args), flush=True)
    subprocess.run(args, check=True, cwd=cwd, env=env)


def install_build_requirements(python: Path, source: Path, env: dict[str, str]) -> None:
    requirements = tomllib.loads((source / 'pyproject.toml').read_text())['build-system']['requires']
    run([str(python), '-m', 'pip', 'install', *requirements], env=env)


def prepare_torch_cmake(source: Path) -> None:
    # FindBLAS normally imports this module; Eigen builds disable FindBLAS.
    dependencies = source / 'cmake/Dependencies.cmake'
    dependencies.write_text('include(CheckFunctionExists)\n' + dependencies.read_text())


def prepare_pdfium_builder(source: Path) -> None:
    config = source / 'pyproject.toml'
    content = config.read_text()
    dependency = 'ctypesgen@pypdfium2'
    if dependency not in content:
        raise ValueError('pypdfium2 ctypesgen dependency contract changed')
    config.write_text(content.replace(dependency, f'ctypesgen@{CTYPESGEN_REVISION}'))
    # PDFium's mac renderer uses CoreGraphics; its root AppKit link is unused.
    builder = source / 'setupsrc/build_toolchained.py'
    anchor = '    shared_autopatches(PDFiumDir)'
    patch = f'''
    revision = run_cmd(["git", "rev-parse", "HEAD"], cwd=PDFiumDir, capture=True).strip()
    if revision != {PDFIUM_REVISION!r}:
        raise ValueError(f"PDFium source revision mismatch: {{revision}}")
    build_file = PDFiumDir / "BUILD.gn"
    content = build_file.read_text()
    appkit = '      "AppKit.framework",\\n'
    if content.count(appkit) != 1:
        raise ValueError("PDFium AppKit build contract changed")
    build_file.write_text(content.replace(appkit, ""))
'''
    content = builder.read_text()
    if content.count(anchor) != 1:
        raise ValueError('pypdfium2 source build contract changed')
    builder.write_text(content.replace(anchor, anchor + patch))


def scipy_build_env(env: dict[str, str]) -> dict[str, str]:
    # SciPy's LP64 C shims and ODRPACK Fortran callers share this private ABI.
    names = (
        'caxpy ccopy cgemm cgemv cswap ctrsm ctrsv dasum daxpy dcabs1 dcopy '
        'dgemm dgemv dnrm2 dswap dtrsm dtrsv dzasum dznrm2 icamax idamax isamax '
        'izamax lsame sasum saxpy scasum scnrm2 scopy sgemm sgemv snrm2 sswap '
        'strsm strsv xerbla_array zaxpy zcopy zgemm zgemv zswap ztrsm ztrsv'
    ).split()
    c_flags = [f'-D{name}_=semantica_{name}_' for name in names]
    c_flags += ['-Dxerbla_array__=semantica_xerbla_array__']
    fortran_flags = ['-cpp', '-ffixed-line-length-none']
    for name in names:
        fortran_flags += [f'-D{name}=semantica_{name}', f'-D{name.upper()}=semantica_{name}']
    return env | {
        'CFLAGS': ' '.join([env.get('CFLAGS', ''), *c_flags]).strip(),
        'FFLAGS': ' '.join([env.get('FFLAGS', ''), *fortran_flags]).strip(),
    }


def prepare_opencv_source(source: Path) -> None:
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
    if revision != OPENCV_REVISION:
        raise ValueError(f'OpenCV source revision mismatch: {revision}')
    build = source / 'modules/imgcodecs/CMakeLists.txt'
    content = build.read_text()
    # These ObjC/Swift bridges are unconditional even in headless Python builds.
    bridges = (
        'if(APPLE OR APPLE_FRAMEWORK)\n'
        '  list(APPEND imgcodecs_srcs ${CMAKE_CURRENT_LIST_DIR}/src/apple_conversions.h)\n'
        '  list(APPEND imgcodecs_srcs ${CMAKE_CURRENT_LIST_DIR}/src/apple_conversions.mm)\n'
        'endif()\n',
        'if(APPLE AND (NOT IOS) AND (NOT XROS))\n'
        '  list(APPEND imgcodecs_srcs ${CMAKE_CURRENT_LIST_DIR}/src/macosx_conversions.mm)\n'
        '  list(APPEND IMGCODECS_LIBRARIES "-framework AppKit")\n'
        'endif()\n',
    )
    for bridge in bridges:
        if content.count(bridge) != 1:
            raise ValueError('OpenCV image bridge build contract changed')
        content = content.replace(bridge, '')
    build.write_text(content)


def opencv_build_env(env: dict[str, str]) -> dict[str, str]:
    # TableFormer and RapidOCR use image operations, never GUI/video or BLAS.
    return env | {
        'ENABLE_HEADLESS': '1', 'ENABLE_CONTRIB': '0',
        'CMAKE_BUILD_PARALLEL_LEVEL': '3',
        'CMAKE_ARGS': ' '.join((
            # The upstream stub generator also requires Feature2D and camera APIs.
            '-DBUILD_LIST=core,imgproc,imgcodecs,features2d,calib3d,python3',
            '-DWITH_LAPACK=OFF', '-DWITH_ACCELERATE=OFF', '-DWITH_OPENCL=OFF',
            '-DWITH_FFMPEG=OFF', '-DWITH_AVFOUNDATION=OFF', '-DWITH_QT=OFF',
            '-DWITH_COCOA=OFF', '-DBUILD_opencv_highgui=OFF', '-DBUILD_opencv_videoio=OFF',
            '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
        )),
    }


def torchvision_build_env(env: dict[str, str]) -> dict[str, str]:
    return env | {'BUILD_VERSION': '0.26.0', 'FORCE_CUDA': '0',
                  'LDFLAGS': (env.get('LDFLAGS', '') + ' -Wl,-rpath,@loader_path/../torch/lib').strip()}


def delocate_wheels(python: Path, wheels: Path, output: Path,
                    env: dict[str, str], torch_lib: Path) -> None:
    torch_lib = torch_lib.resolve(strict=True)
    for wheel in sorted(wheels.glob('*.whl')):
        args = [str(python.parent / 'delocate-wheel'), '-w', str(output)]
        wheel_env = env
        if wheel.name.startswith('torchvision-'):
            # Torch owns these libraries; preserve the sibling-package rpath.
            args += ['--exclude', str(torch_lib)]
            wheel_env = env | {'DYLD_LIBRARY_PATH': str(torch_lib)}
        run([*args, str(wheel)], env=wheel_env)


def audit_wheels(directory: Path) -> list[dict]:
    wheels = sorted(directory.glob('*.whl'))
    if not wheels:
        raise ValueError('native dependency audit found no wheels')
    spec = importlib.util.spec_from_file_location('semantica_bundle_audit', ROOT / 'semantica/bundle.py')
    owner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(owner)
    reports = []
    failures = []
    for wheel in wheels:
        with tempfile.TemporaryDirectory(prefix='semantica-darwin-wheel-audit-') as scratch:
            root = Path(scratch)
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(root)
            try:
                report = owner.validate_macos_headless_runtime(root)
            except ValueError as error:
                failures.append(f"{wheel.name}: {error}")
                continue
            finally:
                diagnostic = root / 'macos-native-audit.json'
                if diagnostic.is_file():
                    (directory / f'{wheel.name}-audit.json').write_bytes(diagnostic.read_bytes())
            if not report or not report['images']:
                raise ValueError(f'native wheel contains no audited images: {wheel.name}')
            reports.append({'wheel': wheel.name, **report})
    if failures:
        raise ValueError("native wheel audits failed: " + "\n".join(failures))
    return reports


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--python', required=True, type=Path)
    parser.add_argument('--uv', default='uv')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='semantica-macos-native-') as scratch_name:
        scratch = Path(scratch_name)
        # Never install build tools or host libraries into the shipped interpreter.
        run([args.uv, 'venv', '--seed', '--python', str(args.python.resolve()), str(scratch / 'build-env')])
        python = scratch / 'build-env/bin/python'
        env = os.environ.copy()
        env['PATH'] = str(python.parent) + os.pathsep + env['PATH']
        run([str(python), '-m', 'pip', 'install', 'build==1.4.0', 'delocate==0.13.0',
             f'scipy-openblas32 @ {OPENBLAS_URL}#sha256={OPENBLAS_SHA256}'], env=env)
        pkgconfig = scratch / 'pkgconfig'
        pkgconfig.mkdir()
        pc = subprocess.check_output([str(python), '-c',
            'import scipy_openblas32; print(scipy_openblas32.get_pkg_config())'], text=True)
        (pkgconfig / 'scipy-openblas.pc').write_text(pc)
        env['PKG_CONFIG_PATH'] = str(pkgconfig)
        wheels = scratch / 'wheels'
        wheels.mkdir()
        for package, version in (('numpy', '2.5.3'), ('scipy', '1.18.1')):
            package_env = scipy_build_env(env) if package == 'scipy' else env
            run([str(python), '-m', 'pip', 'wheel', '--no-cache-dir', '--no-deps', '--no-binary', package,
                 '--config-settings=setup-args=-Dblas=scipy-openblas',
                 '--config-settings=setup-args=-Dlapack=scipy-openblas',
                 '--wheel-dir', str(wheels), f'{package}=={version}'], env=package_env)
            run([str(python), '-m', 'pip', 'install', '--no-deps', str(next(wheels.glob(f'{package}-*.whl')))], env=env)
            if package == 'scipy':
                run([str(python), '-c',
                     'import numpy as n; from scipy import linalg, odr; '
                     'assert n.allclose(linalg.blas.daxpy(n.array([1.,2.]),n.array([3.,4.]),a=2),[5,8]); '
                     'assert n.allclose(linalg.blas.zgemm(1,n.eye(2,dtype=complex),n.eye(2,dtype=complex)),n.eye(2)); '
                     'assert n.allclose(linalg.solve([[2.,0.],[0.,3.]],[4.,9.]),[2.,3.]); '
                     'fit=odr.ODR(odr.Data([0.,1.,2.],[1.,3.,5.]),odr.Model(lambda b,x:b[0]*x+b[1]),beta0=[0.,0.]).run(); '
                     'assert n.allclose(fit.beta,[2.,1.])'], env=env)
        torch_env = env | {
            'BLAS': 'Eigen', 'CMAKE_DISABLE_FIND_PACKAGE_BLAS': 'ON',
            'CMAKE_DISABLE_FIND_PACKAGE_LAPACK': 'ON',
            'USE_MPS': '0', 'USE_CUDA': '0', 'USE_OPENMP': '0',
            'USE_DISTRIBUTED': '0', 'USE_KINETO': '0', 'BUILD_TEST': '0',
            'MAX_JOBS': '3', 'CMAKE_BUILD_PARALLEL_LEVEL': '3',
            'PYTORCH_BUILD_VERSION': '2.11.0', 'PYTORCH_BUILD_NUMBER': '0',
        }
        for package in ('opencv_python_headless', 'pypdfium2', 'torch', 'torchvision'):
            url, tag, revision = SOURCES[package]
            source = scratch / package
            run(['git', 'clone', '--depth', '1', '--branch', tag, url, str(source)])
            actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
            if actual != revision:
                raise ValueError(f'{package} source revision mismatch: {actual}')
            if package == 'torch':
                prepare_torch_cmake(source)
                run(['git', 'submodule', 'update', '--init', '--recursive', '--depth', '1'], cwd=source)
            if package == 'opencv_python_headless':
                run(['git', 'submodule', 'update', '--init', '--depth', '1', 'opencv'], cwd=source)
                prepare_opencv_source(source / 'opencv')
            package_env = opencv_build_env(env) if package == 'opencv_python_headless' else torch_env if package == 'torch' else torchvision_build_env(env) if package == 'torchvision' else env | {
                'PDFIUM_PLATFORM': 'sourcebuild-toolchained',
                'PDFIUM_VER': '7913', 'MACOSX_DEPLOYMENT_TARGET': '12.0',
                'SYSTEM_VERSION_COMPAT': '0',
            }
            if package == 'pypdfium2':
                prepare_pdfium_builder(source)
            install_build_requirements(python, source, package_env)
            run([str(python), '-m', 'build', '--wheel', '--no-isolation', '--outdir', str(wheels)], cwd=source, env=package_env)
            # torchvision must build against this exact Torch, including its runtime dependencies.
            run([str(python), '-m', 'pip', 'install', str(next(wheels.glob(f'{package}-*.whl')))], env=env)
        torch_lib = Path(subprocess.check_output([str(python), '-c',
            'import sysconfig; print(sysconfig.get_path("purelib"))'], text=True).strip()) / 'torch/lib'
        delocate_wheels(python, wheels, output, env, torch_lib)
        report = audit_wheels(output)
        toolchain = subprocess.check_output([str(python), '-m', 'pip', 'freeze', '--all'], text=True)
        fortran = subprocess.check_output([env['FC'], '--version'], text=True)
    receipt = {
        'recipe': 'macos-namespaced-openblas-eigen',
        'sources': {name: {'url': url, 'tag': tag, 'revision': revision}
                    for name, (url, tag, revision) in SOURCES.items()},
        'openblas': {'url': OPENBLAS_URL, 'sha256': OPENBLAS_SHA256},
        'sourcePatches': {'torch': 'include(CheckFunctionExists) in cmake/Dependencies.cmake',
                          'scipy': 'private semantica_ LP64 shim ABI in C and Fortran',
                          'pdfium': 'remove unused AppKit link from root BUILD.gn',
                          'opencv': 'headless image operations; no ObjC/Swift image bridges, BLAS or video'},
        'opencvRevision': OPENCV_REVISION,
        'pdfiumRevision': PDFIUM_REVISION,
        'ctypesgenRevision': CTYPESGEN_REVISION,
        'toolchain': toolchain.splitlines(),
        'fortranCompiler': fortran.splitlines(),
        'audit': report,
        'files': [{'path': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                  for p in sorted(output.glob('*.whl'))],
    }
    (output / 'native-deps-release.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
