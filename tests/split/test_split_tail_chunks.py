"""The last chunk used to be followed by shrinking copies of the tail (#1813)."""

import unittest
from unittest.mock import MagicMock, patch

from semantica.utils.exceptions import ProcessingError

from semantica.split.methods import (
    split_by_characters,
    split_by_tokens,
    split_by_words,
)


class TestSplitTailChunks(unittest.TestCase):

    def test_characters_short_text_is_one_chunk(self):
        chunks = split_by_characters("word " * 6, chunk_size=50, chunk_overlap=10)
        self.assertEqual([c.text for c in chunks], ["word " * 6])

    def test_characters_keeps_overlap_and_stops_at_the_end(self):
        text = "abcdefghij" * 10  # 100 chars
        chunks = split_by_characters(text, chunk_size=40, chunk_overlap=10)
        self.assertEqual(
            [(c.start_index, c.end_index) for c in chunks],
            [(0, 40), (30, 70), (60, 100)],
        )

    def test_characters_exact_fit(self):
        chunks = split_by_characters("x" * 50, chunk_size=50, chunk_overlap=10)
        self.assertEqual(len(chunks), 1)

    def test_words_short_text_is_one_chunk(self):
        chunks = split_by_words("word " * 6, chunk_size=50, chunk_overlap=10)
        self.assertEqual([c.text for c in chunks], ["word word word word word word"])

    def test_words_keeps_overlap_and_stops_at_the_end(self):
        text = " ".join(f"w{i}" for i in range(10))
        chunks = split_by_words(text, chunk_size=4, chunk_overlap=1)
        self.assertEqual(
            [c.text for c in chunks],
            ["w0 w1 w2 w3", "w3 w4 w5 w6", "w6 w7 w8 w9"],
        )

    def test_tokens_short_text_is_one_chunk(self):
        tokenizer = MagicMock()
        tokenizer.encode.return_value = [1] * 6
        tokenizer.decode.return_value = "word " * 6
        with patch('semantica.split.methods.TIKTOKEN_AVAILABLE', True), \
             patch('semantica.split.methods.tiktoken') as tiktoken:
            tiktoken.encoding_for_model.return_value = tokenizer
            chunks = split_by_tokens("word " * 6, chunk_size=50, chunk_overlap=10)
        self.assertEqual(len(chunks), 1)

    def test_unavailable_tokenizer_does_not_return_word_approximations(self):
        with patch('semantica.split.methods.TIKTOKEN_AVAILABLE', False), \
             patch('semantica.split.methods.TRANSFORMERS_AVAILABLE', True), \
             patch('semantica.split.methods.AutoTokenizer') as tokenizer:
            tokenizer.from_pretrained.side_effect = OSError('model is not cached')
            with self.assertRaises(ProcessingError) as failure:
                split_by_tokens('word ' * 6)
        self.assertIsInstance(failure.exception.__cause__, OSError)

    def test_missing_tokenizer_dependencies_are_explicit(self):
        with patch('semantica.split.methods.TIKTOKEN_AVAILABLE', False), \
             patch('semantica.split.methods.TRANSFORMERS_AVAILABLE', False):
            with self.assertRaises(ProcessingError):
                split_by_tokens('word ' * 6)

    def test_huggingface_name_uses_its_own_encoder_and_decoder(self):
        native = MagicMock()
        native.encode.return_value = [1, 2]
        native.decode.return_value = 'native text'
        with patch('semantica.split.methods.TIKTOKEN_AVAILABLE', True), \
             patch('semantica.split.methods.TRANSFORMERS_AVAILABLE', True), \
             patch('semantica.split.methods.tiktoken') as tiktoken, \
             patch('semantica.split.methods.AutoTokenizer') as tokenizer:
            tiktoken.encoding_for_model.side_effect = KeyError('not a tiktoken model')
            tokenizer.from_pretrained.return_value = native
            chunks = split_by_tokens('native text', tokenizer='organization/model')
        tokenizer.from_pretrained.assert_called_once_with('organization/model')
        native.decode.assert_called_once_with([1, 2], skip_special_tokens=True)
        self.assertEqual([chunk.text for chunk in chunks], ['native text'])


if __name__ == "__main__":
    unittest.main()
