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
import shutil
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    'opencv_python_headless': ('https://github.com/doncat99/opencv-python.git', 'codex/semantica-macos-runtime', '9641b7af9b13210592779f0bb8286b28bf90d75b'),
    'torch': ('https://github.com/doncat99/pytorch.git', 'codex/semantica-macos-runtime', 'fab8e64639923dadc6766412679ae6136ff2b097'),
}
# Keep official distributions unless their actual Apple API imports require a patch.
# SciPy's macOS 12 wheel uses bundled OpenBLAS; its macOS 14 wheel still imports
# deprecated Accelerate APIs from SuperLU and three auxiliary wrappers.
OFFICIAL_WHEELS = {
    'numpy': ('https://files.pythonhosted.org/packages/9c/59/a312e95696e5f601914dd8b6dd844692ba61670807417e24b68e337b5c70/numpy-2.5.3-cp312-cp312-macosx_14_0_arm64.whl', 'a72f874bc9e10e4b8f80426fb49716d5141f64442a0c8418065093ec8017fbb0'),
    'scipy': ('https://files.pythonhosted.org/packages/05/4a/78c6285577c375e7cf27277ea8ee6961224327f1e1a0c44af5f17f23635c/scipy-1.18.1-cp312-cp312-macosx_12_0_arm64.whl', 'e708533e8b2ae2497d65346538a7dcc92814410b25b81432eac66de0f2af8265'),
    'torchvision': ('https://files.pythonhosted.org/packages/ae/e7/56b47cc3b132aea90ccce22bcb8975dec688b002150012acc842846039d0/torchvision-0.26.0-cp312-cp312-macosx_11_0_arm64.whl', 'c409e1c3fdebec7a3834465086dbda8bf7680eff79abf7fd2f10c6b59520a7a4'),
}


def run(args: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    print('+', ' '.join(args), flush=True)
    subprocess.run(args, check=True, cwd=cwd, env=env)


def install_build_requirements(python: Path, source: Path, env: dict[str, str]) -> None:
    requirements = tomllib.loads((source / 'pyproject.toml').read_text())['build-system']['requires']
    run([str(python), '-m', 'pip', 'install', *requirements], env=env)


def torch_build_env(env: dict[str, str]) -> dict[str, str]:
    return env | {
        'BLAS': 'vecLib', 'USE_MPS': '1', 'USE_CUDA': '0', 'USE_OPENMP': '0',
        'USE_DISTRIBUTED': '0', 'USE_KINETO': '0', 'BUILD_TEST': '0',
        'MAX_JOBS': '3', 'CMAKE_BUILD_PARALLEL_LEVEL': '3',
        'MACOSX_DEPLOYMENT_TARGET': '14.0',
        'PYTORCH_BUILD_VERSION': '2.11.0', 'PYTORCH_BUILD_NUMBER': '0',
    }


def opencv_build_env(env: dict[str, str]) -> dict[str, str]:
    # TableFormer and RapidOCR use image operations, never GUI/video or BLAS.
    return env | {
        'ENABLE_HEADLESS': '1', 'ENABLE_CONTRIB': '0',
        'CMAKE_BUILD_PARALLEL_LEVEL': '3',
        'MACOSX_DEPLOYMENT_TARGET': '14.0',
        'CMAKE_ARGS': ' '.join((
            # The upstream stub generator also requires Feature2D and camera APIs.
            '-DBUILD_LIST=core,imgproc,imgcodecs,features2d,calib3d,python3',
            '-DWITH_LAPACK=OFF', '-DWITH_ACCELERATE=OFF', '-DWITH_OPENCL=OFF',
            '-DWITH_FFMPEG=OFF', '-DWITH_AVFOUNDATION=OFF', '-DWITH_AVIF=OFF', '-DWITH_QT=OFF',
            '-DWITH_COCOA=OFF', '-DBUILD_opencv_highgui=OFF', '-DBUILD_opencv_videoio=OFF',
            '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
        )),
    }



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


def clone_source(package: str, scratch: Path) -> Path:
    url, branch, revision = SOURCES[package]
    source = scratch / package
    run(['git', 'clone', '--depth', '1', '--branch', branch, url, str(source)])
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
    if actual != revision:
        raise ValueError(f'{package} source revision mismatch: {actual}')
    if package == 'opencv_python_headless':
        run(['git', 'submodule', 'update', '--init', '--depth', '1', 'opencv'], cwd=source)
        actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source / 'opencv', text=True).strip()
        if actual != 'be2e4b82aa26447715129bc65508bd96e6db5754':
            raise ValueError(f'OpenCV source revision mismatch: {actual}')
    else:
        run(['git', 'submodule', 'update', '--init', '--recursive', '--depth', '1'], cwd=source)
    return source


def wheel_digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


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
        run([str(python), '-m', 'pip', 'install', 'build==1.4.0', 'delocate==0.13.0'], env=env)
        for url, digest in OFFICIAL_WHEELS.values():
            run([str(python), '-m', 'pip', 'download', '--no-deps', '--dest', str(output),
                 f'{url}#sha256={digest}'], env=env)
        # Reject problematic official inputs before starting the long Torch build.
        audit_wheels(output)
        run([str(python), '-m', 'pip', 'install', '--no-deps',
             str(next(output.glob('numpy-*.whl')))], env=env)
        opencv_source = clone_source('opencv_python_headless', scratch)
        opencv_env = opencv_build_env(env)
        # Build a source snapshot with the exact installed distribution version.
        # The fork commit has no release tag, so its generated local version
        # would fail the worker's existing immutable 4.13.0.92 constraint.
        opencv_snapshot = scratch / 'opencv-package'
        shutil.copytree(opencv_source, opencv_snapshot, ignore=shutil.ignore_patterns('.git'))
        (opencv_snapshot / 'cv2/version.py').write_text(
            'opencv_version = "4.13.0.92"\ncontrib = False\nheadless = True\nrolling = False\nci_build = False\n')
        install_build_requirements(python, opencv_snapshot, opencv_env)
        run([str(python), '-m', 'pip', 'install', 'scikit-build==0.18.1'], env=env)
        opencv_wheels = scratch / 'opencv-wheels'
        opencv_wheels.mkdir()
        run([str(python), '-m', 'build', '--wheel', '--no-isolation', '--outdir', str(opencv_wheels)],
            cwd=opencv_snapshot, env=opencv_env)
        run([str(python.parent / 'delocate-wheel'), '-w', str(output),
             str(next(opencv_wheels.glob('opencv_python_headless-*.whl')))], env=env)
        source = clone_source('torch', scratch)
        package_env = torch_build_env(env)
        install_build_requirements(python, source, package_env)
        wheels = scratch / 'wheels'
        wheels.mkdir()
        run([str(python), '-m', 'build', '--wheel', '--no-isolation', '--outdir', str(wheels)],
            cwd=source, env=package_env)
        run([str(python.parent / 'delocate-wheel'), '-w', str(output),
             str(next(wheels.glob('torch-*.whl')))], env=env)
        run([str(python), '-m', 'pip', 'install', *map(str, output.glob('*.whl'))], env=env)
        run([str(python), '-c',
             'import torch, torchvision; assert torch.backends.mps.is_built(); '
             'assert torch.equal(torch.eye(2) @ torch.eye(2), torch.eye(2)); '
             'assert torchvision.ops.nms(torch.tensor([[0.,0.,1.,1.]]),torch.tensor([1.]),0.5).tolist()==[0]'], env=env)
        report = audit_wheels(output)
        submodules = subprocess.check_output(
            ['git', 'submodule', 'status', '--recursive'], cwd=source, text=True).splitlines()
        toolchain = subprocess.check_output([str(python), '-m', 'pip', 'freeze', '--all'], text=True)
    receipt = {
        'recipe': 'macos-public-accelerate-mps',
        'sources': {name: {'url': url, 'branch': tag, 'revision': revision}
                    for name, (url, tag, revision) in SOURCES.items()},
        'officialWheels': {name: {'url': url, 'sha256': digest}
                           for name, (url, digest) in OFFICIAL_WHEELS.items()},
        'submodules': {'torch': submodules},
        'sourcePatches': {'torch': 'public macOS 13.3+ LP64 Accelerate entrypoints; MPS enabled',
                          'opencv': 'headless image operations; GUI/video/BLAS disabled'},
        'toolchain': toolchain.splitlines(),
        'audit': report,
        'files': [{'path': p.name, 'sha256': wheel_digest(p)}
                  for p in sorted(output.glob('*.whl'))],
    }
    (output / 'native-deps-release.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
