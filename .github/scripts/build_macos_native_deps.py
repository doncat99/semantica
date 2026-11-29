"""Build the macOS scientific stack without Apple's Accelerate symbols.

The public arm64 wheels for NumPy/SciPy/PyTorch are not suitable for a
Mac App Store sandbox bundle: they import the legacy Accelerate/Fortran symbols
reported by review.  This script is run only by the macOS native release job;
the resulting wheels are treated as immutable bundle inputs and are scanned
before publication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("_caxpy", "_dgemm", "_sgemm", "_zgemm", "_xerbla_array__",
             "_NSWindowDidOrderOnScreenNotification")


def run(args: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, check=True, cwd=cwd, env=env)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    python = args.python.resolve()
    delocate = python.parent / "delocate-wheel"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    brew = shutil.which("brew")
    if not brew:
        raise RuntimeError("macOS native dependency build requires Homebrew")
    run([brew, "install", "openblas", "cmake", "ninja"])
    openblas = Path(subprocess.check_output([brew, "--prefix", "openblas"], text=True).strip())
    env = os.environ.copy()
    env.update({
        "PKG_CONFIG_PATH": f"{openblas}/lib/pkgconfig",
        "CMAKE_PREFIX_PATH": str(openblas),
        "BLAS": "openblas",
        "LAPACK": "openblas",
        "USE_ACCELERATE": "0",
        "USE_MPS": "0",
        "USE_OPENBLAS": "1",
        "PYTORCH_BUILD_VERSION": "2.11.0",
        "PYTORCH_BUILD_NUMBER": "0",
        "BUILD_VERSION": "0.26.0",
        "CMAKE_ARGS": f"-DBLA_VENDOR=OpenBLAS -DWITH_ACCELERATE=OFF",
    })
    # The pinned CPython is intentionally built without ensurepip.  Use uv as
    # the installer, exactly as the bundle builder does, so no host Python or
    # ambient site-packages enter the artifact.
    run([args.uv, "pip", "install", "--python", str(python), "--system",
         "--break-system-packages", "build", "wheel", "setuptools", "delocate"], env=env)
    with tempfile.TemporaryDirectory(prefix="semantica-macos-native-") as scratch_name:
        scratch = Path(scratch_name)
        wheels = scratch / "wheels"
        wheels.mkdir()
        # NumPy/SciPy source builds use the OpenBLAS pkg-config entry above and
        # are installed directly into the immutable interpreter.  This avoids
        # accidentally selecting a public Accelerate wheel during resolution.
        run([args.uv, "pip", "install", "--python", str(python), "--system",
             "--break-system-packages", "--no-binary", "numpy,scipy",
             "numpy==2.5.3", "scipy==1.18.1"], env=env)
        # PyTorch does not publish an sdist. Build the pinned tag with its
        # Accelerate/MPS backends disabled, then build the matching torchvision
        # extension against that wheel.
        run(["git", "clone", "--depth", "1", "--branch", "v2.11.0",
             "https://github.com/pytorch/pytorch.git", str(scratch / "pytorch")])
        run(["git", "submodule", "update", "--init", "--recursive", "--depth", "1"], cwd=scratch / "pytorch")
        run([str(python), "-m", "build", "--wheel", "--no-isolation", "--outdir", str(wheels)],
            cwd=scratch / "pytorch", env=env)
        run([args.uv, "pip", "install", "--python", str(python), "--system",
             "--break-system-packages", "--no-deps", str(next(wheels.glob("torch-*.whl")))], env=env)
        run(["git", "clone", "--depth", "1", "--branch", "v0.26.0",
             "https://github.com/pytorch/vision.git", str(scratch / "torchvision")])
        run([str(python), "-m", "build", "--wheel", "--no-isolation", "--outdir", str(wheels)],
            cwd=scratch / "torchvision", env=env)
        for wheel in sorted(wheels.glob("*.whl")):
            if wheel.name.startswith(("torch-", "torchvision-")):
                run([str(delocate), "-w", str(output), str(wheel)], env=env)
    native_files = [p for p in output.rglob("*") if p.suffix in {".dylib", ".so", ".bundle"}]
    violations: list[dict[str, str]] = []
    for path in native_files:
        payload = path.read_bytes()
        for symbol in FORBIDDEN:
            if symbol.encode() in payload:
                violations.append({"file": str(path.relative_to(output)), "symbol": symbol})
        linked = subprocess.check_output(["otool", "-L", str(path)], text=True)
        if "Accelerate.framework" in linked:
            violations.append({"file": str(path.relative_to(output)), "symbol": "Accelerate.framework"})
    receipt = {
        "recipe": "macos-source-openblas-no-accelerate-v1",
        "packages": ["numpy==2.5.3", "scipy==1.18.1", "torch==2.11.0", "torchvision==0.26.0"],
        "files": [{"path": str(p.relative_to(output)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                  for p in sorted(output.glob("*.whl"))],
        "violations": violations,
    }
    (output / "native-deps-release.json").write_text(json.dumps(receipt, indent=2) + "\n")
    if violations:
        raise RuntimeError("macOS native dependency scan failed: " + json.dumps(violations))


if __name__ == "__main__":
    main()
