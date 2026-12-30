from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

from semantica.bundle import (
    document_parser_digest,
    digest_file,
    remove_generated_bytecode,
    verify_bundle_inventory,
    acceleration_inventory,
    validate_acceleration_profile,
    parser_dependency_files,
    validate_macos_headless_runtime,
)


def test_bundle_sealing_is_idempotent_and_never_inventories_its_own_manifest(tmp_path, monkeypatch):
    import json
    import semantica.bundle as bundle

    runtime = tmp_path / "python/bin/python3"
    runtime.parent.mkdir(parents=True)
    runtime.write_bytes(b"private runtime")
    (tmp_path / "manifest.json").write_text("previous inventory")

    def probe(command, **kwargs):
        if "build_request_json_schema" in command[-1]:
            return SimpleNamespace(stdout='{"schema": "current"}')
        return SimpleNamespace(stdout=json.dumps({"dependencies": [], "scripts": []}))

    monkeypatch.setattr(bundle.subprocess, "run", probe)
    first = bundle.seal_bundle_inventory(tmp_path)
    second = bundle.seal_bundle_inventory(tmp_path)
    assert first == second
    assert [item["path"] for item in second["files"]] == ["python/bin/python3"]
    bundle.verify_bundle_inventory(tmp_path, second)


@pytest.mark.parametrize("site_packages", ["lib/python3.12/site-packages", "Lib/site-packages"])
def test_worker_model_pruning_removes_only_unused_and_identical_models(tmp_path, site_packages):
    from semantica.bundle import prune_worker_models

    model_root = tmp_path / "models"
    table = model_root / "docling-project--docling-models/model_artifacts/tableformer"
    files = {
        table / "fast/tableformer_fast.safetensors": b"unused fast weights",
        table / "accurate/tableformer_accurate.safetensors": b"accurate weights",
        table / "accurate/tm_config.json": b"{}",
        model_root / "RapidOcr/PP-OCRv6_det_small.onnx": b"detector",
        model_root / "RapidOcr/PP-OCRv6_rec_small.onnx": b"recognizer",
        model_root / "RapidOcr/ch_ppocr_mobile_v2.0_cls_mobile.onnx": b"classifier",
        model_root / "RapidOcr/fonts/FZYTK.TTF": b"font",
    }
    package = tmp_path / "python" / site_packages / "rapidocr/models"
    files.update({
        package / "PP-OCRv6_det_small.onnx": b"detector",
        package / "PP-OCRv6_rec_small.onnx": b"different recognizer",
        package / "another_model.onnx": b"keep",
        tmp_path / "python/include/header.h": b"keep header",
        tmp_path / "python" / site_packages / "numpy/tests/test_sample.py": b"keep test",
    })
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    prune_worker_models(tmp_path)
    prune_worker_models(tmp_path)  # Repeating the native step is harmless.
    assert not (table / "fast").exists()
    assert not (package / "PP-OCRv6_det_small.onnx").exists()
    for path, content in files.items():
        if path != package / "PP-OCRv6_det_small.onnx" and "fast" not in path.parts:
            assert path.read_bytes() == content


def test_worker_model_pruning_rejects_missing_canonical_weights_before_deletion(tmp_path):
    from semantica.bundle import prune_worker_models

    fast = tmp_path / "models/docling-project--docling-models/model_artifacts/tableformer/fast/model.bin"
    fast.parent.mkdir(parents=True)
    fast.write_bytes(b"keep until inputs are valid")
    with pytest.raises(ValueError, match="required offline model"):
        prune_worker_models(tmp_path)
    assert fast.is_file()


def test_parser_dependency_closure_tracks_selected_ort_without_rapidocr_requirement(tmp_path, monkeypatch):
    from importlib import metadata
    distributions = [SimpleNamespace(metadata={"Name": name}, requires=[],
        files=[Path(f"{name}/runtime.bin")], locate_file=lambda file: tmp_path / file)
        for name in ("docling-slim", "rapidocr", "blake3", "pandas", "onnxruntime-gpu")]
    monkeypatch.setattr(metadata, "distributions", lambda: distributions)
    assert {"onnxruntime-gpu/runtime.bin", "docling-slim/runtime.bin"} <= parser_dependency_files(tmp_path)


def test_acceleration_inventory_does_not_confuse_build_with_available_hardware(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        __version__="test-cuda-build", version=SimpleNamespace(cuda="13.0"),
        cuda=SimpleNamespace(is_available=lambda: False, device_count=lambda: 0),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False, is_built=lambda: True)),
    ))
    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(
        __version__="test-ort", get_available_providers=lambda: ["CPUExecutionProvider"],
    ))
    evidence = acceleration_inventory()
    assert evidence["torch"]["cudaBuild"] == "13.0"
    assert evidence["torch"]["cudaAvailable"] is False
    assert evidence["torch"]["mpsBuilt"] is True
    assert evidence["torch"]["mpsAvailable"] is False
    assert evidence["onnxruntime"]["availableProviders"] == ["CPUExecutionProvider"]
    assert "gpuValidated" not in evidence


def test_cuda_bundle_validation_does_not_require_gpu_on_build_host():
    inventory = {"platform": "Linux", "torch": {"cudaBuild": "13.0", "cudaAvailable": False},
        "onnxruntime": {"availableProviders": ["CUDAExecutionProvider", "CPUExecutionProvider"]}}
    validate_acceleration_profile("cuda", inventory, [("onnxruntime-gpu", "1.31.0")])
    with pytest.raises(ValueError, match="exactly"):
        validate_acceleration_profile("cuda", inventory, [("onnxruntime-gpu", "1.31.0"), ("onnxruntime", "1.30.0")])
    inventory["torch"]["cudaBuild"] = None
    with pytest.raises(ValueError, match="CUDA Torch"):
        validate_acceleration_profile("cuda", inventory, [("onnxruntime-gpu", "1.31.0")])


def test_directml_bundle_requires_windows_and_real_provider():
    inventory = {"platform": "Windows", "onnxruntime": {"availableProviders": ["DmlExecutionProvider", "CPUExecutionProvider"]}}
    validate_acceleration_profile("directml", inventory, [("onnxruntime-directml", "1.24.4")])
    inventory["platform"] = "Linux"
    with pytest.raises(ValueError, match="Windows"):
        validate_acceleration_profile("directml", inventory, [("onnxruntime-directml", "1.24.4")])


def test_macos_runtime_rejects_gui_python_and_forbidden_symbols(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(bundle.subprocess, 'run', lambda *args, **kwargs:
                        SimpleNamespace(returncode=0, stdout='', stderr=''))
    (tmp_path / "python/lib/tk8.6").mkdir(parents=True)
    with pytest.raises(ValueError, match="headless Python"):
        validate_macos_headless_runtime(tmp_path)

    import shutil
    shutil.rmtree(tmp_path / "python/lib/tk8.6")
    native = tmp_path / "python/lib/libpython3.12.dylib"
    native.parent.mkdir(parents=True, exist_ok=True)
    native.write_bytes(b"_NSWindowDidOrderOnScreenNotification")
    with pytest.raises(ValueError, match="_NSWindowDidOrderOnScreenNotification"):
        validate_macos_headless_runtime(tmp_path)


def manifest_for(path: Path) -> dict:
    return {"files": [{"path": path.name, "size": path.stat().st_size, "sha256": digest_file(path)}]}


def test_bundle_inventory_prunes_install_but_rejects_runtime_bytecode(tmp_path: Path):
    tracked = tmp_path / "runtime.bin"
    tracked.write_bytes(b"runtime")
    bytecode = tmp_path / "python/lib/__pycache__/generated.cpython-312.pyc"
    bytecode.parent.mkdir(parents=True)
    bytecode.write_bytes(b"installed")

    remove_generated_bytecode(tmp_path)
    manifest = manifest_for(tracked)
    bytecode.write_bytes(b"generated at runtime")
    with pytest.raises(ValueError, match="extra=.*generated.cpython-312.pyc"):
        verify_bundle_inventory(tmp_path, manifest)

    assert bytecode.exists()


def test_post_acceptance_inventory_rejects_other_untracked_files(tmp_path: Path):
    tracked = tmp_path / "runtime.bin"
    tracked.write_bytes(b"runtime")
    (tmp_path / "unexpected.cache").write_bytes(b"generated")

    with pytest.raises(ValueError, match="extra=.*unexpected.cache"):
        verify_bundle_inventory(tmp_path, manifest_for(tracked))


def test_post_acceptance_inventory_rejects_changed_manifest_file(tmp_path: Path):
    tracked = tmp_path / "runtime.bin"
    tracked.write_bytes(b"runtime")
    manifest = manifest_for(tracked)
    tracked.write_bytes(b"changed")

    with pytest.raises(ValueError, match="runtime.bin"):
        verify_bundle_inventory(tmp_path, manifest)


def test_document_parser_digest_ignores_extraction_code_but_tracks_parser_inputs():
    files = [
        {"path": "models/layout/model.bin", "size": 1, "sha256": "sha256:" + "1" * 64},
        {"path": "python/lib/site-packages/docling/core.py", "size": 2, "sha256": "sha256:" + "2" * 64},
        {"path": "python/lib/site-packages/semantica/source.py", "size": 3, "sha256": "sha256:" + "3" * 64},
        {"path": "python/lib/site-packages/semantica/semantic_publication_builder.py", "size": 4, "sha256": "sha256:" + "4" * 64},
    ]
    original = document_parser_digest(files)
    extraction_only = [*files[:3], {**files[3], "sha256": "sha256:" + "5" * 64}]
    parser_change = [files[0], files[1], {**files[2], "sha256": "sha256:" + "6" * 64}, files[3]]

    assert document_parser_digest(extraction_only) == original
    assert document_parser_digest(parser_change) != original


def test_parser_digest_excludes_protocol_and_nonparser_dependencies():
    def item(name, digest):
        return {"path": "python/lib/site-packages/" + name, "size": 1, "sha256": digest}
    files = [item("semantica/source.py", "source"), item("docling/core.py", "parser"),
             item("semantica/semantic_worker.py", "protocol"), item("semantica/triplet_store/oxigraph_store.py", "knowledge"),
             item("openai/client.py", "llm")]
    closure = {files[1]["path"]}
    before = document_parser_digest(files, closure)
    changed = [dict(value) for value in files]
    for value in changed[2:]:
        value["sha256"] = "changed"
    assert document_parser_digest(changed, closure) == before
    changed[1]["sha256"] = "parser-changed"
    assert document_parser_digest(changed, closure) != before


@pytest.mark.parametrize("relative", [
    "python/lib/site-packages/docling-1.dist-info/RECORD",
    "python/lib/site-packages/docling-1.dist-info/direct_url.json",
    "python/lib/site-packages/docling-1.dist-info/uv_cache.json",
])
def test_parser_recipe_ignores_installation_location_and_time_metadata(relative):
    files = [{"path": "python/lib/site-packages/docling/core.py", "size": 4, "sha256": "runtime"},
             {"path": relative, "size": 10, "sha256": "installation-a"}]
    changed = [files[0], {**files[1], "size": 20, "sha256": "installation-b"}]
    assert document_parser_digest(files) == document_parser_digest(changed)


def test_parser_recipe_ignores_size_reduction_report():
    files = [{"path": "python/bin/python3", "size": 4, "sha256": "runtime"},
             {"path": "size-reduction.json", "size": 10, "sha256": "report-a"}]
    changed = [files[0], {**files[1], "size": 20, "sha256": "report-b"}]
    assert document_parser_digest(files) == document_parser_digest(changed)


@pytest.mark.parametrize("script", ["python/bin/docling", "python/Scripts/docling.exe"])
def test_parser_recipe_ignores_only_declared_unused_console_wrappers(script):
    files = [{"path": "python/bin/python3", "size": 4, "sha256": "interpreter"},
             {"path": script, "size": 10, "sha256": "staging-path-a"},
             {"path": "python/bin/ffprobe", "size": 4, "sha256": "media-tool"}]
    changed = [files[0], {**files[1], "sha256": "staging-path-b"}, files[2]]
    assert document_parser_digest(files, console_script_files={script}) == document_parser_digest(changed, console_script_files={script})
    assert document_parser_digest(files) != document_parser_digest(changed)
    changed[2] = {**files[2], "sha256": "changed-media-tool"}
    assert document_parser_digest(files, console_script_files={script}) != document_parser_digest(changed, console_script_files={script})


@pytest.mark.parametrize("relative", [
    "python/bin/python3", "python/python.exe", "python/lib/python3.12/os.py",
    "python/lib/site-packages/docling/core.py", "python/lib/site-packages/docling-1.dist-info/METADATA",
    "python/lib/site-packages/docling-1.dist-info/entry_points.txt", "python/lib/site-packages/native/runtime.dylib",
    "models/layout/model.bin", "office/receipt.json", "office/soffice",
])
def test_parser_recipe_still_tracks_executed_bytes_dependencies_and_models(relative):
    files = [{"path": relative, "size": 4, "sha256": "before"}]
    assert document_parser_digest(files) != document_parser_digest([{**files[0], "sha256": "after"}])


@pytest.mark.parametrize("directory,suffix", [("bin", ""), ("Scripts", ".exe")])
def test_console_wrapper_selection_uses_entry_points_and_preserves_native_tools(tmp_path, monkeypatch, directory, suffix):
    from importlib import metadata
    from semantica.bundle import parser_console_script_files
    runtime = tmp_path / "python" / directory
    runtime.mkdir(parents=True)
    for name in ("docling", "python3", "python3.12", "ffprobe", "unregistered-tool"):
        (runtime / (name + suffix)).write_bytes(b"runtime")
    entries = [SimpleNamespace(group="console_scripts", name=name) for name in
               ("docling", "python3", "python3.12", "ffprobe")]
    entries.append(SimpleNamespace(group="other", name="unregistered-tool"))
    monkeypatch.setattr(metadata, "distributions", lambda: [SimpleNamespace(entry_points=entries, files=[])])
    assert parser_console_script_files(tmp_path) == {f"python/{directory}/docling{suffix}"}



def test_console_wrapper_selection_handles_wheel_script_files_without_dropping_native_tools(tmp_path, monkeypatch):
    from importlib import metadata
    from semantica.bundle import parser_console_script_files
    runtime = tmp_path / "python/bin"
    runtime.mkdir(parents=True)
    files = {"get_gprof": b"#!/bin/sh\n\'\'\'exec\' '/staging/python3' \"$0\" \"$@\"\n",
             "legacy-cli": b"#!/staging/python3\nimport sys\n", "native-tool": b"\x7fELF",
             "ffprobe": b"#!/staging/python3\nimport sys\n", "python3": b"binary"}
    for name, content in files.items():
        (runtime / name).write_bytes(content)
    wheel_scripts = ("get_objgraph", "mpire-dashboard", "pygrun", "undill", "vba_extract.py")
    for name in wheel_scripts:
        (runtime / name).write_bytes(files["get_gprof"])
    undeclared = runtime / "undeclared-python-cli"
    undeclared.write_bytes(files["legacy-cli"])
    escaped = tmp_path.parent / (tmp_path.name + "-outside")
    escaped.write_bytes(files["legacy-cli"])
    (runtime / "escape").symlink_to(escaped)
    distribution = SimpleNamespace(entry_points=[], files=[*files, *wheel_scripts, "escape"], locate_file=lambda name: runtime / name)
    monkeypatch.setattr(metadata, "distributions", lambda: [distribution])
    assert parser_console_script_files(tmp_path) == {"python/bin/" + name for name in ("get_gprof", "legacy-cli", *wheel_scripts)}


def test_macos_audit_includes_extensionless_interpreter_and_all_failures(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, 'system', lambda: 'Darwin')
    interpreter = tmp_path / 'python/bin/python3.12'
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b'\xcf\xfa\xed\xfe\0_NSWindowDidOrderOnScreenNotification\0')
    native = tmp_path / 'python/lib/runtime.so'
    native.parent.mkdir(parents=True)
    native.write_bytes(b'\0_ztrsv_\0')
    monkeypatch.setattr(bundle.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=' (undefined) external _ztrsv_ (from Accelerate)', stderr=''))
    with pytest.raises(ValueError) as failure:
        validate_macos_headless_runtime(tmp_path)
    assert 'python3.12' in str(failure.value)
    assert 'runtime.so' in str(failure.value)
    assert (tmp_path / 'macos-native-audit.json').is_file()


def test_macos_audit_distinguishes_namespaced_symbols_without_allowlisting(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, 'system', lambda: 'Darwin')
    native = tmp_path / 'namespaced.so'
    native.write_bytes(b'\0_scipy_caxpy_\0_scipy_cblas_dgemm\0_dgemm_.gemv_trans\0')
    monkeypatch.setattr(bundle.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout='', stderr=''))
    validate_macos_headless_runtime(tmp_path)
    native.write_bytes(b'\0_caxpy_\0')
    monkeypatch.setattr(bundle.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=' (undefined) external _caxpy_ (from Accelerate)', stderr=''))
    with pytest.raises(ValueError, match='_caxpy'):
        validate_macos_headless_runtime(tmp_path)


def test_macos_audit_preserves_inventory_after_relocation(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, 'system', lambda: 'Darwin')
    root = tmp_path / 'original'
    root.mkdir()
    (root / 'runtime.so').write_bytes(b'native fixture')

    def inspect(command, **kwargs):
        stdout = f'{command[-1]}:\n\t/usr/lib/libSystem.B.dylib\n' if command[0] == 'otool' else ''
        return SimpleNamespace(returncode=0, stdout=stdout, stderr='')

    monkeypatch.setattr(bundle.subprocess, 'run', inspect)
    validate_macos_headless_runtime(root)
    report = (root / 'macos-native-audit.json').read_bytes()
    manifest = {'files': [manifest_for(path)['files'][0] for path in root.iterdir()]}
    relocated = tmp_path / 'relocated'
    root.rename(relocated)
    validate_macos_headless_runtime(relocated)
    assert (relocated / 'macos-native-audit.json').read_bytes() == report
    verify_bundle_inventory(relocated, manifest)


def test_macos_native_inputs_reject_missing_or_modified_wheels(tmp_path):
    import json
    from semantica.bundle import macos_native_wheels
    with pytest.raises(ValueError, match='receipt'):
        macos_native_wheels(tmp_path)
    files = []
    for name in ('numpy', 'scipy', 'torch', 'torchvision', 'opencv_python_headless'):
        path = tmp_path / f'{name}-1.0-py3-none-any.whl'
        path.write_bytes(name.encode())
        files.append({'path': path.name, 'sha256': digest_file(path).removeprefix('sha256:')})
    (tmp_path / 'native-deps-release.json').write_text(json.dumps({'files': files}))
    assert len(macos_native_wheels(tmp_path)) == 5
    path.write_bytes(b'replaced')
    with pytest.raises(ValueError, match='digest'):
        macos_native_wheels(tmp_path)


def test_bundle_installs_only_the_complete_lock_without_dependency_resolution(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    python_root = tmp_path / 'input-python'
    (python_root / 'bin').mkdir(parents=True)
    (python_root / 'bin/python3').write_bytes(b'python')
    wheel = tmp_path / 'semantica-1-py3-none-any.whl'
    wheel.write_bytes(b'wheel')
    models = tmp_path / 'models'
    for name in ('RapidOcr', 'docling-project--docling-layout-heron', 'docling-project--docling-models'):
        (models / name).mkdir(parents=True)
    monkeypatch.setenv('UV_CONSTRAINT', str(tmp_path / 'runtime.lock'))
    monkeypatch.delenv('SEMANTICA_MACOS_HEADLESS', raising=False)

    class InstalledLock(Exception):
        pass

    def install(command, **kwargs):
        if '--requirement' in command:
            assert '--no-deps' in command, 'resolver may reintroduce deliberately excluded packages'
            raise InstalledLock

    monkeypatch.setattr(bundle.subprocess, 'run', install)
    with pytest.raises(InstalledLock):
        bundle.build_bundle(python_root=python_root, wheel=wheel, models_root=models,
                            output=tmp_path / 'bundle', uv='uv', source_revision='a' * 40)


@pytest.mark.parametrize('relative', [
    'python/lib/python3.12/site-packages/pypdfium2/__init__.py',
    'python/Lib/site-packages/pypdfium2_raw/bindings.py',
    'python/lib/libpdfium.dylib',
    'python/Lib/site-packages/pypdfium2-5.13.0.dist-info/METADATA',
])
def test_bundle_rejects_pdfium_even_with_a_valid_inventory(tmp_path, relative):
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(b'prohibited runtime')
    manifest = {'files': [{'path': relative, 'size': path.stat().st_size, 'sha256': digest_file(path)}]}
    with pytest.raises(ValueError, match='PDFium'):
        verify_bundle_inventory(tmp_path, manifest)


def test_macos_audit_distinguishes_local_blas_from_deprecated_apple_imports(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, 'system', lambda: 'Darwin')
    (tmp_path / 'runtime.so').write_bytes(b'\0_dgemm_\0_dgemm$NEWLAPACK\0')
    symbols = ['00000000 (__TEXT,__text) non-external _dgemm_',
               ' (undefined) external _dgemm$NEWLAPACK (from Accelerate)']

    def inspect(command, **kwargs):
        stdout = '\n'.join(symbols) if command[0] == 'nm' else '\t/System/Library/Frameworks/Accelerate.framework/Accelerate\n'
        return SimpleNamespace(returncode=0, stdout=stdout, stderr='')

    monkeypatch.setattr(bundle.subprocess, 'run', inspect)
    report = validate_macos_headless_runtime(tmp_path)
    assert report['images'][0]['symbolFindings'][0]['kind'] == 'definition'
    symbols.append(' (undefined) external _dgemm_ (from Accelerate)')
    with pytest.raises(ValueError, match='_dgemm'):
        validate_macos_headless_runtime(tmp_path)


def test_macos_audit_accepts_public_blas_from_bundled_openblas(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, 'system', lambda: 'Darwin')
    (tmp_path / 'runtime.so').write_bytes(b'\0_dgemm_\0')
    def inspect(command, **kwargs):
        stdout = (' (undefined) external _dgemm_ (from libopenblas)'
                  if command[0] == 'nm' else '\t@loader_path/libopenblas.dylib\n')
        return SimpleNamespace(returncode=0, stdout=stdout, stderr='')
    monkeypatch.setattr(bundle.subprocess, 'run', inspect)
    validate_macos_headless_runtime(tmp_path)


def test_worker_runtime_pruning_preserves_inference_and_metadata(tmp_path):
    from semantica.bundle import prune_worker_runtime
    files = {
        "python/include/Python.h": b"build header",
        "python/lib/python3.12/config-3.12-darwin/libpython3.12.a": b"static library",
        "python/lib/python3.12/site-packages/torch/include/ATen/ops.h": b"build header",
        "python/lib/python3.12/site-packages/torch/share/cmake/TorchConfig.cmake": b"build configuration",
        "python/lib/python3.12/site-packages/scipy/stats/tests/test_stats.py": b"test",
        "python/lib/python3.12/site-packages/pandas/tests/test_frame.py": b"test",
        "python/lib/python3.12/site-packages/vendor/tests/test_runtime.py": b"third-party suite",
        "python/lib/python3.12/site-packages/vendor/testing/runtime_helper.py": b"runtime helper",
        "python/lib/python3.12/site-packages/torch/lib/libtorch_cpu.dylib": b"runtime",
        "python/lib/python3.12/site-packages/scipy/_lib/_testutils.py": b"runtime import",
        "python/lib/python3.12/site-packages/torch/testing/_comparison.py": b"runtime import",
        "python/lib/python3.12/site-packages/pandas-1.dist-info/METADATA": b"Name: pandas\nVersion: 1\n",
        "models/model.safetensors": b"weights",
    }
    for name, data in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    report = prune_worker_runtime(tmp_path)
    removed_names = [
        "python/include/Python.h",
        "python/lib/python3.12/config-3.12-darwin/libpython3.12.a",
        "python/lib/python3.12/site-packages/torch/include/ATen/ops.h",
        "python/lib/python3.12/site-packages/torch/share/cmake/TorchConfig.cmake",
        "python/lib/python3.12/site-packages/scipy/stats/tests/test_stats.py",
        "python/lib/python3.12/site-packages/pandas/tests/test_frame.py",
        "python/lib/python3.12/site-packages/vendor/tests/test_runtime.py",
    ]
    assert report["bytesRemoved"] == sum(len(files[name]) for name in removed_names)
    assert len(report["removedPaths"]) == 7
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0
    for name, data in files.items():
        if name in removed_names:
            assert not (tmp_path / name).exists()
            continue
        assert (tmp_path / name).read_bytes() == data


@pytest.mark.parametrize("stdlib", ["lib/python3.12", "Lib"])
def test_worker_removes_alternate_test_suites_and_native_test_extensions(tmp_path, stdlib):
    from semantica.bundle import prune_worker_runtime

    site = tmp_path / "python" / stdlib / "site-packages"
    remove = [
        "joblib/test/test_memory.py", "sniffio/_tests/test_sniffio.py",
        "accelerate/test_utils/__init__.py", "accelerate/test_utils/scripts/test_sync.py",
        "annotated_types/test_cases.py", "torch/_dynamo/test_case.py",
        "torch/_dynamo/test_minifier_common.py", "torch/_dynamo/test_dont_skip_tracing_functions.py",
        "torch/_inductor/test_case.py", "torch/utils/benchmark/examples/spectral_ops_fuzz_test.py",
        "torch/testing/_internal/distributed/ddp_under_dist_autograd_test.py",
        "torch/testing/_internal/distributed/distributed_test.py",
        "torch/testing/_internal/distributed/rpc/rpc_test.py",
        "torch/testing/_internal/distributed/nn/api/remote_module_test.py",
        "torch/testing/_internal/distributed/_shard/test_common.py",
        "scipy/_lib/_test_ccallback.cpython-312-darwin.so",
        "scipy/_lib/_test_deprecation_call.cp312-win_amd64.pyd",
        "scipy/_lib/_test_deprecation_def.cpython-312-x86_64-linux-gnu.so",
        "scipy/integrate/_test_multivariate.cpython-312-darwin.so",
        "scipy/special/_test_internal.cp312-win_amd64.pyd",
    ]
    keep = [
        "torch/_inductor/test_operators.py", "torch/testing/_comparison.py",
        "torch/testing/_internal/logging_tensor.py",
        "torch/testing/_internal/distributed/fake_pg.py",
        "numpy/testing/_private/utils.py", "pandas/_testing/asserters.py",
        "scipy/stats/_page_trend_test.py", "scipy/stats/_bws_test.py",
        "scipy/_lib/_testutils.py", "scipy/special/_ufuncs.cpython-312-darwin.so",
        "onnxruntime/tools/onnxruntime_test.py", "onnxruntime/transformers/bert_perf_test.py",
        "joblib-1.dist-info/METADATA", "joblib-1.dist-info/licenses/LICENSE.txt",
        "joblib-1.dist-info/licenses/tests/NOTICE", "vendor/test/runtime.py",
        "vendor/_tests/runtime.py",
    ]
    for name in remove + keep:
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"Name: joblib\nVersion: 1\n" if name.endswith("METADATA") else name.encode())
    report = prune_worker_runtime(tmp_path)
    assert report["bytesRemoved"] == sum(len(name.encode()) for name in remove)
    assert all(not (site / name).exists() for name in remove)
    assert all((site / name).is_file() for name in keep)
    assert {item["reason"] for item in report["removedPaths"]} == {"test-suite"}
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0


def _worker_transformers_fixture(root, stdlib="lib/python3.12"):
    import json

    site = root / "python" / stdlib / "site-packages"
    package = site / "transformers"
    for model in ("auto", "rt_detr", "rt_detr_v2", "encoder_decoder", "bert", "llama"):
        path = package / "models" / model / "__init__.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {model}\n")
    for name in ("__init__.py", "models/__init__.py", "generation/utils.py", "LICENSE"):
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("keep shared runtime and license\n")
    metadata = site / "transformers-5.25.0.dist-info/METADATA"
    metadata.parent.mkdir(parents=True)
    metadata.write_text("Name: transformers\nVersion: 5.25.0\n")
    config = root / "models/docling-project--docling-layout-heron/config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"model_type": "rt_detr_v2",
        "architectures": ["RTDetrV2ForObjectDetection"],
        "backbone_config": {"model_type": "rt_detr_resnet"}}))
    return package, metadata, config


@pytest.mark.parametrize("stdlib", ["lib/python3.12", "Lib"])
def test_worker_prunes_transformers_models_but_preserves_dynamic_vision_closure(tmp_path, stdlib):
    from semantica.bundle import prune_worker_runtime

    package, metadata, config = _worker_transformers_fixture(tmp_path, stdlib)
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    removed = {package / "models" / model / "__init__.py" for model in ("bert", "llama")}
    report = prune_worker_runtime(tmp_path)
    assert report["bytesRemoved"] == sum(len(before[path]) for path in removed)
    assert {item["reason"] for item in report["removedPaths"]} == {"unused-worker-transformers-model"}
    for path, data in before.items():
        if path in removed:
            assert not path.exists()
        else:
            assert path.read_bytes() == data
    audited = [item for item in report["dependencyAudit"]["files"] if not item["retained"]]
    assert {item["removalReason"] for item in audited} == {"unused-worker-transformers-model"}
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0


@pytest.mark.parametrize("invalid", ["version", "metadata", "config", "architecture", "backbone", "required-model"])
def test_worker_transformers_pruning_checks_inputs_before_any_deletion(tmp_path, invalid):
    import json
    from semantica.bundle import prune_worker_runtime

    package, metadata, config = _worker_transformers_fixture(tmp_path)
    if invalid == "version":
        metadata.write_text("Name: transformers\nVersion: 5.26.0\n")
    elif invalid == "metadata":
        metadata.unlink()
    elif invalid == "config":
        config.unlink()
    elif invalid == "required-model":
        (package / "models/rt_detr_v2/__init__.py").unlink()
    else:
        value = json.loads(config.read_text())
        if invalid == "architecture":
            value["architectures"] = ["AnotherModel"]
        else:
            value["backbone_config"]["model_type"] = "another_backbone"
        config.write_text(json.dumps(value))
    header = tmp_path / "python/include/Python.h"
    header.parent.mkdir(parents=True)
    header.write_text("preserve all inputs when closure is unknown")
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    with pytest.raises(ValueError, match="[Tt]ransformers"):
        prune_worker_runtime(tmp_path)
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before


def test_worker_transformers_pruning_preserves_model_specific_licenses(tmp_path):
    from semantica.bundle import prune_worker_runtime

    package, _, _ = _worker_transformers_fixture(tmp_path)
    notice = package / "models/bert/NOTICE"
    notice.write_text("model-specific attribution")
    prune_worker_runtime(tmp_path)
    assert notice.read_text() == "model-specific attribution"
    assert (package / "models/bert/__init__.py").is_file()
    assert not (package / "models/llama").exists()
@pytest.mark.parametrize("stdlib", ["lib/python3.12", "Lib"])
def test_worker_prunes_development_payload_without_removing_shared_runtime(tmp_path, stdlib):
    from semantica.bundle import prune_worker_runtime

    removed = {
        "python/lib/libpython3.12.a",
        "python/libs/python312.lib",
        "python/lib/pkgconfig/python-3.12.pc",
        f"python/{stdlib}/ensurepip/_bundled/pip.whl",
        f"python/{stdlib}/test/support/__init__.py",
        f"python/{stdlib}/idlelib/editor.py",
        f"python/{stdlib}/turtledemo/demo.py",
        f"python/{stdlib}/site-packages/numpy/_core/include/numpy/arrayobject.h",
        f"python/{stdlib}/site-packages/numpy/_core/lib/libnpymath.a",
        f"python/{stdlib}/site-packages/numpy/random/lib/libnpyrandom.a",
        f"python/{stdlib}/site-packages/pymupdf/mupdf-devel/include/mupdf/fitz.h",
    }
    kept = {
        "python/bin/python3", "python/python.exe", "python/python312.dll",
        "python/lib/libpython3.12.so", "python/lib/libpython3.12.dylib",
        "python/libs/vendor.lib",
        f"python/{stdlib}/sysconfig.py",
        f"python/{stdlib}/unittest/__init__.py",
        f"python/{stdlib}/doctest.py",
        f"python/{stdlib}/site-packages/vendor/test/runtime.py",
        f"python/{stdlib}/site-packages/numpy/_core/_multiarray_umath.so",
        f"python/{stdlib}/site-packages/pymupdf/libmupdf.dylib",
        f"python/{stdlib}/site-packages/pymupdf-1.dist-info/METADATA",
        f"python/{stdlib}/site-packages/pymupdf-1.dist-info/licenses/COPYING",
        f"python/{stdlib}/site-packages/vendor/testing/helper.py",
        "models/model.safetensors",
    }
    for name in removed | kept:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"Name: pymupdf\nVersion: 1\n" if name.endswith("/METADATA") else b"payload")
    report = prune_worker_runtime(tmp_path)
    assert report["bytesRemoved"] == len(removed) * len(b"payload")
    assert all(not (tmp_path / name).exists() for name in removed)
    assert all((tmp_path / name).read_bytes() == (
        b"Name: pymupdf\nVersion: 1\n" if name.endswith("/METADATA") else b"payload") for name in kept)
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0


@pytest.mark.parametrize("stdlib", ["lib/python3.12", "Lib"])
def test_worker_prunes_reviewed_wheel_development_files_only(tmp_path, stdlib):
    from semantica.bundle import prune_worker_runtime

    site = tmp_path / "python" / stdlib / "site-packages"
    removed = {
        "torch/bin/protoc", "torch/bin/protoc-3.13.0.0", "torch/bin/protoc.exe",
        "torch/_C/__init__.pyi", "numpy/__init__.pyi", "scipy/linalg/cython_blas.pxd",
        "sklearn/tree/_tree.pyx", "pandas/_libs/interval.pxd", "cv2/__init__.pyi",
        "lxml/etree.pyx", "lxml/includes/etree_defs.h", "uvloop/loop.pyx",
    }
    kept = {
        "torch/bin/torch_shm_manager", "torch/bin/protoc-future",
        "torch/__init__.py", "torch/_C.so", "torch/lib/libtorch_cpu.dylib",
        "torch/py.typed", "torch/testing/_comparison.py",
        "numpy/_core/_multiarray_umath.pyd", "scipy/linalg/_fblas.so",
        "lxml/includes/__init__.py", "lxml/etree.so", "uvloop/loop.pyd",
        "torchgen/packaged/autograd/templates/python_variable_methods.cpp",
        "vendor/runtime.pyi", "vendor/template.pyx", "vendor/api.h",
        "numpy/LICENSE.h", "lxml/includes/LICENSE.txt", "torch/licenses/NOTICE.pyi",
        "numpy-1.dist-info/METADATA", "numpy-1.dist-info/licenses/LICENSE.pyi",
    }
    for name in removed | kept:
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        content = b"Name: numpy\nVersion: 1\n" if name.endswith("/METADATA") else b"payload"
        path.write_bytes(content)
    report = prune_worker_runtime(tmp_path)
    assert all(not (site / name).exists() for name in removed)
    assert all((site / name).is_file() for name in kept)
    assert report["bytesRemoved"] == len(removed) * len(b"payload")
    assert {item["reason"] for item in report["removedPaths"]} == {
        "build-only-protobuf-compiler", "type-checker-stub", "precompiled-extension-source"}
    rows = {item["path"]: item for item in report["dependencyAudit"]["files"]}
    prefix = f"python/{stdlib}/site-packages/"
    assert not rows[prefix + "numpy/__init__.pyi"]["retained"]
    assert rows[prefix + "numpy/__init__.pyi"]["removalReason"] == "type-checker-stub"
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0


@pytest.mark.parametrize("stdlib", ["lib/python3.12", "Lib"])
def test_worker_prunes_additional_prebuilt_sources_without_touching_runtime_templates(tmp_path, stdlib):
    from semantica.bundle import prune_worker_runtime

    site = tmp_path / "python" / stdlib / "site-packages"
    removed = {
        "sklearn/svm/src/libsvm/svm.cpp", "sklearn/svm/src/liblinear/linear.h",
        "sklearn/utils/src/MurmurHash3.cpp", "sklearn/neighbors/_binary_tree.pxi.tp",
        "sklearn/metrics/_dist_metrics.pyx.tp", "sklearn/utils/_seq_dataset.pxd.tp",
        "httptools/parser/parser.pyx", "httptools/parser/cparser.pxd",
        "httptools/parser/parser.pyi", "markupsafe/_speedups.c",
        "websockets/speedups.c", "websockets/speedups.pyi",
        "tokenizers/__init__.pyi", "tokenizers/models/__init__.pyi",
        "pyoxigraph/__init__.pyi", "pydantic_core/_pydantic_core.pyi",
    }
    kept = {
        "sklearn/svm/_libsvm.so", "sklearn/svm/_liblinear.pyd",
        "sklearn/svm/_base.py", "sklearn/utils/murmurhash.so",
        "sklearn/datasets/data/iris.csv", "sklearn/runtime.py.tp",
        "sklearn/svm/src/libsvm/LICENSE.h", "sklearn/svm/src/NOTICE.cpp",
        "sklearn/licenses/NOTICE.pyx.tp", "sklearn/svm/src/libsvm/build.cmake",
        "httptools/parser/parser.so", "httptools/parser/__init__.py",
        "markupsafe/_speedups.pyd", "markupsafe/_native.py", "websockets/speedups.so",
        "tokenizers/tokenizers.so", "tokenizers/py.typed", "tokenizers/models/__init__.py",
        "pyoxigraph/pyoxigraph.pyd", "pydantic_core/_pydantic_core.so",
        "pydantic_core/core_schema.py", "pydantic_core/licenses/LICENSE.pyi",
        "numpy/f2py/src/fortranobject.c", "numpy/f2py/src/fortranobject.h",
        "torch/_inductor/codegen/aoti_runtime/interface.cpp",
        "torch/utils/benchmark/utils/valgrind_wrapper/valgrind.h",
        "torchgen/packaged/ATen/templates/TensorBody.h", "rtree/include/spatialindex/SpatialIndex.h",
        "vendor/build.pyx.tp", "vendor/code.cpp", "vendor/runtime.pyi",
    }
    for name in removed | kept:
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"payload")
    report = prune_worker_runtime(tmp_path)
    assert all(not (site / name).exists() for name in removed)
    assert all((site / name).is_file() for name in kept)
    assert report["bytesRemoved"] == len(removed) * len(b"payload")
    assert {item["reason"] for item in report["removedPaths"]} == {
        "type-checker-stub", "precompiled-extension-source"}
    assert all(not item["retained"] and item["removalReason"] for item in
               report["dependencyAudit"]["files"] if item["path"].split("site-packages/", 1)[1] in removed)
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0


@pytest.mark.parametrize("stdlib", ["lib/python3.12", "Lib"])
def test_worker_prunes_only_unused_opencv_cascade_data(tmp_path, stdlib):
    from semantica.bundle import prune_worker_runtime

    site = tmp_path / "python" / stdlib / "site-packages"
    files = {
        "cv2/data/haarcascade_frontalface_default.xml": b"unused cascade",
        "cv2/data/__init__.py": b"haarcascades = __path__[0]",
        "cv2/data/other.xml": b"unknown resource",
        "cv2/cv2.abi3.so": b"native image processing",
        "cv2/LICENSE.txt": b"license",
        "rapidocr/models/ocr.onnx": b"OCR model",
        "docling_parse/pdf_resources/fonts/font.xml": b"parser resource",
        "vendor/haarcascade_custom.xml": b"unrelated package",
        "vendor/module.pyi": b"type stub retained pending review",
    }
    for name, data in files.items():
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    report = prune_worker_runtime(tmp_path)
    assert report["bytesRemoved"] == len(files["cv2/data/haarcascade_frontalface_default.xml"])
    assert report["removedPaths"][0]["reason"] == "unused-opencv-haar-cascade"
    for name, data in files.items():
        path = site / name
        if name == "cv2/data/haarcascade_frontalface_default.xml":
            assert not path.exists()
        else:
            assert path.read_bytes() == data
    assert prune_worker_runtime(tmp_path)["bytesRemoved"] == 0


def test_dependency_audit_accounts_for_record_ownership_and_actual_pruning(tmp_path):
    from semantica.bundle import audit_worker_dependencies, prune_worker_runtime

    site = tmp_path / "python/lib/python3.12/site-packages"
    records = {
        "opencv_python_headless": ["cv2/data/haarcascade_eye.xml", "cv2/cv2.abi3.so", "shared.py"],
        "vendor": ["vendor/module.pyi", "vendor/include/api.h", "shared.py"],
    }
    for name, paths in records.items():
        info = site / f"{name}-1.0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Name: {name}\nVersion: 1.0\n")
        paths = paths + [f"{info.name}/METADATA", f"{info.name}/RECORD"]
        (info / "RECORD").write_text("".join(f"{p},,\n" for p in paths))
        for relative in paths[:-2]:
            path = site / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"payload")
    (site / "unowned.dat").write_bytes(b"unowned")
    before = audit_worker_dependencies(tmp_path)
    pruning = prune_worker_runtime(tmp_path)
    after = audit_worker_dependencies(tmp_path)
    assert before["bytes"] - after["bytes"] == pruning["bytesRemoved"] == 7
    assert before["distributionCount"] == 2
    assert before["thirdPartyDistributionCount"] == 2
    rows = {row["path"]: row for row in before["files"]}
    prefix = "python/lib/python3.12/site-packages/"
    assert rows[prefix + "shared.py"]["owners"] == ["opencv-python-headless", "vendor"]
    assert rows[prefix + "unowned.dat"]["owners"] == []
    assert rows[prefix + "vendor/module.pyi"]["category"] == "type-stub"
    assert rows[prefix + "vendor/include/api.h"]["category"] == "build-input"
    assert rows[prefix + "cv2/cv2.abi3.so"]["category"] == "native"
    assert sum(row["bytes"] for row in before["files"]) == before["bytes"]
    assert sum(row["bytes"] for row in before["categories"].values()) == before["bytes"]
    (site / "cv2/data/haarcascade_eye.xml").write_bytes(b"payload")
    assert before == audit_worker_dependencies(tmp_path)


def test_dependency_audit_rejects_external_symlinks_and_invalid_metadata(tmp_path):
    from semantica.bundle import audit_worker_dependencies
    root = tmp_path / "bundle"
    site = root / "python/Lib/site-packages"
    site.mkdir(parents=True)
    external = tmp_path / "external.py"
    external.write_bytes(b"outside")
    link = site / "external.py"
    link.symlink_to(external)
    with pytest.raises(ValueError, match="escapes bundle"):
        audit_worker_dependencies(root)
    link.unlink()
    info = site / "broken-1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Version: 1\n")
    with pytest.raises(ValueError, match="invalid metadata"):
        audit_worker_dependencies(root)


def test_dependency_audit_report_is_not_a_parser_execution_input():
    from semantica.bundle import document_parser_digest
    files = [{"path": "python/lib/python3.12/site-packages/vendor/runtime.py", "size": 7, "sha256": "code"}]
    assert document_parser_digest(files) == document_parser_digest(files + [
        {"path": "dependency-size-audit.json.gz", "size": 999, "sha256": "build-evidence"},
    ])


def test_binary_symbol_scan_checks_only_literal_candidates():
    import re
    from semantica.bundle import _binary_symbol_present
    pattern = re.compile(rb"(?<![A-Za-z0-9_.$])_dgemm_*(?![A-Za-z0-9_.$])")
    seen = []
    def match(payload, offset):
        seen.append(offset)
        return pattern.match(payload, offset)
    candidate = SimpleNamespace(match=match)
    assert not _binary_symbol_present(b"no matching bytes" * 1000, b"_dgemm", candidate)
    assert seen == []
    assert _binary_symbol_present(b"prefix_dgemm\0_dgemm__\0", b"_dgemm", candidate)
    assert seen == [6, 13]
    for data in (b"$_dgemm", b"._dgemm", b"_dgemm.extra", b"_dgemm_suffix"):
        assert not _binary_symbol_present(data, b"_dgemm", candidate)


def test_binary_symbol_scan_preserves_all_existing_token_boundaries():
    import re
    from itertools import product
    from semantica.bundle import _binary_symbol_present, _MAC_APP_STORE_FORBIDDEN_SYMBOLS
    boundaries = (b"", b"X", b"_", b".", b"$", b"\0", b" ", b"/")
    for symbol in _MAC_APP_STORE_FORBIDDEN_SYMBOLS:
        token = symbol.encode()
        pattern = re.compile(rb"(?<![A-Za-z0-9_.$])" + re.escape(token) + rb"_*(?![A-Za-z0-9_.$])")
        for left, right in product(boundaries, repeat=2):
            payload = left + token + b"__" + right
            assert _binary_symbol_present(payload, token, pattern) == bool(pattern.search(payload))


def test_macos_symbol_strip_keeps_exports_and_resigns_before_inventory(tmp_path, monkeypatch):
    import semantica.bundle as bundle
    monkeypatch.setattr(bundle.platform, "system", lambda: "Darwin")
    image = tmp_path / "python/lib/runtime.dylib"
    image.parent.mkdir(parents=True)
    image.write_bytes(bytes.fromhex("cffaedfe") + b"local debug symbols")
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        if command[0] == "strip":
            image.write_bytes(bytes.fromhex("cffaedfe"))
    monkeypatch.setattr(bundle.subprocess, "run", run)
    result = bundle.strip_macos_runtime_symbols(tmp_path)
    assert result["bytesRemoved"] == len(b"local debug symbols")
    assert calls == [["strip", "-S", "-x", str(image)],
                     ["codesign", "--force", "--sign", "-", str(image)]]
