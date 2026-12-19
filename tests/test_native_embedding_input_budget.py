"""Embedding windows respect the selected channel without altering extraction."""
from types import SimpleNamespace

import pytest

from semantica import semantic_publication_builder as builder
from semantica.semantic_source_artifact import _NativeSourceWindows


@pytest.mark.parametrize('text', ['solar energy ' * 1000, '\u4e2d\u6587\U0001f680' * 2300], ids=['english', 'unicode'])
def test_embedding_input_is_partitioned_by_utf8_budget_without_losing_text(text):
    windows = _NativeSourceWindows(text, [(0, 6000), (6000, len(text))])
    result = builder._embedding_windows(windows, SimpleNamespace(context_window_tokens=512))
    assert list(windows.ranges) == [(0, 6000), (6000, len(text))]
    assert len(result) > len(windows)
    assert ''.join(value for _, _, value in result) == text
    assert all(len(value.encode('utf-8')) <= 480 for _, _, value in result)
    assert result.ranges[0][0] == 0
    assert result.ranges[-1][1] == len(text)
    assert all(left[1] == right[0] for left, right in zip(result.ranges, list(result.ranges)[1:]))


def test_embedding_preserves_readable_ranges_and_unknown_limit():
    windows = _NativeSourceWindows('source', [(0, 6)])
    for relay in [None, SimpleNamespace(context_window_tokens=None), SimpleNamespace(context_window_tokens=512)]:
        assert list(builder._embedding_windows(windows, relay).ranges) == [(0, 6)]


def test_existing_paid_embedding_range_is_reused_despite_a_smaller_current_budget(monkeypatch):
    text = 'solar energy ' * 1000
    windows = _NativeSourceWindows(text, [(0, len(text))])
    monkeypatch.setattr(builder, '_embedding_range_completed', lambda *args: True)
    assert list(builder._embedding_windows(windows, SimpleNamespace(context_window_tokens=512)).ranges) == [(0, len(text))]


def test_source_assembly_accepts_separate_embedding_and_extraction_ranges():
    windows = _NativeSourceWindows('source', [(0, 6)])
    embeddings = _NativeSourceWindows('source', [(0, 3), (3, 6)])
    result, rows, receipts = builder._assemble_source_results(windows, [], [([[1.]], SimpleNamespace()),
        ([[2.]], SimpleNamespace())], completed_operations=[], embedding_windows=embeddings)
    assert [(row['start_char'], row['end_char']) for row in rows] == [(0, 3), (3, 6)]
    assert len(receipts) == 2
