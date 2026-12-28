"""Run every full-suite module with bounded pytest process lifetimes."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys


ROOT_BATCH_SIZE = 1
DEDICATED_INTEGRATIONS = ("google_adk", "open_ontologies")


def groups(root: Path, scope: str) -> list[tuple[str, list[str]]]:
    tests = root / "tests"
    if scope == "root":
        files = sorted(path.relative_to(root).as_posix() for path in tests.glob("test_*.py"))
        return [(f"root-{offset // ROOT_BATCH_SIZE + 1}", files[offset:offset + ROOT_BATCH_SIZE])
                for offset in range(0, len(files), ROOT_BATCH_SIZE)]
    result = []
    for path in sorted(tests.iterdir()):
        if not path.is_dir() or not any(path.rglob("test_*.py")):
            continue
        # Native projection budgets include the parent; optional backend test
        # imports must not become part of that projection's process footprint.
        if path.name == "triplet_store":
            result.extend((f"{path.name}/{module.stem}", [module.relative_to(root).as_posix()])
                          for module in sorted(path.rglob("test_*.py")))
        else:
            result.append((path.name, [path.relative_to(root).as_posix()]))
    return result


def windows_deselections(root: Path) -> list[str]:
    if os.environ.get("RUNNER_OS") != "Windows":
        return []
    return [line.split("#", 1)[0].strip() for line in
            (root / ".github/full-suite-known-failures.txt").read_text().splitlines()
            if not line.lstrip().startswith("#") and "# windows-only" in line]


def shard_groups(selected: list[tuple[str, list[str]]], index: int, count: int):
    if count < 1 or not 0 <= index < count:
        raise ValueError('shard index must be in [0, shard count)')
    return selected[index::count]


def run(root: Path, scope: str, shard_index: int = 0, shard_count: int = 1) -> int:
    selected = shard_groups(groups(root, scope), shard_index, shard_count)
    deselect = [argument for node in windows_deselections(root) for argument in ("--deselect", node)]
    failed = []
    for name, paths in selected:
        print(f"::group::Full suite: {name}", flush=True)
        command = [sys.executable, "-m", "pytest", "-q", *paths, "--tb=short", "--durations=10", "-rfEX",
                   *[f"--ignore=tests/integrations/{name}" for name in DEDICATED_INTEGRATIONS],
                   *deselect]
        result = subprocess.run(command, cwd=root, check=False)
        print("::endgroup::", flush=True)
        if result.returncode:
            failed.append((name, result.returncode))
    if failed:
        print(f"Failed full-suite groups: {failed}", flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("root", "packages"), required=True)
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--shard-count", type=int, default=1)
    arguments = parser.parse_args()
    try:
        result = run(Path(__file__).resolve().parents[2], arguments.scope,
                     arguments.shard_index, arguments.shard_count)
    except ValueError as error:
        parser.error(str(error))
    raise SystemExit(result)
