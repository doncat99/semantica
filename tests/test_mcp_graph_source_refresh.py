"""Contract tests for opt-in MCP refresh of persisted graph publications."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from semantica.context.context_graph import ContextGraph


def _write_graph(path, node_id: str) -> None:
    graph = ContextGraph(advanced_analytics=False)
    graph.add_node(node_id, node_type="entity", label=node_id)
    graph.save_to_file(path)


@pytest.mark.parametrize("entrypoint", ["console", "package"])
def test_opt_in_refresh_replaces_graph_in_both_mcp_sessions(
    tmp_path, monkeypatch, entrypoint
):
    path = tmp_path / "graph.json"
    _write_graph(path, "published:first")
    monkeypatch.setenv("SEMANTICA_KG_PATH", str(path))
    monkeypatch.setenv("SEMANTICA_KG_AUTO_RELOAD", "true")

    if entrypoint == "console":
        from semantica import mcp_server as session

        session._graph = None
        session._graph_cache = None
        get_graph = session._get_graph

        def reset():
            session._graph = None
            session._graph_cache = None
            session._kg_load_ok = True
    else:
        from semantica_mcp.mcp import session

        get_graph = session.get_graph
        reset = session.reset_graph

    try:
        initial = get_graph()
        assert initial.has_node("published:first")
        _write_graph(path, "published:second")
        refreshed = get_graph()
        assert refreshed is not initial
        assert refreshed.has_node("published:second")
        assert not refreshed.has_node("published:first")
    finally:
        reset()


@pytest.mark.parametrize("entrypoint", ["console", "package"])
def test_failed_refresh_recovers_after_source_repair(tmp_path, monkeypatch, entrypoint):
    path = tmp_path / "graph.json"
    _write_graph(path, "published:before")
    monkeypatch.setenv("SEMANTICA_KG_PATH", str(path))
    monkeypatch.setenv("SEMANTICA_KG_AUTO_RELOAD", "true")

    if entrypoint == "console":
        from semantica import mcp_server as session

        session._graph = None
        session._graph_cache = None
        get_graph = session._get_graph

        def reset():
            session._graph = None
            session._graph_cache = None
            session._kg_load_ok = True
    else:
        from semantica_mcp.mcp import session

        get_graph = session.get_graph
        reset = session.reset_graph

    try:
        accepted = get_graph()
        path.write_text("{invalid json", encoding="utf-8")
        with pytest.raises(ValueError):
            get_graph()
        _write_graph(path, "published:repaired")
        repaired = get_graph()
        assert repaired is not accepted
        assert repaired.has_node("published:repaired")
    finally:
        reset()


@pytest.mark.parametrize("entrypoint", ["console", "package"])
def test_mutation_refuses_to_overwrite_publication_created_during_mutation(
    tmp_path, monkeypatch, entrypoint
):
    path = tmp_path / "graph.json"
    _write_graph(path, "published:base")
    monkeypatch.setenv("SEMANTICA_KG_PATH", str(path))
    monkeypatch.setenv("SEMANTICA_KG_AUTO_RELOAD", "true")

    if entrypoint == "console":
        from semantica import mcp_server as session

        session._graph = None
        session._graph_cache = None
        handler = session._tool_add_entity
        get_graph = session._get_graph

        def reset():
            session._graph = None
            session._graph_cache = None
            session._kg_load_ok = True
    else:
        from semantica_mcp.mcp import session
        from semantica_mcp.mcp.tools.graph import handle_add_entity

        handler = handle_add_entity
        get_graph = session.get_graph
        reset = session.reset_graph

    try:
        graph = get_graph()
        native_add = ContextGraph.add_node

        def publish_after_add(mutated_graph, *args, **kwargs):
            result = native_add(mutated_graph, *args, **kwargs)
            if mutated_graph is graph:
                _write_graph(path, "published:concurrent")
            return result

        with patch.object(ContextGraph, "add_node", new=publish_after_add):
            result = handler({"id": "client:mutation", "label": "Client mutation"})

        assert "Mutation rolled back" in result.get("error", "")
        persisted = ContextGraph(advanced_analytics=False)
        persisted.load_from_file(path)
        assert persisted.has_node("published:concurrent")
        recovered = get_graph()
        assert recovered.has_node("published:concurrent")
        assert not recovered.has_node("client:mutation")
    finally:
        reset()
