
def test_export_and_graph_store_imports():
    from semantica.export.methods import export_yaml
    from semantica.graph_store.graph_store import GraphStore

    assert callable(export_yaml)
    assert callable(GraphStore)
