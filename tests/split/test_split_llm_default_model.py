from unittest.mock import Mock

import semantica.split.methods as split_methods
from semantica.semantic_extract.providers import DEFAULT_OPENAI_MODEL


def test_split_llm_uses_current_default_model(monkeypatch):
    provider = Mock()
    provider.generate.return_value = ""
    create_provider = Mock(return_value=provider)
    monkeypatch.setattr(split_methods, "SEMANTIC_EXTRACT_AVAILABLE", True)
    monkeypatch.setattr(split_methods, "create_provider", create_provider)

    split_methods.split_llm("Short text", chunk_size=100)

    create_provider.assert_called_once_with("openai", model=DEFAULT_OPENAI_MODEL)


def test_split_llm_preserves_explicit_model(monkeypatch):
    provider = Mock()
    provider.generate.return_value = ""
    create_provider = Mock(return_value=provider)
    monkeypatch.setattr(split_methods, "SEMANTIC_EXTRACT_AVAILABLE", True)
    monkeypatch.setattr(split_methods, "create_provider", create_provider)

    split_methods.split_llm("Short text", chunk_size=100, model="gpt-test")

    create_provider.assert_called_once_with("openai", model="gpt-test")
