import json
import importlib.util
from pathlib import Path
from argparse import Namespace

import pytest


def test_all_worker_profiles_include_the_native_typed_schema_dependency():
    import tomllib
    from packaging.requirements import Requirement
    config = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    requirements = [Requirement(value) for value in config["project"]["optional-dependencies"]["semantic-worker-common"]]
    assert any(requirement.name == "openai" for requirement in requirements)
    assert any(requirement.name == "semantica" and "tripletstore-oxigraph" in requirement.extras
               for requirement in requirements)


def test_all_worker_locks_pin_the_native_store_dependency():
    import re
    locks = sorted((Path(__file__).parents[1] / ".github/requirements").glob("semantic-worker-*.lock"))
    assert len(locks) == 7
    for lock in locks:
        assert re.search(r"^pyoxigraph==\S+$", lock.read_text(), re.M), lock.name


def test_worker_locks_include_headless_opencv_used_by_tableformer_and_ocr():
    locks = sorted((Path(__file__).parents[1] / ".github/requirements").glob("semantic-worker-*.lock"))
    for lock in locks:
        contents = lock.read_text()
        assert "opencv-python==" not in contents, lock.name
        assert "opencv-python-headless==4.13.0.92" in contents, lock.name


def test_worker_locks_use_pymupdf_without_pdfium():
    locks = sorted((Path(__file__).parents[1] / ".github/requirements").glob("semantic-worker-*.lock"))
    assert len(locks) == 7
    for lock in locks:
        contents = lock.read_text().lower()
        assert "pdfium" not in contents, lock.name
        assert "pymupdf==1.28.2" in contents, lock.name
        assert "rapidocr==3.10.0" in contents, lock.name


def test_linux_arm64_cuda_lock_is_independently_resolved_for_native_wheels():
    lock = Path(__file__).parents[1] / ".github/requirements/semantic-worker-linux-arm64-cuda.lock"
    command = lock.read_text().splitlines()[1]
    assert "--python-platform aarch64-manylinux_2_34" in command
    assert "--torch-backend cu130" in command
    assert "--only-binary :all:" in command
    assert "--constraint" not in command
    assert "linux-x64" not in lock.read_text()


def test_darwin_native_lock_pins_headless_source_runtime():
    lock = json.loads((Path(__file__).parents[1] / ".github/requirements/semantic-worker-native.json").read_text())
    darwin = lock["platforms"]["darwin-arm64"]
    assert darwin["pythonSourceUrl"] == ("https://codeload.github.com/doncat99/cpython/tar.gz/" + darwin["pythonSourceRevision"])
    assert len(darwin["pythonSourceRevision"]) == 40
    assert len(darwin["pythonSourceSha256"]) == 64

SCRIPT = Path(__file__).parents[1] / ".github/scripts/semantic_worker_release.py"


def test_worker_model_lock_admits_only_accurate_tableformer():
    lock = json.loads((SCRIPT.parent.parent / "requirements/semantic-worker-models.json").read_text())
    table_paths = [file["path"] for file in lock["files"] if "/tableformer/" in file["path"]]
    assert len(table_paths) == 2
    assert all("/accurate/" in path for path in table_paths)


def test_model_download_uses_bounded_ranges_and_resumes_verified_parts(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import hashlib
    import threading
    import time
    from urllib.error import HTTPError

    model_script = SCRIPT.with_name("semantic_worker_models.py")
    download_spec = importlib.util.spec_from_file_location("semantic_worker_models", model_script)
    downloader = importlib.util.module_from_spec(download_spec)
    download_spec.loader.exec_module(downloader)
    monkeypatch.setattr(downloader, "CHUNK_BYTES", 1024)
    payload = bytes(range(251)) * 164
    active = 0
    maximum_active = 0
    lock = threading.Lock()
    requests = []
    failed_once = False

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal active, maximum_active, failed_once
            start, end = map(int, self.headers["Range"][6:].split("-"))
            with lock:
                active += 1
                maximum_active = max(maximum_active, active)
                requests.append((start, end))
                should_fail = start == 1024 and not failed_once
                if should_fail:
                    failed_once = True
            try:
                time.sleep(0.01)
                if should_fail:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = payload[start:end + 1]
                self.send_response(200)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            finally:
                with lock:
                    active -= 1

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    target = tmp_path / "model.safetensors"
    target.write_bytes(b"interrupted old download")
    try:
        with pytest.raises(HTTPError):
            downloader.download_file(f"http://127.0.0.1:{server.server_port}/model", target,
                                     hashlib.sha256(payload).hexdigest())
        first_ranges = set(requests)
        requests.clear()
        downloader.download_file(f"http://127.0.0.1:{server.server_port}/model", target,
                                 hashlib.sha256(payload).hexdigest())
        resumed_ranges = {item for item in requests if item[1] - item[0] > 0}
        assert resumed_ranges == {(1024, 2047)}
        assert maximum_active > 1
        assert maximum_active <= downloader.MAX_CONNECTIONS == 32
        assert len(first_ranges) > 32
        assert target.read_bytes() == payload
        assert not target.with_name(target.name + ".parts").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_model_download_accepts_verified_full_response_when_ranges_are_unsupported(tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import hashlib
    import threading

    model_script = SCRIPT.with_name("semantic_worker_models.py")
    download_spec = importlib.util.spec_from_file_location("semantic_worker_models_no_ranges", model_script)
    downloader = importlib.util.module_from_spec(download_spec)
    download_spec.loader.exec_module(downloader)
    payload = b"font without byte-range support"
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.headers.get("Range"))
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    target = tmp_path / "font.ttf"
    try:
        downloader.download_file(f"http://127.0.0.1:{server.server_port}/font", target,
                                 hashlib.sha256(payload).hexdigest())
        assert requests == ["bytes=0-0"]
        assert target.read_bytes() == payload
        assert not target.with_name(target.name + ".partial").exists()
        invalid_target = tmp_path / "invalid-font.ttf"
        with pytest.raises(ValueError, match="model digest mismatch"):
            downloader.download_file(f"http://127.0.0.1:{server.server_port}/font", invalid_target,
                                     hashlib.sha256(b"different bytes").hexdigest())
        assert not invalid_target.exists()
        assert not invalid_target.with_name(invalid_target.name + ".partial").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("platform,device", [("darwin", "auto"), ("linux", "cpu")])
def test_offline_acceptance_sets_model_environment_before_dependency_imports(tmp_path, monkeypatch, platform, device):
    import ast
    import os
    import sys

    monkeypatch.setattr(sys, "argv", ["acceptance.py", str(tmp_path), str(tmp_path / "receipt.json")])
    (tmp_path / "release.json").write_text(json.dumps({"accelerationProfile": "cpu"}))
    monkeypatch.setattr(sys, "platform", platform)
    keys = ("DOCLING_ARTIFACTS_PATH", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DOCLING_DEVICE", "ORT_DISABLE_TELEMETRY")
    for key in keys:
        monkeypatch.delenv(key, raising=False)
    tree = ast.parse(SCRIPT.with_name("semantic_worker_acceptance.py").read_text())
    boundary = next(index for index, node in enumerate(tree.body)
                    if isinstance(node, ast.FunctionDef)
                    or isinstance(node, ast.ImportFrom) and node.module == "docx")
    exec(compile(ast.Module(body=tree.body[:boundary], type_ignores=[]), str(SCRIPT), "exec"), {})
    assert os.environ["DOCLING_ARTIFACTS_PATH"] == str(tmp_path / "models")
    assert [os.environ[key] for key in keys[1:]] == ["1", "1", device, "1"]


def test_offline_acceptance_uses_the_installed_parser_recipe(tmp_path):
    import ast
    from semantica.bundle import document_parser_digest

    files = [
        {"path": "python/bin/python3.12", "size": 10, "sha256": "interpreter"},
        {"path": "python/bin/docling", "size": 20, "sha256": "installation-path"},
    ]
    scripts = {"python/bin/docling"}
    manifest = {"files": files, "documentParserDigest": document_parser_digest(files, set(), scripts)}
    tree = ast.parse(SCRIPT.with_name("semantic_worker_acceptance.py").read_text())
    start = next(index for index, node in enumerate(tree.body)
                 if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "parser_files" for target in node.targets))
    end = next(index for index in range(start, len(tree.body)) if isinstance(tree.body[index], ast.Assert))
    exec(compile(ast.Module(body=tree.body[start:end + 1], type_ignores=[]), str(SCRIPT), "exec"), {
        "root": tmp_path, "manifest": manifest, "document_parser_digest": document_parser_digest,
        "parser_dependency_files": lambda root: set(),
        "parser_console_script_files": lambda root: scripts,
    })


spec = importlib.util.spec_from_file_location("semantic_worker_release", SCRIPT)
module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)


def test_acceptance_checks_selected_package_versions():
    import ast
    tree = ast.parse(SCRIPT.with_name("semantic_worker_acceptance.py").read_text())
    start = next(index for index, node in enumerate(tree.body)
                 if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "selected_packages" for target in node.targets))
    check = compile(ast.Module(body=tree.body[start:start + 2], type_ignores=[]), str(SCRIPT), "exec")
    selected = {"docling": "2.149.0", "docling-slim": "2.149.0+ontoscience.1", "docling-ibm-models": "4.0.4+ontoscience.3"}
    scope = {"release": {"packages": list(selected.items())}, "version": selected.__getitem__}
    exec(check, scope)
    with pytest.raises(AssertionError, match="docling-slim"):
        exec(check, {**scope, "version": lambda name: "wrong" if name == "docling-slim" else selected[name]})


def test_release_tag_is_derived_from_full_revision():
    assert module.revision_tag("a" * 40) == "ontoscience-semantic-worker-aaaaaaaaaaaa"


def test_model_acceptance_queries_the_worker_artifact(tmp_path, monkeypatch):
    import subprocess

    script = SCRIPT.with_name("semantic_worker_model_acceptance.py")
    acceptance_spec = importlib.util.spec_from_file_location("model_acceptance", script)
    acceptance = importlib.util.module_from_spec(acceptance_spec)
    acceptance_spec.loader.exec_module(acceptance)
    run = subprocess.run

    def source_run(command, **kwargs):
        # Local tests use source; release acceptance retains installed-only isolation.
        return run([arg for arg in command if arg != "-I"], **kwargs)

    monkeypatch.setattr(acceptance.subprocess, "run", source_run)
    (tmp_path / "manifest.json").write_text(json.dumps({
        "artifactDigest": "sha256:" + "2" * 64,
        "schemaDigest": "sha256:" + "3" * 64,
        "mediaTypes": {
            "document-representation": "application/vnd.semantica.document-representation+json",
        },
    }))
    result = acceptance.verify_model_paths(tmp_path, tmp_path / "acceptance.json")
    assert result["queryModes"] == ["keyword", "semantic"]
    assert result["modelReceipts"] > 0


def test_release_config_declares_all_supported_targets():
    config = json.loads((Path(__file__).parents[1] / ".github/semantic-worker-release.json").read_text())
    assert set(config["targets"]) == {"darwin-arm64", "linux-x64", "linux-arm64", "win-x64"}


@pytest.mark.parametrize(("target", "profile", "extra"), [
    ("linux-x64", "cuda", "semantic-worker-cuda"),
    ("linux-arm64", "cuda", "semantic-worker-cuda"),
    ("win-x64", "directml", "semantic-worker-directml"),
    ("darwin-arm64", "cpu", "semantic-worker"),
])
def test_bundle_command_forwards_supported_profile(tmp_path, monkeypatch, target, profile, extra):
    commands = []
    monkeypatch.setenv("UV_CONSTRAINT", "original")
    monkeypatch.setenv("UV_TORCH_BACKEND", "original")
    monkeypatch.setattr(module, "run", commands.append)
    if target == "darwin-arm64":
        (tmp_path / "macos-native-deps").mkdir()
        (tmp_path / "macos-native-deps/native-deps-release.json").write_text("{}")
    module.build_bundle(Namespace(target=target, acceleration=profile,
        native_inputs=tmp_path, wheel=tmp_path / "worker.whl", models=tmp_path,
        output=tmp_path / "out", source_revision="a" * 40))
    assert len(commands) == 1
    command = commands[0]
    assert command[command.index("--acceleration") + 1] == profile
    assert module.os.environ["UV_CONSTRAINT"].endswith(
        f"semantic-worker-{target}{'' if profile == 'cpu' else '-' + profile}.lock")
    config = module.load_config()
    assert config["accelerationProfiles"][profile]["extra"] == extra


@pytest.mark.parametrize(("target", "profile", "ort", "torch"), [
    ("linux-x64", "cuda", "onnxruntime-gpu", "cu130"),
    ("linux-arm64", "cuda", "onnxruntime-gpu", "cu130"),
    ("win-x64", "cuda", "onnxruntime-gpu", "cu130"),
    ("win-x64", "directml", "onnxruntime-directml", "cpu"),
])
def test_gpu_lock_has_one_ort_distribution_and_matching_torch(target, profile, ort, torch):
    import re
    lock = (SCRIPT.parents[1] / f"requirements/semantic-worker-{target}-{profile}.lock").read_text()
    assert re.findall(r"^(onnxruntime(?:-gpu|-directml)?)==", lock, re.M) == [ort]
    assert re.search(rf"^torch==[^\n]+\+{torch}$", lock, re.M)


def test_unsupported_profile_rejected_before_build(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "run", lambda _: pytest.fail("must reject before build"))
    with pytest.raises(ValueError, match="not supported"):
        module.build_bundle(Namespace(target="linux-x64", acceleration="directml"))


def test_release_matrix_includes_arm_cuda_by_default_and_optional_gpu_variants():
    defaults = module.release_matrix(False)["include"]
    assert [(item["target"], item["acceleration"]) for item in defaults] == [
        ("darwin-arm64", "cpu"), ("linux-x64", "cpu"),
        ("win-x64", "cpu"), ("linux-arm64", "cuda"),
    ]
    variants = module.release_matrix(True)["include"]
    assert len(variants) == 7
    assert {("linux-arm64", "cuda")} <= {(v["target"], v["acceleration"]) for v in variants}
    assert {(v["target"], v["acceleration"]) for v in variants if v["acceleration"] == "directml"} == {("win-x64", "directml")}


def test_single_platform_qualification_keeps_exact_target_and_rejects_unknown():
    assert [(item["target"], item["acceleration"]) for item in
            module.release_matrix(False, "win-x64")["include"]] == [("win-x64", "cpu")]
    with pytest.raises(ValueError, match="unsupported qualification target"):
        module.release_matrix(False, "typo")


@pytest.mark.parametrize("include_gpu", [False, True])
def test_linux_arm64_qualification_uses_cuda_and_arm_runner(include_gpu):
    assert module.release_matrix(include_gpu, "linux-arm64")["include"] == [{
        "runner": '["self-hosted", "linux", "arm64", "dgx-spark"]', "target": "linux-arm64",
        "python": "python/bin/python3.12", "acceleration": "cuda",
    }]


def test_single_platform_qualification_cannot_publish():
    import yaml
    workflow = yaml.safe_load((SCRIPT.parent.parent / "workflows/semantic-worker-native.yml").read_text())
    assert workflow["jobs"]["publish"]["if"] == (
        "${{ (!inputs.qualification_target || inputs.qualification_target == 'all') && "
        "(!inputs.target_group || inputs.target_group == 'desktop' || "
        "inputs.target_group == 'spark-arm64' || inputs.target_group == 'all') }}"
    )


def test_macos_cache_keys_track_artifact_inputs_not_workflow_layout():
    import yaml
    workflow = yaml.safe_load((SCRIPT.parent.parent / "workflows/semantic-worker-native.yml").read_text())
    steps = workflow["jobs"]["native"]["steps"]
    caches = {step["name"]: step["with"] for step in steps if step.get("uses", "").startswith("actions/cache")}
    assert caches["Restore qualified macOS Python runtime"]["key"] == (
        "macos-arm64-python-${{ hashFiles('.github/scripts/semantic_worker_native.py', "
        "'.github/requirements/semantic-worker-native.json') }}"
    )
    assert caches["Restore qualified macOS scientific wheel inputs"]["key"] == (
        "macos-arm64-cp312-native-${{ hashFiles('.github/scripts/build_macos_native_deps.py', "
        "'.github/requirements/semantic-worker-darwin-arm64.lock', 'semantica/bundle.py') }}"
    )
    assert caches["Restore qualified macOS scientific wheel inputs"]["restore-keys"].strip() == (
        "macos-arm64-cp312-native-b8347a8ed73946ddca75abe65e82e654bd774ca5139cbf6fe778375cd9d9c08c"
    )
    legacy_validation = next(step for step in steps if step.get("name") == "Validate restored legacy macOS scientific cache")
    assert "git hash-object .github/scripts/build_macos_native_deps.py" in legacy_validation["run"]
    assert "git hash-object .github/requirements/semantic-worker-darwin-arm64.lock" in legacy_validation["run"]
    assert "git hash-object semantica/bundle.py" in legacy_validation["run"]


def test_query_acceptance_preserves_primary_exception_and_closes_diagnostics(monkeypatch):
    from io import StringIO
    script = SCRIPT.with_name("semantic_worker_model_acceptance.py")
    acceptance_spec = importlib.util.spec_from_file_location("query_acceptance", script)
    acceptance = importlib.util.module_from_spec(acceptance_spec)
    acceptance_spec.loader.exec_module(acceptance)
    class Process:
        stdin, stdout = StringIO(), StringIO()
        returncode = 1
        def wait(self, **_kwargs): return self.returncode
        def poll(self): return self.returncode
    process = Process()
    monkeypatch.setattr(acceptance.subprocess, "Popen", lambda *args, **kwargs: process)
    diagnostic = None
    with pytest.raises(RuntimeError, match="primary query failure"):
        with acceptance.QuerySession() as session:
            diagnostic = session.diagnostics
            raise RuntimeError("primary query failure")
    assert diagnostic.closed and process.stdout.closed


def test_query_acceptance_empty_response_identifies_mode_and_stderr(monkeypatch):
    from io import StringIO
    script = SCRIPT.with_name("semantic_worker_model_acceptance.py")
    acceptance_spec = importlib.util.spec_from_file_location("query_acceptance", script)
    acceptance = importlib.util.module_from_spec(acceptance_spec)
    acceptance_spec.loader.exec_module(acceptance)
    class Process:
        stdin, stdout = StringIO(), StringIO()
        returncode = 1
        def wait(self, **_kwargs): return self.returncode
        def poll(self): return self.returncode
    def popen(*args, **kwargs):
        kwargs["stderr"].write("native stack evidence")
        process = Process()
        process.kill = lambda: None
        return process
    monkeypatch.setattr(acceptance.subprocess, "Popen", popen)
    with pytest.raises(AssertionError, match="query.*semantic.*knowledge.*native stack evidence"):
        with acceptance.QuerySession() as session:
            session.call("query", {"mode": "semantic", "target": "knowledge"})
