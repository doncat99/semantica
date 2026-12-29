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
def test_worker_locks_exclude_unused_logging_and_toml_packages(lock_path):
    packages = {
        canonicalize_name(Requirement(line).name)
        for line in lock_path.read_text().splitlines()
        if line and not line[0].isspace() and not line.startswith(("#", "--"))
    }
    assert not packages & {"loguru", "structlog", "toml"}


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
