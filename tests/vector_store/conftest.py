"""Opt-in, model-free dependencies for vector workflow tests."""

import hashlib

import numpy as np
import pytest


@pytest.fixture
def offline_decision_embeddings(monkeypatch):
    """Exercise storage/retrieval with a stable 384-dimensional test double."""

    class FixtureEmbedder:
        def generate_embeddings(self, data, **options):
            if not isinstance(data, str):
                return np.array([self.generate_embeddings(text) for text in data])
            digest = hashlib.sha256(data.encode()).digest()
            vector = np.tile(np.frombuffer(digest, dtype=np.uint8), 12).astype(np.float32)
            return (vector + 1) / np.linalg.norm(vector + 1)

    monkeypatch.setattr(
        "semantica.vector_store.vector_store.EmbeddingGenerator", FixtureEmbedder
    )
    monkeypatch.setattr(
        "semantica.vector_store.decision_vector_methods._global_vector_store", None
    )
