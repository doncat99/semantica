"""Contract tests for canonical MCP refresh of persisted graph publications."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from semantica.context.context_graph import ContextGraph
from semantica_mcp.mcp import session
from semantica_mcp.mcp.tools.graph import handle_add_entity


def _write_graph(path, node_id: str) -> None:
    graph = ContextGraph(advanced_analytics=False)
    graph.add_node(node_id, node_type="entity", label=node_id)
    graph.save_to_file(path)


def _reset() -> None:
    session.reset_graph()


def test_refresh_replaces_graph_in_canonical_mcp_session(tmp_path, monkeypatch):
    path = tmp_path / "graph.json"
    _write_graph(path, "published:first")
    monkeypatch.setenv("SEMANTICA_KG_PATH", str(path))
    _reset()
    try:
        initial = session.get_graph()
        assert initial.has_node("published:first")
        _write_graph(path, "published:second")
        refreshed = session.get_graph()
        assert refreshed is not initial
        assert refreshed.has_node("published:second")
        assert not refreshed.has_node("published:first")
    finally:
        _reset()


def test_failed_refresh_recovers_after_source_repair(tmp_path, monkeypatch):
    path = tmp_path / "graph.json"
    _write_graph(path, "published:before")
    monkeypatch.setenv("SEMANTICA_KG_PATH", str(path))
    _reset()
    try:
        accepted = session.get_graph()
        path.write_text("{invalid json", encoding="utf-8")
        with pytest.raises(ValueError):
            session.get_graph()
        _write_graph(path, "published:repaired")
        repaired = session.get_graph()
        assert repaired is not accepted
        assert repaired.has_node("published:repaired")
    finally:
        _reset()


def test_mutation_refuses_to_overwrite_publication_created_during_mutation(
    tmp_path, monkeypatch
):
    path = tmp_path / "graph.json"
    _write_graph(path, "published:base")
    monkeypatch.setenv("SEMANTICA_KG_PATH", str(path))
    _reset()
    try:
        graph = session.get_graph()
        native_add = ContextGraph.add_node

        def publish_after_add(mutated_graph, *args, **kwargs):
            result = native_add(mutated_graph, *args, **kwargs)
            if mutated_graph is graph:
                _write_graph(path, "published:concurrent")
            return result

        with patch.object(ContextGraph, "add_node", new=publish_after_add):
            result = handle_add_entity({"id": "client:mutation", "label": "Client mutation"})

        assert "Mutation rolled back" in result.get("error", "")
        persisted = ContextGraph(advanced_analytics=False)
        persisted.load_from_file(path)
        assert persisted.has_node("published:concurrent")
        recovered = session.get_graph()
        assert recovered.has_node("published:concurrent")
        assert not recovered.has_node("client:mutation")
    finally:
        _reset()
