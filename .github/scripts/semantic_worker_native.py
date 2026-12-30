"""Fetch pinned native inputs and relocate a complete interpreter/Office runtime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request


def download(url, destination, digest, attempts=4):
    if not destination.exists():
        partial = destination.with_name(f"{destination.name}.partial")
        for attempt in range(attempts):
            try:
                partial.unlink(missing_ok=True)
                with urllib.request.urlopen(url, timeout=300) as response, partial.open("wb") as target:
                    shutil.copyfileobj(response, target)
                partial.replace(destination)
                break
            except OSError:
                partial.unlink(missing_ok=True)
                if attempt + 1 == attempts:
                    raise
                time.sleep(10 * 2**attempt)
    with destination.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != digest:
        raise ValueError(f"native input digest mismatch: {url}; expected {digest}, actual {actual}")


def relocate_copied_dylib_ids(install_root):
    # delocate-path repairs references but leaves copied libraries' build-host IDs.
    for library in sorted((install_root / ".dylibs").glob("*.dylib")):
        subprocess.run(["install_name_tool", "-id", f"@rpath/{library.name}", str(library)], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", str(library)], check=True)


def headless_macos_python_configure_args(configure_script, install_root):
    return [str(configure_script), f"--prefix={install_root}",
            "--without-ensurepip", "--disable-test-modules", "--disable-shared",
            "--without-static-libpython",
            "--enable-loadable-sqlite-extensions",
            "--with-openssl=/opt/homebrew/opt/openssl@3",
            "ac_cv_header_tk_h=no", "ac_cv_header_tcl_h=no",
            "ac_cv_lib_tk_Tk_Init=no", "ac_cv_lib_tcl_Tcl_Init=no"]


def build_loadable_sqlite(platform_lock, output):
    output.mkdir(parents=True, exist_ok=True)
    source_archive = output / "sqlite-source.tgz"
    download(platform_lock["sqliteSourceUrl"], source_archive,
             platform_lock["sqliteSourceSha256"])
    build_root = output.resolve() / "sqlite-build"
    install_root = output.resolve() / "sqlite"
    build_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(source_archive) as archive:
        archive.extractall(build_root, filter="data")
    source = (build_root / platform_lock["sqliteSourceRevision"]).resolve(strict=True)
    build_env = os.environ.copy()
    build_env["CFLAGS"] = " ".join(filter(None, ("-DSQLITE_ENABLE_RTREE", build_env.get("CFLAGS"))))
    configure = [str(source / "configure"), f"--prefix={install_root}", "--disable-static"]
    subprocess.run(configure, cwd=source, env=build_env, check=True)
    subprocess.run(["make", "-j2"], cwd=source, env=build_env, check=True)
    subprocess.run(["make", "install"], cwd=source, env=build_env, check=True)
    probe = subprocess.run(
        [str(install_root / "bin/sqlite3"), ":memory:"],
        input="SELECT sqlite_compileoption_used('ENABLE_RTREE');\n"
              "CREATE VIRTUAL TABLE t USING rtree_i32(id,min,max);\n"
              "SELECT name FROM sqlite_master WHERE name='t';\n",
        text=True, capture_output=True, env=build_env, check=True)
    if probe.stdout.splitlines() != ["1", "t"]:
        raise RuntimeError(f"pinned SQLite build lacks rtree_i32: {probe.stdout!r}")
    library = install_root / "lib/libsqlite3.dylib"
    symbols = subprocess.check_output(["nm", "-gU", str(library)], text=True)
    if "_sqlite3_load_extension" not in symbols:
        raise RuntimeError("pinned SQLite build does not export sqlite3_load_extension")
    shutil.rmtree(build_root)
    source_archive.unlink()
    return install_root


def build_headless_macos_python(platform_lock, output):
    """Build the release interpreter without Tk/Tcl or framework GUI links."""
    source_archive = output / "python-source.tgz"
    download(platform_lock["pythonSourceUrl"], source_archive, platform_lock["pythonSourceSha256"])
    build_root = output.resolve() / "python-build"
    install_root = output.resolve() / "python"
    sqlite_root = build_loadable_sqlite(platform_lock, output)
    build_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(source_archive) as archive:
        archive.extractall(build_root, filter="data")
    source = (build_root / ("cpython-" + platform_lock["pythonSourceRevision"])).resolve(strict=True)
    configure_script = source / "configure"
    if not configure_script.is_file():
        # Some mirrored CPython source archives omit generated autotools files.
        # Recreate the canonical configure script from the pinned source before
        # building; never substitute a system Python runtime.
        subprocess.run(["autoreconf", "-fi"], cwd=source, check=True)
    if not configure_script.is_file():
        raise FileNotFoundError(f"CPython source has no configure script: {source}")
    # Disable the extension at its build owner, rather than deleting a linked binary.
    (source / "Modules/Setup.local").write_text("*disabled*\n_tkinter\n")
    configure = headless_macos_python_configure_args(configure_script, install_root)
    build_env = os.environ.copy()
    build_env.update({
        "CPPFLAGS": f"-I{sqlite_root / 'include'} -I/opt/homebrew/opt/openssl@3/include",
        "LDFLAGS": f"-L{sqlite_root / 'lib'} -L/opt/homebrew/opt/openssl@3/lib",
        "DYLD_LIBRARY_PATH": os.pathsep.join(filter(None, (
            str(sqlite_root / "lib"), build_env.get("DYLD_LIBRARY_PATH")))),
        "PKG_CONFIG_PATH": "/opt/homebrew/opt/openssl@3/lib/pkgconfig",
    })
    subprocess.run(configure, cwd=source, env=build_env, check=True)
    subprocess.run(["make", "-j2"], cwd=source, env=build_env, check=True)
    subprocess.run(["make", "install", "BINLIBDEST=" + str(install_root / "lib/python3.12")],
                   cwd=source, env=build_env, check=True)
    subprocess.run([str(install_root / "bin/python3.12"), "-c",
                    "import sqlite3; c=sqlite3.connect(':memory:'); "
                    "assert callable(sqlite3.Connection.enable_load_extension); "
                    "c.execute('CREATE VIRTUAL TABLE t USING rtree_i32(id,min,max)')"],
                   env=build_env, check=True)
    # CPython's macOS setup can still install tkinter metadata when headers are
    # discovered indirectly. Remove the GUI-only standard-library pieces from
    # the release runtime before provenance validation.
    for gui_path in (
        install_root / "lib/python3.12/tkinter",
        install_root / "lib/tk8.6",
        install_root / "lib/tcl8.6",
    ):
        if gui_path.exists():
            shutil.rmtree(gui_path)
    # Includes extensionless Python executables and their transitive OpenSSL links.
    subprocess.run(["uv", "tool", "run", "--from", "delocate==0.13.0", "delocate-path",
                    "-L", ".dylibs", str(install_root)], check=True)
    relocate_copied_dylib_ids(install_root)
    shutil.rmtree(sqlite_root)
    shutil.rmtree(build_root)
    source_archive.unlink()
    (output / "python-release.json").write_text(json.dumps({
        "kind": "cpython-source-headless", "version": "3.12.11",
        "sourceUrl": platform_lock["pythonSourceUrl"],
        "sourceSha256": platform_lock["pythonSourceSha256"],
        "sourceRevision": platform_lock["pythonSourceRevision"],
        "sqliteSourceUrl": platform_lock["sqliteSourceUrl"],
        "sqliteSourceSha256": platform_lock["sqliteSourceSha256"],
        "sqliteSourceRevision": platform_lock["sqliteSourceRevision"],
        "configure": configure[2:],
    }, indent=2) + "\n")


def cached_headless_macos_python_is_valid(platform_lock, output):
    receipt_path = output / "python-release.json"
    python = output / "python/bin/python3.12"
    if not receipt_path.is_file() or not python.is_file():
        return False
    try:
        receipt = json.loads(receipt_path.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    expected = {
        "kind": "cpython-source-headless",
        "version": "3.12.11",
        "sourceUrl": platform_lock["pythonSourceUrl"],
        "sourceSha256": platform_lock["pythonSourceSha256"],
        "sourceRevision": platform_lock["pythonSourceRevision"],
        "sqliteSourceUrl": platform_lock["sqliteSourceUrl"],
        "sqliteSourceSha256": platform_lock["sqliteSourceSha256"],
        "sqliteSourceRevision": platform_lock["sqliteSourceRevision"],
        "configure": headless_macos_python_configure_args(Path("configure"), output / "python")[2:],
    }
    if not isinstance(receipt, dict) or any(receipt.get(key) != value for key, value in expected.items()):
        return False
    if any((output / "python" / relative).exists() for relative in (
            "lib/python3.12/tkinter", "lib/tk8.6", "lib/tcl8.6")):
        return False
    try:
        probe = subprocess.run(
            [str(python), "-I", "-B", "-c", "import sqlite3; c=sqlite3.connect(':memory:'); "
             "c.enable_load_extension(True); "
             "c.execute('CREATE VIRTUAL TABLE t USING rtree_i32(id,min,max)')"],
            capture_output=True, text=True)
    except OSError:
        return False
    return probe.returncode == 0


def prepare(target, output, *, include_office=False):
    lock = json.loads(Path(".github/requirements/semantic-worker-native.json").read_text())
    platform = lock["platforms"][target]
    if include_office and "officeUrl" not in platform:
        raise ValueError(f"Office runtime is not available for {target}")
    output.mkdir(parents=True, exist_ok=True)
    if target == "darwin-arm64":
        if cached_headless_macos_python_is_valid(platform, output):
            print("Reusing qualified macOS Python runtime", flush=True)
        else:
            python_root = output / "python"
            if python_root.exists():
                shutil.rmtree(python_root)
            (output / "python-release.json").unlink(missing_ok=True)
            build_headless_macos_python(platform, output)
    else:
        download(platform["pythonUrl"], output / "python.tar.gz", platform["pythonSha256"])
        with tarfile.open(output / "python.tar.gz") as archive:
            archive.extractall(output, filter="data")
    if not include_office:
        return
    download(lock["wordPerfectFixture"]["url"], output / "wp6.wpd", lock["wordPerfectFixture"]["sha256"])
    installer = output / ("office.dmg" if target.startswith("darwin") else "office.msi" if target.startswith("win") else "office.tar.gz")
    download(platform["officeUrl"], installer, platform["officeSha256"])
    with tempfile.TemporaryDirectory(prefix="semantica-office-install-") as temporary:
        scratch = Path(temporary)
        if target.startswith("darwin"):
            mount = scratch / "mounted"
            subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", str(mount), str(installer)], check=True)
            try:
                shutil.copytree(mount / "LibreOffice.app", output / "office", symlinks=False)
            finally:
                subprocess.run(["hdiutil", "detach", str(mount)], check=True)
        elif target.startswith("win"):
            subprocess.run(["msiexec.exe", "/a", str(installer.resolve()), "/qn", f"TARGETDIR={scratch}"], check=True)
            executable = next(scratch.rglob("soffice.com"))
            shutil.copytree(executable.parent.parent, output / "office", symlinks=False)
        else:
            with tarfile.open(installer) as archive:
                archive.extractall(scratch, filter="data")
            unpacked = scratch / "unpacked"
            for package in scratch.rglob("*.deb"):
                subprocess.run(["dpkg-deb", "-x", str(package), str(unpacked)], check=True)
            office = next((unpacked / "opt").glob("libreoffice*"))
            shutil.copytree(office, output / "office", symlinks=False)
    (output / "office-release.json").write_text(json.dumps({"version": lock["officeVersion"], "executable": platform["officeExecutable"],
        "url": platform["officeUrl"], "sha256": platform["officeSha256"]}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["darwin-arm64", "linux-x64", "linux-arm64", "win-x64"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--office", action="store_true", help="also prepare the independently released Office capability")
    args = parser.parse_args()
    prepare(args.target, args.output, include_office=args.office)
