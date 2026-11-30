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
    'torch': ('https://github.com/pytorch/pytorch.git', 'v2.11.0', '70d99e998b4955e0049d13a98d77ae1b14db1f45'),
    'torchvision': ('https://github.com/pytorch/vision.git', 'v0.26.0', '336d36e8db990a905498c73933e35231876e28bc'),
}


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
    for wheel in wheels:
        with tempfile.TemporaryDirectory(prefix='semantica-darwin-wheel-audit-') as scratch:
            root = Path(scratch)
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(root)
            try:
                report = owner.validate_macos_headless_runtime(root)
            finally:
                diagnostic = root / 'macos-native-audit.json'
                if diagnostic.is_file():
                    (directory / f'{wheel.name}-audit.json').write_bytes(diagnostic.read_bytes())
            if not report or not report['images']:
                raise ValueError(f'native wheel contains no audited images: {wheel.name}')
            reports.append({'wheel': wheel.name, **report})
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
            run([str(python), '-m', 'pip', 'wheel', '--no-deps', '--no-binary', package,
                 '--config-settings=setup-args=-Dblas=scipy-openblas',
                 '--config-settings=setup-args=-Dlapack=scipy-openblas',
                 '--wheel-dir', str(wheels), f'{package}=={version}'], env=env)
            run([str(python), '-m', 'pip', 'install', '--no-deps', str(next(wheels.glob(f'{package}-*.whl')))], env=env)
        torch_env = env | {
            'BLAS': 'Eigen', 'CMAKE_DISABLE_FIND_PACKAGE_BLAS': 'ON',
            'CMAKE_DISABLE_FIND_PACKAGE_LAPACK': 'ON',
            'USE_MPS': '0', 'USE_CUDA': '0', 'USE_OPENMP': '0',
            'USE_DISTRIBUTED': '0', 'USE_KINETO': '0', 'BUILD_TEST': '0',
            'MAX_JOBS': '3', 'CMAKE_BUILD_PARALLEL_LEVEL': '3',
            'PYTORCH_BUILD_VERSION': '2.11.0', 'PYTORCH_BUILD_NUMBER': '0',
        }
        for package, (url, tag, revision) in SOURCES.items():
            source = scratch / package
            run(['git', 'clone', '--depth', '1', '--branch', tag, url, str(source)])
            actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
            if actual != revision:
                raise ValueError(f'{package} source revision mismatch: {actual}')
            if package == 'torch':
                prepare_torch_cmake(source)
                run(['git', 'submodule', 'update', '--init', '--recursive', '--depth', '1'], cwd=source)
            package_env = torch_env if package == 'torch' else torchvision_build_env(env)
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
        'sourcePatches': {'torch': 'include(CheckFunctionExists) in cmake/Dependencies.cmake'},
        'toolchain': toolchain.splitlines(),
        'fortranCompiler': fortran.splitlines(),
        'audit': report,
        'files': [{'path': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                  for p in sorted(output.glob('*.whl'))],
    }
    (output / 'native-deps-release.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
