"""Cross-process contract for MCP, CLI and independent graph writers."""

from __future__ import annotations

import json
import multiprocessing
import os
import subprocess
import sys
import threading
import time

import pytest

from semantica.context import (
    ContextGraph,
    edit_graph_file,
    graph_file_lock,
    graph_lock_path,
)


def _write_external_revision(path: str, ready, release) -> None:
    from semantica.context import ContextGraph, graph_file_lock

    with graph_file_lock(path):
        ready.set()
        if not release.wait(10):
            raise TimeoutError("test did not release external writer")
        graph = ContextGraph(advanced_analytics=False)
        graph.load_from_file(path)
        graph.add_node("external:write", "entity", label="external")
        graph.save_to_file(path)


@pytest.mark.parametrize("entrypoint", ["console", "package"])
def test_mcp_mutation_waits_for_external_writer_then_reads_latest(tmp_path, entrypoint):
    path = tmp_path / "graph.json"
    initial = ContextGraph(advanced_analytics=False)
    initial.add_node("base", "entity", label="base")
    initial.save_to_file(path)

    ctx = multiprocessing.get_context("fork")
    ready = ctx.Event()
    release = ctx.Event()
    external = ctx.Process(
        target=_write_external_revision, args=(str(path), ready, release)
    )
    external.start()
    assert ready.wait(5)

    if entrypoint == "console":
        call = "from semantica import mcp_server; result=mcp_server._tool_add_entity({'id':'mcp:write'})"
    else:
        call = "from semantica_mcp.mcp.tools.graph import handle_add_entity; result=handle_add_entity({'id':'mcp:write'})"
    script = f"{call}; import json; print(json.dumps(result))"
    environment = os.environ.copy()
    environment.update(
        SEMANTICA_KG_PATH=str(path),
        PYTHONPATH=os.getcwd(),
    )
    mcp = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=os.getcwd(),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        time.sleep(0.25)
        assert mcp.poll() is None, (
            "MCP entered the graph transaction without the sidecar lock"
        )
    finally:
        release.set()
    stdout, stderr = mcp.communicate(timeout=15)
    external.join(timeout=10)
    assert external.exitcode == 0
    assert mcp.returncode == 0, stderr
    result = json.loads(stdout.strip())
    assert result["status"] == "added"
    assert result["id"] == "mcp:write"

    result = ContextGraph(advanced_analytics=False)
    result.load_from_file(path)
    assert result.has_node("base")
    assert result.has_node("external:write")
    assert result.has_node("mcp:write")
    assert graph_lock_path(path).name == "graph.json.lock"
    assert graph_lock_path(path).exists()


def test_independent_edit_graph_file_serializes_read_modify_write(tmp_path):
    path = tmp_path / "graph.json"
    graph = ContextGraph(advanced_analytics=False)
    graph.add_node("initial", "entity", label="initial")
    graph.save_to_file(path)

    edit_graph_file(
        path, lambda current: current.add_node("external:one", "entity", label="one")
    )
    edit_graph_file(
        path, lambda current: current.add_node("external:two", "entity", label="two")
    )

    persisted = ContextGraph(advanced_analytics=False)
    persisted.load_from_file(path)
    assert {"initial", "external:one", "external:two"}.issubset(
        {node["id"] for node in persisted.find_nodes()}
    )


def test_graph_lock_timeout_fails_closed_and_keeps_permanent_sidecar(tmp_path):
    path = tmp_path / "graph.json"
    acquired = threading.Event()
    release = threading.Event()

    def hold_lock():
        with graph_file_lock(path):
            acquired.set()
            release.wait(5)

    holder = threading.Thread(target=hold_lock)
    holder.start()
    assert acquired.wait(2)
    try:
        with pytest.raises(RuntimeError, match="Timed out waiting for graph lock"):
            with graph_file_lock(path, timeout=0.01):
                pytest.fail("timed-out writer must not enter the critical section")
    finally:
        release.set()
        holder.join(timeout=5)
    assert graph_lock_path(path).exists()


def test_graph_lock_preserves_transaction_oserror_and_releases_lock(tmp_path):
    path = tmp_path / "graph.json"
    error = IsADirectoryError("graph source is a directory")
    with pytest.raises(IsADirectoryError) as raised:
        with graph_file_lock(path):
            raise error
    assert raised.value is error
    with graph_file_lock(path, timeout=0):
        pass


def test_graph_lock_closes_descriptor_when_os_lock_fails(tmp_path, monkeypatch):
    import semantica.context._graph_file_lock as owner

    descriptors = []

    def fail_lock(fd):
        descriptors.append(fd)
        raise OSError("lock unavailable")

    with monkeypatch.context() as patcher:
        patcher.setattr(owner, "_try_lock", fail_lock)
        with pytest.raises(owner.GraphFileLockError, match="lock unavailable"):
            with graph_file_lock(tmp_path / "graph.json"):
                pytest.fail("failed lock must not enter transaction")
    with pytest.raises(OSError):
        os.fstat(descriptors[0])
