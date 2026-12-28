"""Regression tests for metadata filtering during sqlite-vec KNN search."""

import numpy as np
import pytest

from semantica.vector_store import MetadataFilter, VectorStore
from semantica.utils.exceptions import ValidationError
from semantica.vector_store.sqlite_vec_store import SQLITE_VEC_AVAILABLE, SQLiteVecStore

pytestmark = pytest.mark.skipif(
    not SQLITE_VEC_AVAILABLE, reason="sqlite-vec not available"
)


@pytest.fixture(params=["cosine", "l2"])
def filtered_store(tmp_path, request):
    with SQLiteVecStore(
        str(tmp_path / "vectors.db"),
        "vectors",
        dimension=2,
        distance_metric=request.param,
    ) as store:
        store.add(
            [[1, 0], [1, 0.1], [1, 1], [0, 1], [1, 0.2]],
            ids=["excluded", "partial", "near", "far", "missing"],
            metadata=[
                {"category": "other", "active": False, "rank": 0},
                {"category": "team's", "active": False, "rank": 1},
                {"category": "team's", "active": True, "rank": 2},
                {"category": "team's", "active": True, "rank": 2},
                {},
            ],
        )
        yield store


@pytest.mark.parametrize("top_k", [1, 2, 10])
@pytest.mark.parametrize(
    "metadata_filter",
    [{"active": True}, {"rank": 2}, {"category": "team's", "active": True}],
)
def test_search_filters_candidates_before_top_k(filtered_store, top_k, metadata_filter):
    results = filtered_store.search(
        np.array([1.0, 0.0]), top_k=top_k, filter=metadata_filter
    )

    assert [result["id"] for result in results] == ["near", "far"][:top_k]
    assert all(result["metadata"]["active"] is True for result in results)
    scores = [result["score"] for result in results]
    assert scores == sorted(scores, reverse=True)


def test_facade_filtered_search_after_reopen(filtered_store):
    filtered_store.close()
    store = VectorStore(
        backend="sqlite",
        db_path=filtered_store.db_path,
        table_name=filtered_store.table_name,
        dimension=2,
        distance_metric=filtered_store.distance_metric,
        read_only=True,
    )
    try:
        results = store.search_vectors(
            np.array([1.0, 0.0]), k=2, filter={"active": True}
        )
        assert [result["id"] for result in results] == ["near", "far"]
        results = store.search_vectors(
            np.array([1.0, 0.0]), k=2,
            metadata_filter=MetadataFilter().gte("rank", 2),
        )
        assert [result["id"] for result in results] == ["near", "far"]
    finally:
        store._backend_store.close()


def test_search_with_no_matching_candidates(filtered_store):
    assert (
        filtered_store.search(
            np.array([1.0, 0.0]), top_k=2, filter={"category": "absent"}
        )
        == []
    )


@pytest.mark.parametrize(
    "condition,expected",
    [
        (("rank", "eq", 2), ["near", "far"]),
        (("rank", "ne", 0), ["partial", "near", "far"]),
        (("rank", "gt", 1), ["near", "far"]),
        (("rank", "gte", 1), ["partial", "near", "far"]),
        (("rank", "lt", 1), ["excluded"]),
        (("rank", "lte", 1), ["excluded", "partial"]),
        (("rank", "in", [1, 2]), ["partial", "near", "far"]),
        (("category", "contains", "team"), ["partial", "near", "far"]),
        (("active", "eq", True), ["near", "far"]),
        (("missing", "eq", None), []),
    ],
)
def test_hybrid_conditions_filter_before_ranking(filtered_store, condition, expected):
    results = filtered_store.search(
        np.array([1.0, 0.0]), top_k=10,
        metadata_filter=MetadataFilter().add_condition(*condition),
    )
    assert [r["id"] for r in results] == expected


def test_native_and_hybrid_filters_intersect_without_callback_leak(filtered_store):
    query = np.array([1.0, 0.0])
    results = filtered_store.search(
        query, top_k=1, filter={"category": "team's"},
        metadata_filter=MetadataFilter().eq("active", True),
    )
    assert [r["id"] for r in results] == ["near"]
    results = filtered_store.search(
        query, top_k=1, metadata_filter=MetadataFilter().eq("active", False),
    )
    assert [r["id"] for r in results] == ["excluded"]
    assert filtered_store.search(query, top_k=1)[0]["id"] == "excluded"


@pytest.mark.parametrize("top_k", [0, -1, 4097, True, 1.5])
def test_sqlite_knn_limit_is_an_explicit_validation_error(filtered_store, top_k):
    with pytest.raises(ValidationError, match="between 1 and 4096"):
        filtered_store.search(np.array([1.0, 0.0]), top_k=top_k)


@pytest.mark.parametrize(
    "condition",
    [
        ("nullable", "eq", None),
        ("details", "eq", {"b": 2, "a": 1}),
        ("tags", "eq", ["chosen", "org"]),
        ("tags", "contains", "chosen"),
        ("odd'key", "eq", "value"),
    ],
)
def test_hybrid_predicate_preserves_json_and_literal_key_semantics(filtered_store, condition):
    filtered_store.add(
        [[1, 0]], ids=["json"], metadata=[{
            "nullable": None, "details": {"a": 1, "b": 2},
            "tags": ["chosen", "org"], "odd'key": "value",
        }],
    )
    results = filtered_store.search(
        np.array([1.0, 0.0]), top_k=1,
        metadata_filter=MetadataFilter().add_condition(*condition),
    )
    assert [r["id"] for r in results] == ["json"]


def test_failed_hybrid_predicate_does_not_poison_the_connection(filtered_store):
    from semantica.utils.exceptions import ProcessingError

    query = np.array([1.0, 0.0])
    with pytest.raises(ProcessingError):
        filtered_store.search(
            query, metadata_filter=MetadataFilter().gt("rank", "not a number"),
        )
    assert filtered_store.search(query, top_k=1)[0]["id"] == "excluded"
