"""
Performance and Latency Tests for Enhanced Change Management Module

This module provides comprehensive performance testing for all change management
components including storage backends, version managers, and diff algorithms.
"""

import gc
import time
import tempfile
import os
import threading
import statistics
import tracemalloc
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import count
from typing import List, Dict, Any, Tuple

import pytest

# psutil is not declared in any extra and is not in base-deps.txt.
# Every test class's setup_method builds a PerformanceTestSuite, which
# calls psutil.Process() to measure RSS, so the whole module needs it.
pytest.importorskip("psutil")
import psutil  # noqa: E402

from semantica.change_management import (
    OntologyVersionManager,
    InMemoryVersionStorage,
    SQLiteVersionStorage,
    ChangeLogEntry,
    compute_checksum,
    verify_checksum
)


class PerformanceTestSuite:
    """Comprehensive performance test suite for change management module."""
    
    def __init__(self):
        """Initialize performance test suite."""
        self.results = {}
        self.process = psutil.Process()
    
    def measure_time(
        self, func, *args, warmup: int = 1, repeats: int = 5, **kwargs
    ) -> Tuple[Any, float]:
        """Measure execution time of a function, best-of-N after a warmup.

        One untimed warmup call runs first, then ``repeats`` timed calls;
        the smallest timed duration is reported, with the result of the
        last timed call. A single sample of a sub-second operation largely
        measures the runner -- one CI run saw a durable save take 80ms
        against ~3.6ms locally while the in-memory side stayed normal --
        so every bound measured through here gets the same warmup and
        best-of treatment instead of only the two #2363 named
        individually (#2363).

        ``func`` must be safely repeatable. Read-only operations can be
        passed directly, e.g. ``measure_time(storage.get, label)``.
        Operations that reject duplicate labels (both storage backends'
        ``save``, the version managers' ``create_snapshot``) must be
        wrapped in a zero-argument callable that builds fresh state --
        a new label -- on every call, as the storage and manager tests
        below do.

        Garbage collection is paused for the measurement, as ``timeit``
        does. Late in the full suite the heap holds millions of objects,
        and a full collection that happens to start inside the call added
        ~0.8s to one snapshot and failed its 500ms bound on CI (#2167).

        Pass ``warmup=0, repeats=1`` for the old single-sample behaviour.
        """
        if warmup < 0:
            raise ValueError(f"warmup must be >= 0, got {warmup}")
        if repeats < 1:
            raise ValueError(f"repeats must be >= 1, got {repeats}")

        gc_was_enabled = gc.isenabled()
        gc.disable()
        try:
            for _ in range(warmup):
                func(*args, **kwargs)

            result = None
            best_time = None
            for _ in range(repeats):
                start_time = time.perf_counter()
                result = func(*args, **kwargs)
                duration = time.perf_counter() - start_time
                if best_time is None or duration < best_time:
                    best_time = duration
        finally:
            if gc_was_enabled:
                gc.enable()
        return result, best_time
    
    def measure_memory(self, func, *args, **kwargs) -> Tuple[Any, float]:
        """Measure memory usage of a function."""
        initial_memory = self.process.memory_info().rss / 1024 / 1024  # MB
        result = func(*args, **kwargs)
        final_memory = self.process.memory_info().rss / 1024 / 1024  # MB
        return result, final_memory - initial_memory
    
    def measure_traced_memory(self, func, *args, **kwargs) -> Tuple[Any, float]:
        """Measure the Python memory ``func`` retains, in megabytes.

        ``measure_memory`` diffs whole-process RSS, which also counts what
        earlier tests left on the heap and what the allocator kept, so its
        delta moved with test order (#2363). ``tracemalloc`` scopes the
        measurement to allocations made during this call instead. Tracing
        is started and stopped here unless it was already running, in
        which case the delta around the call is reported.
        """
        was_tracing = tracemalloc.is_tracing()
        if not was_tracing:
            tracemalloc.start()
        try:
            before = tracemalloc.get_traced_memory()[0]
            result = func(*args, **kwargs)
            after = tracemalloc.get_traced_memory()[0]
        finally:
            if not was_tracing:
                tracemalloc.stop()
        return result, (after - before) / 1024 / 1024

    def generate_test_graph(self, num_entities: int, num_relationships: int) -> Dict[str, Any]:
        """Generate test knowledge graph with specified size."""
        entities = []
        for i in range(num_entities):
            entities.append({
                "id": f"entity_{i}",
                "name": f"Entity {i}",
                "type": f"Type_{i % 10}",
                "description": f"Description for entity {i}" * 5,  # Make it longer
                "properties": {
                    "category": f"Category_{i % 5}",
                    "score": i * 0.1,
                    "active": i % 2 == 0
                }
            })
        
        relationships = []
        for i in range(num_relationships):
            source_idx = i % num_entities
            target_idx = (i + 1) % num_entities
            relationships.append({
                "id": f"relationship_{i}",
                "source": f"entity_{source_idx}",
                "target": f"entity_{target_idx}",
                "type": f"relation_type_{i % 5}",
                "weight": i * 0.01,
                "properties": {
                    "strength": i % 10,
                    "confidence": 0.8 + (i % 20) * 0.01
                }
            })
        
        return {
            "entities": entities,
            "relationships": relationships
        }
    
    def generate_test_ontology(self, num_classes: int, num_properties: int) -> Dict[str, Any]:
        """Generate test ontology with specified size."""
        classes = [f"Class_{i}" for i in range(num_classes)]
        properties = [f"property_{i}" for i in range(num_properties)]
        individuals = [f"individual_{i}" for i in range(num_classes // 2)]
        axioms = [f"Class_{i} hasProperty property_{i % num_properties}" for i in range(num_classes)]
        
        return {
            "uri": "https://test.com/ontology",
            "version_info": {"version": "1.0", "date": "2024-01-30"},
            "structure": {
                "classes": classes,
                "properties": properties,
                "individuals": individuals,
                "axioms": axioms
            }
        }


class TestMeasureTime:
    """measure_time: GC pause (#2167) and warmup + best-of-N (#2363)."""

    def test_gc_is_paused_during_the_call_and_restored_after(self):
        suite = PerformanceTestSuite()
        enabled, _ = suite.measure_time(gc.isenabled)
        assert enabled is False
        assert gc.isenabled()

    def test_gc_is_restored_when_the_call_raises(self):
        def boom():
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            PerformanceTestSuite().measure_time(boom)
        assert gc.isenabled()

    def test_gc_stays_disabled_if_it_was_disabled_before(self):
        gc.disable()
        try:
            PerformanceTestSuite().measure_time(lambda: None)
            assert not gc.isenabled()
        finally:
            gc.enable()

    def test_warmup_is_untimed_and_the_best_timed_call_is_reported(self):
        calls = []
        delays = iter([0.20, 0.10, 0.02, 0.05])

        def slow():
            delay = next(delays)
            calls.append(delay)
            time.sleep(delay)
            return len(calls)

        result, elapsed = PerformanceTestSuite().measure_time(
            slow, warmup=1, repeats=3
        )

        # The 0.20s warmup and the 0.10s first timed call are not reported;
        # the result is the last timed call's.
        assert len(calls) == 4
        assert result == 4
        assert 0.015 <= elapsed < 0.06
        assert gc.isenabled()

    def test_single_sample_mode_calls_once(self):
        calls = []
        result, _ = PerformanceTestSuite().measure_time(
            lambda: calls.append(1), warmup=0, repeats=1
        )

        assert result is None
        assert len(calls) == 1

    def test_invalid_warmup_and_repeats_are_rejected(self):
        suite = PerformanceTestSuite()
        with pytest.raises(ValueError):
            suite.measure_time(lambda: None, warmup=-1)
        with pytest.raises(ValueError):
            suite.measure_time(lambda: None, repeats=0)



class TestVersionManagerPerformance:
    """Test performance of enhanced version managers."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.perf_suite = PerformanceTestSuite()
        self.test_sizes = [50, 100, 500, 1000, 2000]

    def test_ontology_version_manager_performance(self):
        """Test OntologyVersionManager performance with ontologies."""
        print("\n=== OntologyVersionManager Performance ===")
        
        manager = OntologyVersionManager()
        results = {}
        
        ontology_sizes = [50, 100, 500, 1000]
        
        for size in ontology_sizes:
            ontology = self.perf_suite.generate_test_ontology(size, size // 2)
            
            # Each repetition (warmup included) creates a fresh-labelled
            # snapshot, so the timed calls measure creation rather than
            # overwriting the warmup's entry.
            create_counter = count()
            _, create_time = self.perf_suite.measure_time(
                lambda: manager.create_snapshot(
                    ontology,
                    f"ont_v{size}_{next(create_counter)}",
                    "test@example.com",
                    f"Ontology with {size} classes",
                )
            )
            
            results[size] = {"create_time": create_time}
            print(f"Classes {size:4d}: Create={create_time*1000:6.2f}ms")
        
        # Test structural comparison
        ont1 = self.perf_suite.generate_test_ontology(500, 250)
        ont2 = self.perf_suite.generate_test_ontology(520, 260)  # Slightly different
        
        manager.create_snapshot(ont1, "ont_comp_1", "test@example.com", "Ontology 1")
        manager.create_snapshot(ont2, "ont_comp_2", "test@example.com", "Ontology 2")
        
        _, compare_time = self.perf_suite.measure_time(
            manager.compare_versions, "ont_comp_1", "ont_comp_2"
        )
        
        print(f"Ontology comparison: {compare_time*1000:6.2f}ms")
        
        self.perf_suite.results["ontology_manager"] = results


class TestChecksumPerformance:
    """Test checksum computation and verification performance."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.perf_suite = PerformanceTestSuite()
    
    def test_checksum_performance(self):
        """Test checksum computation performance across different data sizes."""
        print("\n=== Checksum Performance ===")
        
        results = {}
        
        for size in [100, 500, 1000, 5000, 10000]:
            graph = self.perf_suite.generate_test_graph(size, size * 2)
            
            # Test checksum computation
            _, compute_time = self.perf_suite.measure_time(compute_checksum, graph)
            
            # Test checksum verification
            checksum = compute_checksum(graph)
            graph_with_checksum = graph.copy()
            graph_with_checksum["checksum"] = checksum
            
            _, verify_time = self.perf_suite.measure_time(verify_checksum, graph_with_checksum)
            
            results[size] = {
                "compute_time": compute_time,
                "verify_time": verify_time
            }
            
            print(f"Size {size:5d}: Compute={compute_time*1000:6.2f}ms, Verify={verify_time*1000:6.2f}ms")
        
        # Verify checksum performance requirements
        assert results[10000]["compute_time"] < 0.5, "Large checksum computation should be under 500ms"
        assert results[10000]["verify_time"] < 0.5, "Large checksum verification should be under 500ms"
        
        self.perf_suite.results["checksum"] = results
