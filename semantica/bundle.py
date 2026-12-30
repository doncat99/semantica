"""Assemble an immutable semantic worker bundle from independently built inputs."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import platform
import mmap
import re
from pathlib import Path
import shutil
import subprocess


def acceleration_inventory() -> dict:
    """Report installed capabilities, never claim that a provider executed work."""
    import onnxruntime
    import torch

    return {
        "platform": platform.system(),
        "machine": platform.machine(),
        "torch": {
            "version": torch.__version__,
            "cudaBuild": torch.version.cuda,
            "cudaAvailable": torch.cuda.is_available(),
            "cudaDeviceCount": torch.cuda.device_count(),
            "mpsBuilt": torch.backends.mps.is_built(),
            "mpsAvailable": torch.backends.mps.is_available(),
        },
        "onnxruntime": {
            "version": onnxruntime.__version__,
            "availableProviders": onnxruntime.get_available_providers(),
        },
    }


def validate_acceleration_profile(profile: str, inventory: dict, packages: list) -> None:
    """Check artifact capabilities, never label a CPU build host as GPU acceptance."""
    ort_distributions = {name.lower().replace("_", "-") for name, _ in packages} & {
        "onnxruntime", "onnxruntime-gpu", "onnxruntime-directml",
    }
    expected = {"cpu": "onnxruntime", "cuda": "onnxruntime-gpu", "directml": "onnxruntime-directml"}
    if profile not in expected:
        raise ValueError(f"unknown acceleration profile: {profile}")
    if ort_distributions != {expected[profile]}:
        raise ValueError(f"{profile} requires exactly {expected[profile]}, found {sorted(ort_distributions)}")
    providers = inventory["onnxruntime"]["availableProviders"]
    if profile == "cuda" and (
        not inventory["torch"]["cudaBuild"] or "CUDAExecutionProvider" not in providers
    ):
        raise ValueError("CUDA artifact requires CUDA Torch and CUDAExecutionProvider")
    if profile == "directml" and (
        inventory["platform"] != "Windows" or "DmlExecutionProvider" not in providers
    ):
        raise ValueError("DirectML artifact requires Windows and DmlExecutionProvider")


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


_MAC_APP_STORE_FORBIDDEN_SYMBOLS = (
    "_NSWindowDidOrderOnScreenNotification", "_caxpy", "_ccopy", "_cgemm", "_cgemv",
    "_cswap", "_ctrsm", "_ctrsv", "_dasum", "_daxpy", "_dcabs1_", "_dcopy",
    "_dgemm", "_dgemv", "_dnrm2", "_dswap", "_dtrsm", "_dtrsv", "_dzasum",
    "_dznrm2", "_icamax", "_idamax", "_isamax", "_izamax", "_lsame_", "_sasum",
    "_saxpy", "_scasum", "_scnrm2", "_scopy", "_sgemm", "_sgemv", "_snrm2",
    "_sswap", "_strsm", "_strsv", "_xerbla_array__", "_zaxpy", "_zcopy", "_zgemm",
    "_zgemv", "_zswap", "_ztrsm", "_ztrsv",
)


def _binary_symbol_present(payload, literal: bytes, pattern) -> bool:
    # Native byte search skips large nonmatching regions; the original regex
    # still decides complete-token boundaries, including trailing underscores.
    offset = payload.find(literal)
    while offset >= 0:
        if pattern.match(payload, offset):
            return True
        offset = payload.find(literal, offset + 1)
    return False


def validate_macos_headless_runtime(root: Path) -> dict | None:
    """Audit every native image, keeping complete provider evidence on failure."""
    if platform.system() != "Darwin" and "darwin" not in str(root).lower():
        return None
    python_root = root / "python"
    gui_paths = [
        *python_root.glob("lib/tk*"), *python_root.glob("lib/tcl*"),
        *python_root.glob("lib/python*/tkinter"),
        *python_root.glob("lib/python*/site-packages/tkinter*"),
    ]
    violations = [{"file": p.relative_to(root).as_posix(), "reason": "headless Python required"}
                  for p in gui_paths]
    images = []
    # Match complete symbol tokens, including Fortran trailing underscores.
    # BLAS names alone are public mathematical routines; classify their provider.
    patterns = [(symbol, re.compile(rb"(?<![A-Za-z0-9_.$])" + re.escape(symbol.encode())
                                   + rb"_*(?![A-Za-z0-9_.$])"))
                for symbol in _MAC_APP_STORE_FORBIDDEN_SYMBOLS]
    magic = {bytes.fromhex(value) for value in (
        "feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            if stream.read(4) not in magic and path.suffix not in {".dylib", ".so", ".bundle"}:
                continue
            relative = path.relative_to(root).as_posix()
            raw_symbols = []
            if path.stat().st_size:
                with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as payload:
                    for symbol, pattern in patterns:
                        if _binary_symbol_present(payload, symbol.encode(), pattern):
                            raw_symbols.append(symbol)
                            if symbol == "_NSWindowDidOrderOnScreenNotification" or platform.system() != "Darwin":
                                violations.append({"file": relative, "reason": "forbidden symbol", "symbol": symbol})
            image = {"file": relative, "sha256": digest_file(path)}
            if platform.system() == "Darwin":
                for command in ("otool", "nm"):
                    flags = "-L" if command == "otool" else "-m"
                    result = subprocess.run([command, flags, relative], cwd=root, capture_output=True, text=True)
                    if result.returncode:
                        violations.append({"file": relative, "reason": f"{command} failed", "detail": result.stderr, "unclassifiedSymbols": raw_symbols})
                    if command == "otool":
                        image["loadCommands"] = result.stdout
                        for marker in ("Tk.framework", "Tcl.framework", "/opt/homebrew/", "/usr/local/opt/"):
                            if marker in result.stdout:
                                violations.append({"file": relative, "reason": "forbidden link", "link": marker})
                    else:
                        image["symbolFindings"] = []
                        for line in result.stdout.splitlines():
                            for symbol, pattern in patterns:
                                if not pattern.search(line.encode()):
                                    continue
                                imported = "(undefined)" in line
                                provider = re.search(r"\(from ([^)]+)\)", line)
                                provider = provider.group(1) if provider else None
                                image["symbolFindings"].append({
                                    "symbol": symbol, "kind": "import" if imported else "definition",
                                    "provider": provider, "detail": line.strip(),
                                })
                                if imported and (provider is None or provider in {
                                    "Accelerate", "vecLib", "libBLAS", "libLAPACK", "BLAS", "LAPACK",
                                } or symbol == "_NSWindowDidOrderOnScreenNotification"):
                                    violations.append({"file": relative, "reason": "deprecated Apple API import",
                                                       "symbol": symbol, "provider": provider})
            images.append(image)
    report = {"images": images, "violations": violations}
    (root / "macos-native-audit.json").write_text(json.dumps(report, indent=2) + "\n")
    if violations:
        raise ValueError("macOS semantic worker native audit failed: " + json.dumps(violations))
    return report


_PARSER_MODULES = {
    "project_document_quality.py",
    "project_office.py",
    "project_remote_docling.py",
    "source.py",
    "utils/exceptions.py",
    "utils/helpers.py",
    "utils/logging.py",
    "utils/progress_tracker.py",
}


def document_parser_digest(files: list[dict], dependency_files: set[str] | None = None,
                           console_script_files: set[str] | None = None) -> str:
    """Hash parser execution inputs, separately from the complete artifact inventory."""
    selected = []
    for item in files:
        path = item["path"]
        if console_script_files and path in console_script_files:
            continue
        # These installer records describe location/time, not import semantics.
        # METADATA, entry_points.txt and all actual dependency bytes remain inputs.
        if ".dist-info/" in path and path.rsplit(".dist-info/", 1)[1] in {
            "RECORD", "direct_url.json", "uv_cache.json",
        }:
            continue
        marker = "/site-packages/semantica/"
        if path in {"release.json", "size-reduction.json", "dependency-size-audit.json.gz"} or ("/site-packages/semantica-" in path and ".dist-info/" in path):
            continue
        if marker in path:
            relative = path.split(marker, 1)[1]
            if relative not in _PARSER_MODULES and not relative.startswith("parse/"):
                continue
        elif "/site-packages/" in path and dependency_files is not None and path not in dependency_files:
            continue
        selected.append([path, item["size"], item["sha256"]])
    if not selected:
        raise ValueError("bundle has no document parser inputs")
    payload = json.dumps(sorted(selected), ensure_ascii=False, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def parser_dependency_files(root: Path) -> set[str]:
    """Installed parser dependency closure, including native libraries and metadata."""
    from importlib import metadata
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    installed = {canonicalize_name(d.metadata["Name"]): d for d in metadata.distributions()}
    pending = ["docling-slim", "rapidocr", "blake3", "pandas"]
    # RapidOCR does not require an ORT distribution: the selected worker extra owns it.
    pending.extend(name for name in ("onnxruntime", "onnxruntime-gpu", "onnxruntime-directml") if name in installed)
    seen, files = set(), set()
    while pending:
        name = canonicalize_name(pending.pop())
        if name in seen:
            continue
        seen.add(name)
        distribution = installed.get(name)
        if distribution is None:
            raise ValueError(f"parser dependency is absent: {name}")
        for file in distribution.files or []:
            absolute = Path(distribution.locate_file(file)).resolve()
            if absolute.is_relative_to(root):
                files.add(absolute.relative_to(root).as_posix())
        # Keep installed optional dependencies as a conservative closure.
        for raw in distribution.requires or []:
            dependency = canonicalize_name(Requirement(raw).name)
            if dependency in installed:
                pending.append(dependency)
    return files


def parser_console_script_files(root: Path) -> set[str]:
    """Generated CLI wrappers unused by the isolated worker's library calls.

    Identify wrappers through installed entry-point metadata, never by dropping
    all bin files: Python interpreters and native tools are execution inputs.
    """
    from importlib import metadata
    protected = {"python", "python3", "pythonw", "ffprobe"}
    scripts = set()
    for distribution in metadata.distributions():
        # Wheels can declare script-files without entry_points (e.g. dill's
        # profiling CLI). Identify installed Python scripts from their RECORD
        # path and Python launcher; do not exclude arbitrary native bin tools.
        for file in distribution.files or []:
            candidate = Path(distribution.locate_file(file)).resolve()
            if candidate.parent not in {root / "python/bin", root / "python/Scripts"}:
                continue
            if candidate.name in protected or candidate.name.startswith("python") or not candidate.is_file():
                continue
            with candidate.open("rb") as stream:
                header = stream.read(512)
            first_line = header.split(b"\n", 1)[0]
            if ((first_line.startswith(b"#!") and b"python" in first_line)
                    or (header.startswith(b"#!/bin/sh\n'''exec' ")
                        and b"python" in header.split(b"\n", 2)[1])):
                scripts.add(candidate.relative_to(root).as_posix())
        for entry in distribution.entry_points:
            if entry.group not in {"console_scripts", "gui_scripts"}:
                continue
            name = entry.name
            if Path(name).name != name or name in protected or name.startswith("python"):
                continue
            candidates = [root / "python/bin" / name,
                          *(root / "python/Scripts" / (name + suffix)
                            for suffix in (".exe", "-script.py", "-script.pyw"))]
            for candidate in candidates:
                if candidate.is_file() and not candidate.is_symlink():
                    scripts.add(candidate.relative_to(root).as_posix())
    return scripts


def remove_generated_bytecode(root: Path) -> None:
    for path in root.rglob("*.pyc"):
        if "__pycache__" in path.relative_to(root).parts:
            path.unlink()


def audit_worker_dependencies(root: Path) -> dict:
    """Inventory installed payload without importing dependencies or inferring liveness.

    File totals count shared RECORD ownership once; distribution totals overlap
    when two distributions claim the same file. Only metadata and file sizes are
    read, never complete native libraries or model contents.
    """
    from importlib import metadata

    root = root.resolve()
    sites = [*root.glob("python/lib/python*/site-packages"), root / "python/Lib/site-packages"]
    owners, packages, paths = {}, {}, set()
    for site in sites:
        if not site.is_dir():
            continue
        for dist in metadata.distributions(path=[str(site)]):
            declared_name = dist.metadata.get("Name")
            if not declared_name or not dist.version:
                raise ValueError(f"installed distribution has invalid metadata in {site}")
            name = re.sub(r"[-_.]+", "-", declared_name).lower()
            if name in packages:
                raise ValueError(f"duplicate installed distribution: {name}")
            packages[name] = {"name": name, "version": dist.version, "bytes": 0,
                              "retainedBytes": 0, "categories": {}}
            for entry in dist.files or []:
                path = Path(os.path.abspath(dist.locate_file(entry)))
                if not path.is_relative_to(root):
                    raise ValueError(f"distribution RECORD escapes bundle: {name}: {entry}")
                if path.is_file():
                    owners.setdefault(path, set()).add(name)
                    paths.add(path)
        paths.update(path for path in site.rglob("*") if path.is_file())
    files, categories, total = [], {}, 0
    for path in sorted(paths):
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"dependency file escapes bundle: {path.relative_to(root)}")
        relative = path.relative_to(root)
        suffix = path.suffix.lower()
        if any(part.endswith(".dist-info") for part in relative.parts) or path.name.lower().startswith(("license", "copying", "notice")):
            category = "metadata-license"
        elif suffix in {".so", ".dylib", ".dll", ".pyd", ".exe"} or ".so." in path.name:
            category = "native"
        elif suffix == ".pyi" or path.name == "py.typed":
            category = "type-stub"
        elif suffix in {".h", ".hpp", ".c", ".cpp", ".pyx", ".pxd", ".a", ".lib", ".cmake"}:
            category = "build-input"
        elif suffix in {".py", ".pyc"}:
            category = "python"
        else:
            category = "data-other"
        size = path.stat().st_size
        names = sorted(owners.get(path, set()))
        files.append({"path": relative.as_posix(), "bytes": size, "category": category,
                      "owners": names, "retained": True})
        total += size
        bucket = categories.setdefault(category, {"bytes": 0, "files": 0})
        bucket["bytes"] += size
        bucket["files"] += 1
        for name in names:
            package = packages[name]
            package["bytes"] += size
            package["retainedBytes"] += size
            package["categories"][category] = package["categories"].get(category, 0) + size
    return {"measurementStage": "runtime-prune-before-symbol-stripping-and-bytecode-cleanup",
            "distributionCount": len(packages),
            "thirdPartyDistributionCount": len(set(packages) - {"semantica"}),
            "bytes": total, "retainedBytes": total, "categories": categories,
            "distributions": [packages[name] for name in sorted(packages)], "files": files}


def _worker_transformers_model_candidates(root: Path, sites: list[Path], audit: dict) -> list[Path]:
    """Preflight the fixed offline worker's dynamic model closure before mutation.

    This does not change the general-purpose Semantica wheel. Auto dispatch,
    RT-DETR's shared backbone and EncoderDecoderConfig are runtime dependencies
    of the installed Heron layout model, including lazy Transformers imports.
    """
    packages = [site / "transformers" for site in sites if (site / "transformers").exists()]
    if not packages:
        return []
    versions = [item["version"] for item in audit["distributions"] if item["name"] == "transformers"]
    if versions != ["5.25.0"] or len(packages) != 1:
        raise ValueError("Transformers worker model closure requires one installed distribution at 5.25.0")
    config_path = root / "models/docling-project--docling-layout-heron/config.json"
    if not config_path.is_file() or config_path.stat().st_size > 1024 * 1024:
        raise ValueError("Transformers worker layout configuration is missing or oversized")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("Transformers worker layout configuration is invalid") from error
    if (not isinstance(config, dict) or config.get("model_type") != "rt_detr_v2"
            or config.get("architectures") != ["RTDetrV2ForObjectDetection"]
            or not isinstance(config.get("backbone_config"), dict)
            or config["backbone_config"].get("model_type") != "rt_detr_resnet"):
        raise ValueError("Transformers worker layout model is outside the audited RT-DETR V2 closure")
    models = packages[0] / "models"
    keep = {"auto", "rt_detr", "rt_detr_v2", "encoder_decoder"}
    for name in sorted(keep):
        if not (models / name / "__init__.py").is_file():
            raise ValueError(f"Transformers worker model dependency is missing: {name}")
    return [path for path in sorted(models.iterdir())
            if path.is_dir() and path.name not in keep
            and not any(entry.name.lower().startswith(("license", "copying", "notice"))
                        for entry in path.rglob("*"))]


def worker_test_suite_paths(root: Path) -> list[Path]:
    """Locate reviewed test-only payload; never infer liveness from `test_` alone.

    Torch's test_operators, testing comparisons/logging/FakeStore and NumPy's
    testing helpers are imported by inference. SciPy's stats/*_test.py implement
    statistical tests. Those runtime modules and all distribution notices stay.
    """
    sites = [*root.glob("python/lib/python*/site-packages"), root / "python/Lib/site-packages"]
    paths = set()
    for site in sites:
        if not site.is_dir():
            continue
        paths.update(path for path in site.rglob("*")
                     if path.is_dir() and path.name == "tests"
                     and not any(part.endswith(".dist-info") for part in path.relative_to(site).parts))
        # These are suite launchers, fixtures and regression cases, rather than
        # the shared testing namespaces imported by scientific runtime modules.
        for name in (
            "joblib/test", "sniffio/_tests", "accelerate/test_utils", "annotated_types/test_cases.py",
            "torch/_dynamo/test_case.py", "torch/_dynamo/test_minifier_common.py",
            "torch/_dynamo/test_dont_skip_tracing_functions.py", "torch/_inductor/test_case.py",
            "torch/utils/benchmark/examples/spectral_ops_fuzz_test.py",
            "torch/testing/_internal/distributed/ddp_under_dist_autograd_test.py",
            "torch/testing/_internal/distributed/distributed_test.py",
            "torch/testing/_internal/distributed/_shard",
            "torch/testing/_internal/distributed/nn", "torch/testing/_internal/distributed/rpc",
        ):
            path = site / name
            if path.exists():
                paths.add(path)
        for name in ("scipy/_lib/_test_ccallback", "scipy/_lib/_test_deprecation_call",
                     "scipy/_lib/_test_deprecation_def", "scipy/integrate/_test_multivariate",
                     "scipy/special/_test_internal"):
            paths.update(path for path in site.glob(name + ".*")
                         if path.is_file() and path.suffix.lower() in {".so", ".pyd", ".dll", ".dylib"})
    return sorted(paths, key=lambda path: (len(path.parts), path.as_posix()))


def prune_worker_runtime(root: Path) -> dict:
    """Prune reviewed development files and unused fixed-worker model modules."""
    audit = audit_worker_dependencies(root)
    python = root / "python"
    candidates = [python / "include", python / "lib/pkgconfig",
                  *python.glob("lib/python*/config-*"),
                  *(python / "lib").glob("libpython*.a"),
                  *python.glob("libs/python*.lib")]
    stdlibs = [*python.glob("lib/python*"), python / "Lib"]
    development_reasons = {}
    for stdlib in stdlibs:
        candidates.extend(stdlib / name for name in ("ensurepip", "idlelib", "turtledemo", "test"))
    sites = [stdlib / "site-packages" for stdlib in stdlibs if stdlib.is_dir()]
    # Validate the entire model closure before deleting even unrelated headers.
    for path in _worker_transformers_model_candidates(root, sites, audit):
        candidates.append(path)
        development_reasons[path] = "unused-worker-transformers-model"
    for path in worker_test_suite_paths(root):
        candidates.append(path)
        development_reasons[path] = "test-suite"
    for site in sites:
        # Workers execute prebuilt extensions; SDK headers and link archives are
        # not loader inputs. Keep shared libraries, metadata and license trees.
        candidates.extend(site / name for name in (
            "torch/include", "torch/share/cmake", "numpy/_core/include",
            "numpy/_core/lib/libnpymath.a", "numpy/random/lib/libnpyrandom.a",
            "pymupdf/mupdf-devel",
        ))
        # No worker/dependency consumer uses Haar object detection. Preserve the
        # data module and every other resource, including OCR weights/fonts.
        candidates.extend(sorted((site / "cv2/data").glob("haarcascade_*.xml")))
        # These prebuilt wheels execute Python/native modules, not type-checker
        # stubs or Cython build inputs. Leave other packages and JIT templates alone.
        for package in ("torch", "numpy", "scipy", "pandas", "sklearn", "cv2", "lxml", "uvloop",
                        "httptools", "markupsafe", "websockets", "tokenizers", "pyoxigraph", "pydantic_core"):
            for path in sorted((site / package).rglob("*")):
                if not path.is_file() or any(
                    part.lower().startswith(("license", "copying", "notice"))
                    for part in path.relative_to(site).parts
                ):
                    continue
                reason = None
                if path.suffix == ".pyi":
                    reason = "type-checker-stub"
                elif package in {"numpy", "scipy", "pandas", "sklearn", "lxml", "uvloop", "httptools"} and (
                    path.suffix in {".pyx", ".pxd", ".pxi"}
                    or package == "lxml" and path.suffix == ".h"
                ):
                    reason = "precompiled-extension-source"
                elif package == "sklearn" and (
                    path.name.endswith((".pyx.tp", ".pxd.tp", ".pxi.tp", ".c.tp", ".cpp.tp", ".h.tp"))
                    or path.relative_to(site / package).parts[:2] in {("svm", "src"), ("utils", "src")}
                    and path.suffix in {".c", ".cpp", ".h"}
                ):
                    reason = "precompiled-extension-source"
                elif path.relative_to(site).as_posix() in {"markupsafe/_speedups.c", "websockets/speedups.c"}:
                    reason = "precompiled-extension-source"
                if reason:
                    candidates.append(path)
                    development_reasons[path] = reason
        for name in ("protoc", "protoc.exe", "protoc-3.13.0.0"):
            path = site / "torch/bin" / name
            candidates.append(path)
            development_reasons[path] = "build-only-protobuf-compiler"
    removed, total = [], 0
    for path in candidates:
        if not path.exists():
            continue
        if path.is_dir():
            size = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
            shutil.rmtree(path)
        else:
            size = path.stat().st_size
            path.unlink()
        relative = path.relative_to(root).as_posix()
        reason = development_reasons.get(path) or ("unused-opencv-haar-cascade" if "/cv2/data/haarcascade_" in relative
                  else "test-suite" if "tests" in path.parts else "development-input")
        removed.append({"path": relative, "bytes": size, "reason": reason})
        total += size
    packages = {item["name"]: item for item in audit["distributions"]}
    reasons = {item["path"]: item["reason"] for item in removed}
    for item in audit["files"]:
        path = Path(item["path"])
        for ancestor in (path, *path.parents):
            reason = reasons.get(ancestor.as_posix())
            if reason:
                item.update(retained=False, removalReason=reason)
                audit["retainedBytes"] -= item["bytes"]
                for name in item["owners"]:
                    packages[name]["retainedBytes"] -= item["bytes"]
                break
    return {"bytesRemoved": total, "removedPaths": removed, "dependencyAudit": audit}


def strip_macos_runtime_symbols(root: Path) -> dict:
    """Strip local/debug symbols while preserving exports and re-signing each image."""
    if platform.system() != "Darwin":
        return {"bytesRemoved": 0, "images": []}
    images, total = [], 0
    magic = {bytes.fromhex(value) for value in (
        "feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}
    for image in sorted((root / "python").rglob("*")):
        if not image.is_file() or image.is_symlink():
            continue
        with image.open("rb") as stream:
            if stream.read(4) not in magic:
                continue
        before = image.stat().st_size
        subprocess.run(["strip", "-S", "-x", str(image)], capture_output=True, text=True, check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", str(image)], capture_output=True, text=True, check=True)
        saved = before - image.stat().st_size
        total += saved
        images.append({"path": image.relative_to(root).as_posix(), "bytesRemoved": saved})
    return {"bytesRemoved": total, "images": images}


def prune_worker_models(root: Path) -> None:
    """Keep ACCURATE tables and one canonical copy of identical OCR weights."""
    models = root / "models"
    tableformer = models / "docling-project--docling-models/model_artifacts/tableformer"
    ocr_names = (
        "PP-OCRv6_det_small.onnx",
        "PP-OCRv6_rec_small.onnx",
        "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
    )
    required = [tableformer / "accurate" / name for name in (
        "tableformer_accurate.safetensors", "tm_config.json",
    )] + [models / "RapidOcr" / name for name in ocr_names]
    for path in required:
        if not path.is_file():
            raise ValueError(f"required offline model is absent: {path.relative_to(root)}")
    fast = tableformer / "fast"
    if fast.exists():
        shutil.rmtree(fast)
    for pattern in ("lib/python*/site-packages/rapidocr/models", "Lib/site-packages/rapidocr/models"):
        for directory in (root / "python").glob(pattern):
            for name in ocr_names:
                duplicate = directory / name
                if duplicate.is_file() and digest_file(duplicate) == digest_file(models / "RapidOcr" / name):
                    duplicate.unlink()


def validate_pdf_runtime_files(paths) -> None:
    """Reject transitive PDFium packages and native payloads on every platform."""
    prohibited = [path for path in paths if any(
        "pdfium" in part.lower() for part in Path(path).parts
    )]
    if prohibited:
        raise ValueError(f"PDFium runtime is prohibited: {prohibited[:10]}")


def verify_bundle_inventory(root: Path, manifest: dict) -> None:
    """Verify that the bundle contains exactly the immutable manifest files."""
    expected = {item["path"]: item for item in manifest["files"]}
    if len(expected) != len(manifest["files"]):
        raise ValueError("bundle manifest contains duplicate file paths")

    def inventory() -> dict[str, Path]:
        files = {}
        for item in root.rglob("*"):
            if item.is_symlink():
                raise ValueError(f"bundle contains a symlink: {item.relative_to(root).as_posix()}")
            if item.is_file() and item != root / "manifest.json":
                files[item.relative_to(root).as_posix()] = item
        return files

    actual = inventory()
    validate_pdf_runtime_files(actual)
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    if missing or extra:
        raise ValueError(f"bundle inventory differs from manifest: missing={missing[:10]}, extra={extra[:10]}")
    for relative, item in expected.items():
        path = actual[relative]
        if path.stat().st_size != item["size"] or digest_file(path) != item["sha256"]:
            raise ValueError(f"bundle file differs from manifest: {relative}")


def build_office_bundle(*, office_root: Path, office_receipt: Path, output: Path, target: str) -> dict:
    if output.exists():
        raise ValueError("Office bundle output must not already exist")
    release = json.loads(office_receipt.read_text(encoding="utf-8"))
    executable = release.get("executable")
    if not isinstance(executable, str) or not (office_root / executable).is_file():
        raise ValueError("Office receipt does not identify an immutable executable")
    shutil.copytree(office_root, output / "office", symlinks=False)
    shutil.copy2(office_receipt, output / "office-release.json")
    files = []
    for item in sorted(output.rglob("*"), key=lambda path: path.relative_to(output).as_posix()):
        if item.is_symlink():
            target_path = item.resolve(strict=True)
            item.unlink()
            shutil.copytree(target_path, item, symlinks=False) if target_path.is_dir() else shutil.copy2(target_path, item)
        if item.is_file():
            files.append({"path": item.relative_to(output).as_posix(), "size": item.stat().st_size, "sha256": digest_file(item)})
    manifest = {
        "protocol": "ontoscience.semantica-office-bundle.v1",
        "target": target,
        "version": release["version"],
        "executable": executable,
        "files": files,
    }
    descriptor = [manifest["protocol"], target, manifest["version"], executable,
                  [[item["path"], item["size"], item["sha256"]] for item in files]]
    manifest["artifactDigest"] = "sha256:" + hashlib.sha256(json.dumps(descriptor, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify_bundle_inventory(output, manifest)
    return manifest


def macos_native_wheels(directory: Path) -> list[Path]:
    receipt = directory / "native-deps-release.json"
    if not receipt.is_file():
        raise ValueError("macOS native dependency receipt is required")
    files = json.loads(receipt.read_text())["files"]
    wheels = []
    packages = set()
    for item in files:
        name = item["path"]
        if Path(name).name != name or not name.endswith(".whl"):
            raise ValueError("invalid macOS native wheel path")
        path = directory / name
        if path.is_symlink() or not path.is_file() or digest_file(path) != "sha256:" + item["sha256"]:
            raise ValueError(f"macOS native wheel digest mismatch: {name}")
        package = name.split("-", 1)[0]
        if package in packages:
            raise ValueError(f"duplicate macOS native package: {package}")
        packages.add(package)
        wheels.append(path.resolve())
    if packages != {"numpy", "scipy", "torch", "torchvision", "opencv_python_headless"} or set(directory.glob("*.whl")) != {directory / p.name for p in wheels}:
        raise ValueError("macOS requires exactly the five qualified native wheels")
    return wheels


def build_bundle(*, python_root: Path, wheel: Path, models_root: Path, output: Path, uv: str, source_revision: str, acceleration: str = "cpu", office_root: Path | None = None, office_receipt: Path | None = None) -> dict:
    """Inputs are release artifacts, never a Semantica source checkout or venv."""
    if output.exists():
        raise ValueError("bundle output must not already exist")
    if wheel.suffix != ".whl" or not wheel.is_file():
        raise ValueError("an immutable Semantica wheel is required")
    if len(source_revision) != 40 or any(char not in "0123456789abcdef" for char in source_revision):
        raise ValueError("source revision must be a complete Git commit")
    if (python_root / "pyvenv.cfg").exists():
        raise ValueError("a relocatable CPython distribution is required, not a venv")
    python_name = "python.exe" if os.name == "nt" else "bin/python3"
    if not (python_root / python_name).is_file():
        raise ValueError("CPython distribution has no interpreter")
    if (office_root is None) != (office_receipt is None):
        raise ValueError("office_root and office_receipt must be provided together")
    if office_root is not None and office_receipt is not None:
        office_release = json.loads(office_receipt.read_text(encoding="utf-8"))
        if not (office_root / office_release["executable"]).is_file():
            raise ValueError("the dedicated Office adapter requires its immutable executable")
    model_names = ("RapidOcr", "docling-project--docling-layout-heron", "docling-project--docling-models")
    for name in model_names:
        if not (models_root / name).is_dir():
            raise ValueError(f"required offline Docling model is absent: {name}")
    shutil.copytree(python_root, output / "python", symlinks=False)
    runtime_receipt = python_root.parent / "python-release.json"
    python_runtime = None
    if runtime_receipt.is_file():
        python_runtime = json.loads(runtime_receipt.read_text(encoding="utf-8"))
        shutil.copy2(runtime_receipt, output / "python-release.json")
    if office_root is not None and office_receipt is not None:
        shutil.copytree(office_root, output / "office", symlinks=False)
        shutil.copy2(office_receipt, output / "office-release.json")
    python = output / "python" / python_name
    # This interpreter is our private copy, not the managed source distribution.
    extra = {"cpu": "semantic-worker", "cuda": "semantic-worker-cuda", "directml": "semantic-worker-directml"}[acceleration]
    # Install the immutable wheel separately, then install the exact platform
    # lock.  A constraint file can still allow a transitive dependency to
    # select a different distribution name (for example opencv-python when
    # the lock intentionally carries opencv-python-headless), so resolving the
    # wheel's extras directly is not sufficient for a release artifact.
    subprocess.run([uv, "pip", "install", "--python", str(python), "--system",
                    "--break-system-packages", "--no-deps", str(wheel.resolve())], check=True)
    constraint = os.environ.get("UV_CONSTRAINT")
    if not constraint:
        raise ValueError("UV_CONSTRAINT must point to the immutable runtime lock")
    install_args = [uv, "pip", "install", "--python", str(python), "--system",
                    "--break-system-packages", "--no-deps", "--requirement", constraint]
    if os.environ.get("SEMANTICA_MACOS_HEADLESS") == "1":
        native_deps = os.environ.get("SEMANTICA_MACOS_NATIVE_DEPS")
        if not native_deps:
            raise ValueError("qualified macOS native dependency receipt is required")
        directory = Path(native_deps)
        # Direct wheel requirements force these exact inputs during resolution.
        install_args.extend(str(path) for path in macos_native_wheels(directory))
        shutil.copy2(directory / "native-deps-release.json", output / "native-deps-release.json")
    subprocess.run(install_args, check=True)
    packages = subprocess.run([str(python), "-I", "-B", "-c",
        "import importlib.metadata as m, json; print(json.dumps(sorted((d.metadata['Name'], d.version) for d in m.distributions())))"],
        capture_output=True, text=True, check=True)
    capabilities = subprocess.run([str(python), "-I", "-B", "-c",
        "import json; from semantica.bundle import acceleration_inventory; print(json.dumps(acceleration_inventory()))"],
        capture_output=True, text=True, check=True)
    validate_pdf_runtime_files(path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file())
    inventory = json.loads(capabilities.stdout)
    validate_acceleration_profile(acceleration, inventory, json.loads(packages.stdout))
    (output / "release.json").write_text(json.dumps({
        "sourceRevision": source_revision, "wheel": wheel.name, "wheelDigest": digest_file(wheel),
        "packages": json.loads(packages.stdout),
        "pythonRuntime": python_runtime,
        "accelerationProfile": acceleration,
        "accelerationCapabilities": inventory,
    }, indent=2) + "\n", encoding="utf-8")
    for name in model_names:
        shutil.copytree(models_root / name, output / "models" / name, symlinks=False,
                        ignore=shutil.ignore_patterns(".cache", ".git"))
    prune_worker_models(output)
    size_reduction = {"runtimePrune": prune_worker_runtime(output)}
    audit = size_reduction["runtimePrune"].pop("dependencyAudit")
    # Keep complete build evidence without adding megabytes of JSON to the App.
    (output / "dependency-size-audit.json.gz").write_bytes(gzip.compress(
        json.dumps(audit, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), mtime=0))
    if platform.system() == "Darwin":
        size_reduction["nativeSymbols"] = strip_macos_runtime_symbols(output)
    (output / "size-reduction.json").write_text(json.dumps(size_reduction, indent=2) + "\n")
    validate_macos_headless_runtime(output)
    return seal_bundle_inventory(output)


def seal_bundle_inventory(output: Path) -> dict:
    """Inventory a fully assembled private bundle using the canonical recipe."""
    output = output.resolve()
    python_name = "python.exe" if os.name == "nt" else "bin/python3"
    python = output / "python" / python_name
    # CPython -I removes ambient Python paths; -B keeps the immutable tree clean.
    probe = subprocess.run([str(python), "-I", "-B", "-c",
        "import json; from semantica.semantic_artifact_schema import build_request_json_schema; print(json.dumps(build_request_json_schema(), sort_keys=True, separators=(',', ':')))"],
        capture_output=True, text=True, check=True)
    schema_digest = "sha256:" + hashlib.sha256(probe.stdout.strip().encode()).hexdigest()
    manifest = {
        "protocol": "ontoscience.semantica-bundle.v1",
        "pythonPath": f"python/{python_name}",
        "schemaDigest": schema_digest,
        "worker": {"path": f"python/{python_name}", "args": ["-I", "-B", "-m", "semantica.semantic_worker"]},
        "queryWorker": {"path": f"python/{python_name}", "args": ["-I", "-B", "-m", "semantica.semantic_query_worker"]},
        "mediaTypes": {
            "document-representation": "application/vnd.semantica.document-representation+json",
        },
        "files": [],
    }
    # Installed console scripts are not worker entrypoints. Dereference any
    # package symlinks so the complete runtime is contained in this artifact.
    for item in output.rglob("*"):
        if item.is_symlink():
            target = item.resolve(strict=True)
            item.unlink()
            if target.is_dir():
                shutil.copytree(target, item, symlinks=False)
            else:
                shutil.copy2(target, item)
    remove_generated_bytecode(output)
    for item in sorted(output.rglob("*"), key=lambda path: path.relative_to(output).as_posix()):
        if item.is_file() and item != output / "manifest.json":
            manifest["files"].append({"path": item.relative_to(output).as_posix(), "size": item.stat().st_size, "sha256": digest_file(item)})
    closure = subprocess.run([str(python), "-I", "-B", "-c",
        "import json,sys; from pathlib import Path; from semantica.bundle import parser_dependency_files,parser_console_script_files; "
        "root=Path(sys.argv[1]).resolve(); print(json.dumps(dict(dependencies=sorted(parser_dependency_files(root)),"
        "scripts=sorted(parser_console_script_files(root)))))", str(output)],
        capture_output=True, text=True, check=True)
    parser_inputs = json.loads(closure.stdout)
    manifest["documentParserDigest"] = document_parser_digest(manifest["files"],
        set(parser_inputs["dependencies"]), set(parser_inputs["scripts"]))
    descriptor = [manifest["protocol"], schema_digest, manifest["documentParserDigest"], manifest["pythonPath"],
                  [manifest["worker"]["path"], manifest["worker"]["args"]],
                  [manifest["queryWorker"]["path"], manifest["queryWorker"]["args"]],
                  sorted([key, value] for key, value in manifest["mediaTypes"].items()),
                  [[item["path"], item["size"], item["sha256"]] for item in manifest["files"]]]
    manifest["artifactDigest"] = "sha256:" + hashlib.sha256(json.dumps(descriptor, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify_bundle_inventory(output, manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-root", required=True, type=Path)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--models-root", required=True, type=Path)
    parser.add_argument("--office-root", type=Path)
    parser.add_argument("--office-receipt", type=Path)
    parser.add_argument("--office-output", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--acceleration", choices=["cpu", "cuda", "directml"], default="cpu")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--source-revision", required=True)
    args = parser.parse_args()
    values = vars(args)
    office_output = values.pop("office_output")
    target = values.pop("target")
    office_root = values.pop("office_root")
    office_receipt = values.pop("office_receipt")
    manifest = build_bundle(**values)
    result = {"artifactDigest": manifest["artifactDigest"], "files": len(manifest["files"])}
    if office_output is not None:
        if office_root is None or office_receipt is None or not target:
            raise ValueError("Office output requires office inputs and target")
        office_manifest = build_office_bundle(office_root=office_root, office_receipt=office_receipt, output=office_output, target=target)
        result["officeArtifactDigest"] = office_manifest["artifactDigest"]
    print(json.dumps(result))


if __name__ == "__main__":
    main()
