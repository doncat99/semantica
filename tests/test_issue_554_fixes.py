"""
Tests for issue #554: NERExtractor LLM method returning pattern-based output.

Three bugs fixed:
  1. ner_extractor.py – exc_info=True missing on method-failure warning
  2. providers.py OpenAIProvider.generate_structured – forced response_format=json_object
     even for custom gateway base_url endpoints that don't support it
  3. OpenAIProvider.generate_typed uses native schema parsing and propagates
     failures without issuing a second request through a different path.

These tests use Pydantic schemas and mock clients without network requests.
"""

import json
import sys
import os
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from semantica.semantic_extract.ner_extractor import NERExtractor
from semantica.semantic_extract.providers import OpenAIProvider
from semantica.utils.exceptions import ProcessingError
from semantica.utils.logging import get_logger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_entity_response(entities):
    """Return a mock that looks like an EntitiesResponse Pydantic model."""
    mock_resp = MagicMock()
    mock_resp.entities = [
        MagicMock(
            text=e["text"],
            label=e["label"],
            confidence=e.get("confidence", 0.9),
            start=e.get("start", 0),
            end=e.get("end", len(e["text"])),
        )
        for e in entities
    ]
    return mock_resp


def _bare_openai_provider(base_url=None):
    """
    Build an OpenAIProvider without invoking _init_client (no openai package needed).
    """
    provider = object.__new__(OpenAIProvider)
    provider.config = {}
    provider.logger = get_logger("test_provider")
    provider.api_key = "test-key"
    provider.model = "test-model"
    provider.base_url = base_url
    provider.client = MagicMock()
    return provider


class _StubEntityOut:
    def __init__(self, text, label, confidence):
        self.text = text
        self.label = label
        self.confidence = confidence


class _StubEntitiesResponse:
    """
    Minimal pydantic-like schema stub usable without pydantic installed.

    The class-level `entities = None` is required so that
    `hasattr(schema, "entities")` returns True inside generate_typed's
    auto-wrap logic.
    """

    model_fields = {"entities": None}
    entities = None  # class-level placeholder — mirrors pydantic field descriptor

    def __init__(self, entities):
        self.entities = entities

    @classmethod
    def model_validate(cls, data, context=None):
        if not isinstance(data, dict) or "entities" not in data:
            raise ValueError(f"Expected dict with 'entities' key, got: {data!r}")
        return cls([_StubEntityOut(**e) for e in data["entities"]])


# ---------------------------------------------------------------------------
# Bug 1 – exc_info=True on method failure in NERExtractor
# ---------------------------------------------------------------------------

class TestBug1ExcInfoOnMethodFailure(unittest.TestCase):
    """
    NERExtractor.extract_entities must log the full traceback when a method
    raises, not just the single-line message.  Without exc_info=True the user
    sees 'Method llm failed: <msg>' but no root cause.
    """

    @patch("semantica.semantic_extract.methods.create_provider")
    def test_traceback_logged_on_llm_failure(self, mock_create):
        """Full traceback must appear in the log when the LLM method fails."""
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.side_effect = RuntimeError("gateway timeout")
        mock_create.return_value = mock_llm

        extractor = NERExtractor(method="llm", provider="openai", llm_model="test-model")

        with self.assertLogs("semantica.ner_extractor", level="WARNING") as log_ctx:
            extractor.extract_entities("Hello World.")

        has_traceback = any(r.exc_info is not None for r in log_ctx.records)
        self.assertTrue(
            has_traceback,
            "Expected a WARNING record with exc_info set, but none found. "
            "Ensure exc_info=True is in the method-failure warning call.",
        )

    @patch("semantica.semantic_extract.methods.create_provider")
    def test_failure_message_contains_method_name(self, mock_create):
        """Warning message must identify which method failed."""
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.side_effect = ProcessingError("schema mismatch")
        mock_create.return_value = mock_llm

        extractor = NERExtractor(method="llm", provider="openai", llm_model="test-model")

        with self.assertLogs("semantica.ner_extractor", level="WARNING") as log_ctx:
            extractor.extract_entities("Hello World.")

        messages = " ".join(r.getMessage() for r in log_ctx.records)
        self.assertIn("llm", messages.lower())

    @patch("semantica.semantic_extract.methods.create_provider")
    def test_fallback_to_pattern_on_llm_failure(self, mock_create):
        """After LLM failure the extractor must still return results, not raise."""
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.side_effect = ProcessingError("instructor failed")
        mock_create.return_value = mock_llm

        extractor = NERExtractor(method="llm", provider="openai", llm_model="test-model")

        with self.assertLogs("semantica.ner_extractor", level="WARNING"):
            result = extractor.extract_entities(
                "John Smith visited Microsoft in New York."
            )

        self.assertIsInstance(result, list)
        methods = {e.metadata.get("extraction_method") for e in result}
        self.assertTrue(
            methods <= {"pattern", "last_resort_pattern"},
            f"Unexpected extraction_method values after fallback: {methods}",
        )

    @patch("semantica.semantic_extract.methods.EntitiesResponse",
           _StubEntitiesResponse, create=True)
    @patch("semantica.semantic_extract.methods.SCHEMAS_AVAILABLE", True)
    @patch("semantica.semantic_extract.methods.create_provider")
    def test_llm_success_returns_llm_typed_metadata(self, mock_create):
        """When LLM succeeds, entities must carry extraction_method='llm_typed'."""
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.return_value = _make_entity_response([
            {"text": "John Smith", "label": "PERSON", "confidence": 0.95},
            {"text": "Microsoft",  "label": "ORG",    "confidence": 0.90},
        ])
        mock_create.return_value = mock_llm

        extractor = NERExtractor(method="llm", provider="openai", llm_model="test-model")
        result = extractor.extract_entities("John Smith visited Microsoft.")

        self.assertGreaterEqual(len(result), 1)
        for e in result:
            self.assertEqual(
                e.metadata.get("extraction_method"), "llm_typed",
                f"Expected llm_typed, got {e.metadata}",
            )


# ---------------------------------------------------------------------------
# Bug 2 – OpenAIProvider.generate_structured must not send response_format
#          when base_url (custom gateway) is set
# ---------------------------------------------------------------------------

class TestBug2GenerateStructuredCustomGateway(unittest.TestCase):
    """
    generate_structured always added response_format=json_object even for
    custom gateways that don't support it.  After the fix, it is omitted when
    base_url is set.
    """

    def _capture_create_kwargs(self, provider, prompt="Extract entities."):
        """Run generate_structured and return kwargs sent to the API."""
        captured = {}
        payload = json.dumps({
            "entities": [{"text": "Alice", "label": "PERSON", "confidence": 0.9}]
        })
        resp = MagicMock()
        resp.choices[0].message.content = payload

        def fake_create(**kwargs):
            captured.update(kwargs)
            return resp

        provider.client.chat.completions.create.side_effect = fake_create
        provider.generate_structured(prompt)
        return captured

    def test_standard_endpoint_sends_response_format(self):
        """Standard OpenAI (no base_url) must still send response_format=json_object."""
        provider = _bare_openai_provider(base_url=None)
        kwargs = self._capture_create_kwargs(provider)
        self.assertIn(
            "response_format", kwargs,
            "Standard endpoint must send response_format=json_object",
        )
        self.assertEqual(kwargs["response_format"], {"type": "json_object"})

    def test_custom_gateway_omits_response_format(self):
        """Custom gateway (base_url set) must NOT send response_format."""
        provider = _bare_openai_provider(
            base_url="https://qa-llmgateway.local/api/v1beta/llm/messages"
        )
        kwargs = self._capture_create_kwargs(provider)
        self.assertNotIn(
            "response_format", kwargs,
            "Custom gateway must not receive response_format=json_object — "
            "many gateways reject this parameter, causing silent fallback.",
        )

    def test_custom_localhost_gateway_omits_response_format(self):
        """Any non-None base_url must suppress response_format."""
        provider = _bare_openai_provider(base_url="http://localhost:8080/v1")
        kwargs = self._capture_create_kwargs(provider)
        self.assertNotIn("response_format", kwargs)

    def test_generate_structured_parses_json_without_response_format(self):
        """Result must still be parsed correctly even without response_format."""
        provider = _bare_openai_provider(
            base_url="https://qa-llmgateway.local/api/v1beta"
        )
        payload = {"entities": [{"text": "Bob", "label": "PERSON", "confidence": 0.8}]}
        resp = MagicMock()
        resp.choices[0].message.content = json.dumps(payload)
        provider.client.chat.completions.create.return_value = resp

        result = provider.generate_structured("Find entities.")
        self.assertEqual(result, payload)

    def test_standard_endpoint_result_unchanged(self):
        """Standard-endpoint path must still return correct data."""
        provider = _bare_openai_provider(base_url=None)
        payload = {"entities": [{"text": "Eve", "label": "PERSON", "confidence": 0.7}]}
        resp = MagicMock()
        resp.choices[0].message.content = json.dumps(payload)
        provider.client.chat.completions.create.return_value = resp

        result = provider.generate_structured("Find entities.")
        self.assertEqual(result, payload)

    def test_invalid_base_url_scheme_raises(self):
        """Non-HTTP(S) base_url must be rejected at init time to prevent SSRF."""
        for bad_url in ("file:///etc/passwd", "ftp://internal.host/v1", "javascript:void"):
            with self.assertRaises(ValueError, msg=f"Expected ValueError for {bad_url!r}"):
                provider = object.__new__(OpenAIProvider)
                provider.config = {}
                provider.logger = get_logger("test_provider")
                provider.api_key = "test-key"
                provider.model = "test-model"
                provider.base_url = bad_url
                provider.client = None
                provider._init_client()

    def test_valid_http_base_url_accepted(self):
        """http:// and https:// base_url values must pass validation."""
        for good_url in ("https://gateway.corp/api/v1", "http://localhost:8080/v1"):
            provider = object.__new__(OpenAIProvider)
            provider.config = {}
            provider.logger = get_logger("test_provider")
            provider.api_key = "test-key"
            provider.model = "test-model"
            provider.base_url = good_url
            provider.client = None
            # _init_client will fail to import openai (not installed) but must
            # not raise ValueError before reaching the import
            try:
                provider._init_client()
            except ValueError:
                self.fail(f"_init_client raised ValueError for valid URL {good_url!r}")
            except Exception:
                pass  # ImportError / OSError from missing openai package is expected


# ---------------------------------------------------------------------------
# Native typed output supersedes the old structured/plain fallback contract.
# ---------------------------------------------------------------------------
class TestNativeTypedOutput(unittest.TestCase):
    def setUp(self):
        from pydantic import BaseModel

        class Entities(BaseModel):
            entities: list[dict]

        self.schema = Entities
        self.provider = _bare_openai_provider(base_url="https://gateway.local/api/v1")
        self.provider.generate = MagicMock(side_effect=AssertionError("unexpected plain request"))
        self.provider.generate_structured = MagicMock(side_effect=AssertionError("unexpected structured request"))

    def test_native_parse_returns_validated_response(self):
        from types import SimpleNamespace
        expected = self.schema(entities=[dict(text="Alice", label="PERSON")])
        self.provider.client.chat.completions.parse.return_value = SimpleNamespace(choices=[
            SimpleNamespace(finish_reason="stop", message=SimpleNamespace(refusal=None, parsed=expected))])
        result = self.provider.generate_typed("Extract entities.", self.schema)
        self.assertIs(result, expected)
        self.assertIs(self.provider.client.chat.completions.parse.call_args.kwargs['response_format'], self.schema)
        self.provider.generate.assert_not_called()
        self.provider.generate_structured.assert_not_called()

    def test_gateway_rejection_does_not_change_request_path(self):
        error = ProcessingError("response_format rejected")
        self.provider.client.chat.completions.parse.side_effect = error
        with self.assertRaises(ProcessingError) as raised:
            self.provider.generate_typed("Extract entities.", self.schema, max_retries=3)
        self.assertIs(raised.exception, error)
        self.provider.client.chat.completions.parse.assert_called_once()
        self.provider.generate.assert_not_called()
        self.provider.generate_structured.assert_not_called()

    def test_refused_and_truncated_outputs_are_rejected(self):
        from types import SimpleNamespace
        for finish, refusal, parsed in (("stop", "refused", None), ("length", None, None), ("stop", None, None)):
            with self.subTest(finish=finish, refusal=refusal):
                self.provider.client.chat.completions.parse.return_value = SimpleNamespace(choices=[
                    SimpleNamespace(finish_reason=finish, message=SimpleNamespace(refusal=refusal, parsed=parsed))])
                with self.assertRaises(ProcessingError):
                    self.provider.generate_typed("Extract entities.", self.schema)

    def test_stub_schema_is_rejected_before_request(self):
        with self.assertRaises(TypeError):
            self.provider.generate_typed("Extract entities.", _StubEntitiesResponse)
        self.provider.client.chat.completions.parse.assert_not_called()


# ---------------------------------------------------------------------------
# Integration – all three fixes working together
# ---------------------------------------------------------------------------

class TestIssue554EndToEnd(unittest.TestCase):
    """
    Simulate harshalizode's exact scenario:
      - NERExtractor(method="llm", provider="openai", base_url="custom-gateway")
      - instructor fails / generate_typed is mocked to succeed
      - Returned entities must carry extraction_method="llm_typed", not "pattern"
    """

    @patch("semantica.semantic_extract.methods.EntitiesResponse",
           _StubEntitiesResponse, create=True)
    @patch("semantica.semantic_extract.methods.SCHEMAS_AVAILABLE", True)
    @patch("semantica.semantic_extract.methods.create_provider")
    def test_custom_gateway_returns_llm_entities_not_pattern(self, mock_create):
        """
        End-to-end: custom gateway produces LLM entities, NOT pattern-fallback.
        """
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.return_value = _make_entity_response([
            {"text": "Miss Theodora Clare", "label": "PERSON",   "confidence": 0.95},
            {"text": "Cedar Lodge",          "label": "LOCATION", "confidence": 0.95},
            {"text": "India",                "label": "GPE",      "confidence": 0.95},
        ])
        mock_create.return_value = mock_llm

        extractor = NERExtractor(
            method="llm",
            provider="openai",
            llm_model="Llama-4-Scout",
            base_url="https://qa-llmgateway.local/api/v1beta/llm/messages",
            entity_types=["PERSON", "LOCATION", "GPE"],
        )

        result = extractor.extract_entities(
            "Miss Theodora Clare arrived at Cedar Lodge. She had spent five years in India."
        )

        # At least some LLM entities must come through
        self.assertGreater(len(result), 0)

        # None should carry pattern metadata
        for e in result:
            self.assertNotEqual(
                e.metadata.get("extraction_method"), "pattern",
                f"Entity {e.text!r} must not have extraction_method='pattern'; "
                f"got metadata={e.metadata}",
            )

        # Must include at least the PERSON entity
        labels = {e.label for e in result}
        self.assertIn("PERSON", labels)

    @patch("semantica.semantic_extract.methods.create_provider")
    def test_instructor_failure_logged_with_traceback(self, mock_create):
        """
        When instructor / generate_typed fails, the warning must carry exc_info
        so the user can diagnose the root cause from logs alone.
        """
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.side_effect = ProcessingError(
            "instructor: response_format not supported by gateway"
        )
        mock_create.return_value = mock_llm

        extractor = NERExtractor(
            method="llm",
            provider="openai",
            llm_model="Llama-4-Scout",
            base_url="https://qa-llmgateway.local/api/v1beta/llm/messages",
        )

        with self.assertLogs("semantica.ner_extractor", level="WARNING") as log_ctx:
            result = extractor.extract_entities(
                "John Smith visited Microsoft in Seattle."
            )

        has_traceback = any(r.exc_info is not None for r in log_ctx.records)
        self.assertTrue(
            has_traceback,
            "Warning log must carry exc_info so the gateway error is diagnosable.",
        )
        self.assertIsInstance(result, list)

    @patch("semantica.semantic_extract.methods.EntitiesResponse",
           _StubEntitiesResponse, create=True)
    @patch("semantica.semantic_extract.methods.SCHEMAS_AVAILABLE", True)
    @patch("semantica.semantic_extract.methods.create_provider")
    def test_fallback_chain_llm_then_pattern(self, mock_create):
        """
        With method=["llm", "pattern"], LLM failure falls through to pattern —
        not raise — and pattern entities are returned.
        """
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.generate_typed.side_effect = ProcessingError("timeout")
        mock_create.return_value = mock_llm

        extractor = NERExtractor(
            method=["llm", "pattern"],
            provider="openai",
            llm_model="test-model",
        )

        with self.assertLogs("semantica.ner_extractor", level="WARNING"):
            result = extractor.extract_entities(
                "Barack Obama visited the United States Capitol."
            )

        self.assertIsInstance(result, list)
        self.assertGreater(len(result), 0, "Pattern method should extract something")


if __name__ == "__main__":
    unittest.main(verbosity=2)
