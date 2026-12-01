"""Regression tests for explicit in-memory Explorer snapshot replacement."""

import json

import pytest

from semantica.context.context_graph import ContextGraph

pytest.importorskip("fastapi")

from semantica.explorer.app import create_app  # noqa: E402
from semantica.explorer.session import GraphSession  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402


def _graph_file(nodes, edges=()):
    return json.dumps({"nodes": list(nodes), "edges": list(edges)})


def _post(client, payload, mode=None):
    params = {"mode": mode} if mode else None
    return client.post(
        "/api/import",
        params=params,
        files={"file": ("graph.json", payload, "application/json")},
    )


@pytest.fixture
def session():
    graph = ContextGraph(advanced_analytics=False)
    result = GraphSession(graph)
    result.add_nodes_and_edges(
        [
            {"id": "A", "type": "entity", "properties": {"content": "stale apple"}},
            {"id": "K", "type": "entity", "properties": {"content": "kept kiwi"}},
        ],
        [{"source_id": "A", "target_id": "K", "type": "related_to"}],
    )
    return result


@pytest.fixture
def client(session):
    with TestClient(create_app(session=session)) as test_client:
        yield test_client


_UPDATED = _graph_file(
    [
        {"id": "K", "type": "entity", "text": "kept kiwi"},
        {"id": "B", "type": "entity", "text": "brand new banana"},
    ],
    [{"source": "K", "target": "B", "type": "related_to"}],
)


def test_add_remains_default_and_does_not_remove_existing_data(client, session):
    response = _post(client, _UPDATED)

    assert response.status_code == 200
    assert response.json()["mode"] == "add"
    assert response.json()["nodes_removed"] == 0
    assert set(session.graph.nodes) == {"A", "K", "B"}


def test_replace_reports_counts_refreshes_search_and_removes_annotations(client, session):
    removed_annotation = session.add_annotation({"node_id": "A", "content": "old"})
    kept_annotation = session.add_annotation({"node_id": "K", "content": "keep"})
    session.graph._analytics_cache["centrality"] = {"A": 1.0}
    response = _post(client, _UPDATED, mode="replace")

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "replace"
    assert (body["nodes_added"], body["nodes_removed"]) == (1, 1)
    assert (body["edges_added"], body["edges_removed"]) == (1, 1)
    assert body["annotations_removed"] == 1
    assert set(session.graph.nodes) == {"K", "B"}
    assert session.get_annotation(removed_annotation) is None
    assert session.get_annotation(kept_annotation) is not None
    assert session.graph._analytics_cache == {}
    matches, _ = session._search_index.search("stale", limit=20, filters={})
    assert all(node_id != "A" for node_id, _score in matches)


@pytest.mark.parametrize("payload", ['{"nodes": [], "edges": []}', '{"nodes": [{"text": "no id"}]}'])
def test_empty_or_unloadable_replace_leaves_session_untouched(client, session, payload):
    before = set(session.graph.nodes)

    response = _post(client, payload, mode="replace")

    assert response.status_code == 422
    assert set(session.graph.nodes) == before
    assert len(session.graph.edges) == 1


def test_replace_publishes_removals_to_live_graph_clients(client, session):
    removed_edge_id = session.graph.edges[0].edge_id
    with client.websocket_connect("/ws/graph-updates") as socket:
        assert socket.receive_json()["event"] == "connection_ack"
        response = _post(client, _UPDATED, mode="replace")
        assert response.status_code == 200

        events = []
        while True:
            data = socket.receive_json().get("data", {})
            events.append((data.get("event_type"), data.get("entity_id")))
            if data.get("event_type") == "RELOAD_GRAPH":
                break

    assert ("REMOVE_EDGE", removed_edge_id) in events
    assert ("REMOVE_NODE", "A") in events
    assert events[-1] == ("RELOAD_GRAPH", "")


def test_csv_replace_is_supported(client, session):
    response = client.post(
        "/api/import?mode=replace",
        files={"file": ("graph.csv", "id,type,content\nB,entity,Only B\n", "text/csv")},
    )

    assert response.status_code == 200
    assert set(session.graph.nodes) == {"B"}

