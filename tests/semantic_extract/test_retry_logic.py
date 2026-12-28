
import unittest
from unittest.mock import MagicMock, patch
from typing import List
from pydantic import BaseModel
from semantica.semantic_extract import NERExtractor
from semantica.semantic_extract.methods import (
    extract_entities_llm, _extract_entities_chunked,
    extract_relations_llm, extract_triplets_llm,
)
from semantica.semantic_extract.providers import BaseProvider
from semantica.semantic_extract.ner_extractor import Entity


class EntitiesResponse(BaseModel):
    entities: List[dict]

class TestRetryLogic(unittest.TestCase):

    def setUp(self):
        self.mock_provider = MagicMock()
        self.mock_provider.is_available.return_value = True
        self.mock_provider.generate_typed.return_value = MagicMock(entities=[])
        # Clear the module-level extraction cache to avoid cross-test interference
        from semantica.semantic_extract.methods import _result_cache
        _result_cache.clear()
        
    def test_ner_extractor_init_default(self):
        """Test default max_retries in NERExtractor"""
        ner = NERExtractor(method="llm", provider="test")
        # Check internal config, max_retries not in config means default behavior downstream
        self.assertIsNone(ner.config.get("max_retries"))

    def test_ner_extractor_init_custom(self):
        """Test custom max_retries in NERExtractor init"""
        ner = NERExtractor(method="llm", provider="test", max_retries=5)
        self.assertEqual(ner.config.get("max_retries"), 5)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_extract_entities_uses_init_value(self, mock_create_provider):
        """Test extract_entities uses initialized max_retries"""
        mock_create_provider.return_value = self.mock_provider
        
        ner = NERExtractor(method="llm", provider="test", max_retries=5)
        ner.extract_entities("test text")
        
        # Verify generate_typed called with max_retries=5
        args, kwargs = self.mock_provider.generate_typed.call_args
        self.assertEqual(kwargs.get("max_retries"), 5)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_extract_entities_override(self, mock_create_provider):
        """Test extract_entities override max_retries"""
        mock_create_provider.return_value = self.mock_provider
        
        ner = NERExtractor(method="llm", provider="test", max_retries=5)
        # Override with 1
        ner.extract_entities("test text", max_retries=1)
        
        args, kwargs = self.mock_provider.generate_typed.call_args
        self.assertEqual(kwargs.get("max_retries"), 1)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_chunked_extraction_propagation(self, mock_create_provider):
        """Test max_retries propagation in chunked extraction"""
        mock_create_provider.return_value = self.mock_provider
        
        # Patch TextSplitter where it lives
        with patch('semantica.split.TextSplitter') as MockSplitter:
            mock_splitter_instance = MockSplitter.return_value
            # Mock split to return 2 chunks
            mock_chunk1 = MagicMock()
            mock_chunk1.text = "chunk1"
            mock_chunk2 = MagicMock()
            mock_chunk2.text = "chunk2"
            mock_splitter_instance.split.return_value = [mock_chunk1, mock_chunk2]
            
            # Force chunking by setting max_text_length small
            extract_entities_llm(
                "very long text",
                provider="test",
                model="test-model",
                max_text_length=10, # Force chunking
                max_retries=7,
                structured_output_mode="typed"
            )
            
            # Check if generate_typed was called with max_retries=7 for chunks
            # It should be called twice (once for each chunk)
            self.assertEqual(self.mock_provider.generate_typed.call_count, 2)
            
            # Check arguments of the calls
            call_args_list = self.mock_provider.generate_typed.call_args_list
            for args, kwargs in call_args_list:
                self.assertEqual(kwargs.get("max_retries"), 7)

    def test_provider_base_logic(self):
        """Test BaseProvider logic for max_retries with manual loop"""
        provider = BaseProvider()
        provider.client = MagicMock()
        provider.logger = MagicMock()
        provider.generate = MagicMock(return_value='{"entities": "invalid"}')
        
        # Mock instructor failing
        with patch('semantica.semantic_extract.providers.instructor') as mock_instructor:
             # Make instructor client fail
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = Exception("Instructor Fail")
            mock_instructor.from_provider.return_value = mock_client
            mock_instructor.from_openai.return_value = mock_client
            
            # Run with max_retries=2
            with patch('semantica.semantic_extract.providers.time.sleep'):
                with self.assertRaises(Exception):
                    provider.generate_typed("prompt", EntitiesResponse, max_retries=2)
            
            # Should try manual generation exactly 2 times
            self.assertEqual(provider.generate.call_count, 2)

    def test_provider_zero_retries(self):
        """Test BaseProvider with max_retries=0"""
        provider = BaseProvider()
        provider.client = MagicMock()
        provider.logger = MagicMock()
        provider.generate = MagicMock(return_value='{"entities": []}')
        
        # Mock instructor failing
        with patch('semantica.semantic_extract.providers.instructor') as mock_instructor:
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = Exception("Instructor Fail")
            mock_instructor.from_provider.return_value = mock_client
            mock_instructor.from_openai.return_value = mock_client
            
            result = provider.generate_typed("prompt", EntitiesResponse, max_retries=0)
            
            # Zero retries still permits the initial request.
            self.assertEqual(result.entities, [])
            self.assertEqual(provider.generate.call_count, 1)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_relations_retry_propagation(self, mock_create_provider):
        """Test max_retries propagation in relation extraction"""
        mock_create_provider.return_value = self.mock_provider
        
        # Create a mock entity
        mock_entity = Entity(text="entity", label="PERSON", start_char=0, end_char=6)
        
        extract_relations_llm(
            "test text",
            entities=[mock_entity],
            provider="test",
            max_retries=4
        )
        
        args, kwargs = self.mock_provider.generate_typed.call_args
        self.assertEqual(kwargs.get("max_retries"), 4)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_relations_chunked_propagation(self, mock_create_provider):
        """Test max_retries propagation in chunked relation extraction"""
        mock_create_provider.return_value = self.mock_provider
        
        with patch('semantica.split.TextSplitter') as MockSplitter:
            mock_splitter_instance = MockSplitter.return_value
            mock_chunk1 = MagicMock()
            mock_chunk1.text = "chunk1"
            mock_chunk1.start_index = 0
            mock_chunk1.end_index = 6
            mock_splitter_instance.split.return_value = [mock_chunk1]
            
            # Create a mock entity
            mock_entity = Entity(text="entity", label="PERSON", start_char=0, end_char=6)
            
            extract_relations_llm(
                "very long text",
                entities=[mock_entity],
                provider="test",
                max_text_length=10,
                max_retries=6
            )
            
            # Check call count - should be called for the chunk
            # Note: _extract_relations_chunked creates a new future for each chunk
            # which calls extract_relations_llm, which calls generate_typed
            self.assertEqual(self.mock_provider.generate_typed.call_count, 1)
            
            args, kwargs = self.mock_provider.generate_typed.call_args
            self.assertEqual(kwargs.get("max_retries"), 6)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_triplets_retry_propagation(self, mock_create_provider):
        """Test max_retries propagation in triplet extraction"""
        mock_create_provider.return_value = self.mock_provider
        
        extract_triplets_llm(
            "test text",
            entities=[],
            relations=[],
            provider="test",
            max_retries=7
        )
        
        args, kwargs = self.mock_provider.generate_typed.call_args
        self.assertEqual(kwargs.get("max_retries"), 7)

    @patch('semantica.semantic_extract.methods.create_provider')
    def test_triplets_chunked_propagation(self, mock_create_provider):
        """Test max_retries propagation in chunked triplet extraction"""
        mock_create_provider.return_value = self.mock_provider
        
        with patch('semantica.split.TextSplitter') as MockSplitter:
            mock_splitter_instance = MockSplitter.return_value
            mock_chunk1 = MagicMock()
            mock_chunk1.text = "chunk1"
            mock_chunk1.start_index = 0
            mock_chunk1.end_index = 6
            mock_splitter_instance.split.return_value = [mock_chunk1]
            
            # Use max_text_length > 100 to pass the minimum viable chunk size check
            # and make text longer than that
            extract_triplets_llm(
                "very long text " * 20, # length > 101
                entities=[],
                relations=[],
                provider="test",
                max_text_length=101,
                max_retries=8
            )
            
            # Check call count
            self.assertEqual(self.mock_provider.generate_typed.call_count, 1)
            
            args, kwargs = self.mock_provider.generate_typed.call_args
            self.assertEqual(kwargs.get("max_retries"), 8)

if __name__ == "__main__":
    unittest.main()
