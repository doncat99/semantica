"""The pip and uv locks must trust the same source distribution for shared pins."""

import re
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


@pytest.mark.parametrize("lock_path", sorted(
    (Path(__file__).resolve().parents[1] / ".github/requirements").glob("semantic-worker-*.lock")
), ids=lambda path: path.name)
def test_worker_locks_exclude_unconsumed_runtime_features(lock_path):
    packages = {
        canonicalize_name(Requirement(line).name)
        for line in lock_path.read_text().splitlines()
        if line and not line[0].isspace() and not line.startswith(("#", "--"))
    }
    assert not packages & {
        "loguru", "structlog", "toml", "docling", "faker", "polyfactory",
        "semchunk", "mpire", "multiprocess", "dill", "tree-sitter",
        "tree-sitter-c", "tree-sitter-python", "tree-sitter-javascript",
        "tree-sitter-typescript", "mail-parser", "python-oxmsg", "olefile", "watchfiles",
    }
    assert {"rtree", "docling-slim", "docling-ibm-models", "scikit-learn", "httptools"} <= packages
    assert ("uvloop" in packages) == ("win-x64" not in lock_path.name)


def test_requirements_hashes_match_uv_source_distributions():
    root = Path(__file__).resolve().parents[1]
    lock = tomllib.loads((root / "uv.lock").read_text())
    packages = {
        (canonicalize_name(p["name"]), p["version"]): p
        for p in lock["package"]
        if p.get("source", {}).get("registry") == "https://pypi.org/simple"
    }
    mismatches = []
    checked = 0
    text = (root / "requirements-ci.txt").read_text().replace("\\\n", " ")
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "--")):
            continue
        requirement = Requirement(line.split("--hash=", 1)[0].strip())
        pins = [s.version for s in requirement.specifier if s.operator == "=="]
        if len(pins) != 1:
            continue
        package = packages.get((canonicalize_name(requirement.name), pins[0]), {})
        digest = package.get("sdist", {}).get("hash")
        if digest is None:
            continue
        checked += 1
        if digest not in re.findall(r"--hash=(\S+)", line):
            mismatches.append(f"{requirement.name}=={pins[0]}")
    assert checked > 0, "No shared source distributions were checked"
    assert not mismatches, f"Source distribution hashes disagree: {mismatches}"


@pytest.mark.parametrize("profile", ["semantic-worker", "semantic-worker-cuda", "semantic-worker-directml"])
def test_worker_features_do_not_reenable_docling_standard(profile):
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    extras = config["optional-dependencies"]
    pending, seen, requirements = [profile], set(), []
    while pending:
        extra = pending.pop()
        if extra in seen:
            continue
        seen.add(extra)
        for value in extras[extra]:
            requirement = Requirement(value)
            if canonicalize_name(requirement.name) == "semantica":
                pending.extend(requirement.extras)
            else:
                requirements.append(requirement)
    assert not any(canonicalize_name(r.name) == "docling" for r in requirements)
    slim = [r for r in requirements if canonicalize_name(r.name) == "docling-slim"]
    assert len(slim) == 1
    assert slim[0].url and "#sha256=" in slim[0].url
    assert slim[0].extras == {"convert-core", "format-pdf", "models-local",
                              "feat-ocr-rapidocr", "format-office", "format-web"}
    assert all("standard" not in r.extras for r in requirements)


def test_explorer_keeps_acceleration_without_reload_extra():
    from packaging.markers import default_environment
    config = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    requirements = [Requirement(value) for value in config["project"]["optional-dependencies"]["explorer"]]
    assert not any(r.name == "uvicorn" and r.extras for r in requirements)
    for platform in ("darwin", "linux", "win32"):
        environment = default_environment() | {"sys_platform": platform, "platform_python_implementation": "CPython"}
        active = {r.name for r in requirements if not r.marker or r.marker.evaluate(environment)}
        assert {"uvicorn", "httptools", "websockets", "scikit-learn"} <= active
        assert ("uvloop" in active) == (platform != "win32")


@pytest.mark.parametrize("relative", ["requirements-ci.txt",
    ".github/requirements/explorer-extra-py311.txt",
    ".github/requirements/explorer-extra-py313.txt"])
def test_ci_locks_do_not_restore_retired_worker_dependencies(relative):
    root = Path(__file__).resolve().parents[1]
    packages = {
        canonicalize_name(Requirement(line.rstrip(" \\")).name)
        for line in (root / relative).read_text().splitlines()
        if line and not line[0].isspace() and not line.startswith(("#", "--"))
    }
    assert not packages & {"docling", "faker", "polyfactory", "semchunk", "mpire",
        "multiprocess", "dill", "tree-sitter", "tree-sitter-c", "tree-sitter-python",
        "tree-sitter-javascript", "tree-sitter-typescript", "mail-parser",
        "python-oxmsg", "olefile", "watchfiles"}
    assert {"httptools", "uvloop", "scikit-learn"} <= packages
