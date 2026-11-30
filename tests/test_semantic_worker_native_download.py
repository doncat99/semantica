import hashlib
import importlib.util
import io
from pathlib import Path
import urllib.error


SCRIPT = Path(__file__).parents[1] / ".github" / "scripts" / "semantic_worker_native.py"
SPEC = importlib.util.spec_from_file_location("semantic_worker_native", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_download_retries_without_leaving_partial_file(tmp_path, monkeypatch):
    content = b"immutable input"
    destination = tmp_path / "input.tar.gz"
    attempts = 0

    def open_url(*_args, **_kwargs):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise urllib.error.URLError("temporary failure")
        return io.BytesIO(content)

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", open_url)
    monkeypatch.setattr(MODULE.time, "sleep", lambda _seconds: None)

    MODULE.download("https://example.invalid/input", destination, hashlib.sha256(content).hexdigest())

    assert attempts == 3
    assert destination.read_bytes() == content
    assert not destination.with_name("input.tar.gz.partial").exists()


def test_core_prepare_does_not_fetch_office_inputs(tmp_path, monkeypatch):
    downloads = []

    class Archive:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def extractall(self, *_args, **_kwargs):
            return None

    monkeypatch.setattr(MODULE, "download", lambda url, *_args: downloads.append(url))
    monkeypatch.setattr(MODULE.tarfile, "open", lambda *_args: Archive())

    MODULE.prepare("linux-x64", tmp_path)

    assert len(downloads) == 1
    assert "python-build-standalone" in downloads[0]


def test_headless_macos_python_enables_loadable_sqlite_extensions(tmp_path):
    configure = MODULE.headless_macos_python_configure_args(
        tmp_path / "configure", tmp_path / "python")

    assert "--enable-loadable-sqlite-extensions" in configure


def test_loadable_sqlite_build_is_digest_locked_and_exports_extension_api(tmp_path, monkeypatch):
    commands = []
    environments = []
    revision = "sqlite-autoconf-3540100"

    class Archive:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def extractall(self, destination, **_kwargs):
            source = destination / revision
            source.mkdir(parents=True)
            (source / "configure").touch()

    def download(_url, destination, _digest):
        destination.write_bytes(b"locked source")

    def run(command, **kwargs):
        commands.append(command)
        environments.append(kwargs.get("env", {}))
        if command[-1:] == [":memory:"]:
            return type("Completed", (), {"stdout": "1\nt\n"})()

    def check_output(command, **_kwargs):
        commands.append(command)
        return "_sqlite3_load_extension\n"

    monkeypatch.setattr(MODULE, "download", download)
    monkeypatch.setattr(MODULE.tarfile, "open", lambda *_args: Archive())
    monkeypatch.setattr(MODULE.subprocess, "run", run)
    monkeypatch.setattr(MODULE.subprocess, "check_output", check_output)
    lock = {
        "sqliteSourceUrl": "https://sqlite.org/sqlite.tar.gz",
        "sqliteSourceSha256": "1" * 64,
        "sqliteSourceRevision": revision,
    }

    install = MODULE.build_loadable_sqlite(lock, tmp_path)

    assert commands[0] == [str(tmp_path / "sqlite-build" / revision / "configure"),
                           f"--prefix={install}", "--disable-static"]
    assert commands[-1] == ["nm", "-gU", str(install / "lib/libsqlite3.dylib")]
    probe = next(command for command in commands if command[-1:] == [":memory:"])
    assert probe == [str(install / "bin/sqlite3"), ":memory:"]
    assert any("-DSQLITE_ENABLE_RTREE" in env.get("CFLAGS", "") for env in environments)
    assert any(command[0] == "make" for command in commands)
    assert not (tmp_path / "sqlite-source.tgz").exists()


def test_copied_python_libraries_have_relocatable_ids_and_load_after_move(tmp_path):
    import ctypes
    import shutil
    import subprocess
    import sys
    import pytest
    if sys.platform != 'darwin':
        pytest.skip('requires Mach-O linker and loader')
    root = tmp_path / 'python'
    libs = root / '.dylibs'
    libs.mkdir(parents=True)
    source = tmp_path / 'probe.c'
    source.write_text('int native_value(void) { return 42; }\n')
    library = libs / 'libprobe.dylib'
    subprocess.run(['clang', '-dynamiclib', str(source), '-install_name',
                    '/opt/homebrew/lib/libprobe.dylib', '-o', str(library)], check=True)
    MODULE.relocate_copied_dylib_ids(root)
    relocated = tmp_path / 'relocated'
    shutil.move(root, relocated)
    library = relocated / '.dylibs/libprobe.dylib'
    links = subprocess.check_output(['otool', '-D', str(library)], text=True)
    assert '/opt/homebrew/' not in links
    assert '@rpath/libprobe.dylib' in links
    assert ctypes.CDLL(str(library)).native_value() == 42
