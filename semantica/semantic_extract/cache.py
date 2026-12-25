"""
Result Caching Module

This module provides caching mechanisms for extraction results to avoid redundant
computations and API calls. It implements an LRU (Least Recently Used) cache
with Time-To-Live (TTL) support.

Key Features:
    - LRU Caching: Evicts least recently used items when cache is full
    - TTL Support: Expires items after a configurable duration
    - Namespaced Caching: Separate caches for entities, relations, and triplets
    - Hash-based Keys: Uses stable hashing for text and parameters
    - Pluggable Backends: In-memory (default) or persistent (sqlite), selected
      without changing the ``ExtractionCache`` public API

Classes:
    - ExtractionCache: Main cache manager (owns key derivation + public API)
    - CacheBackend: Storage backend interface (owns persistence/expiry/eviction)
    - InMemoryBackend: Thread-safe in-memory LRU + TTL backend (historical default)
    - SqliteCacheBackend: Persistent backend backed by the stdlib ``sqlite3``
    - CacheItem: Container for cached data with metadata

Author: Semantica Contributors
License: MIT
"""

import copy
import dataclasses
import os
import stat
import time
import hashlib
import json
import math
import sqlite3
import threading
from abc import ABC, abstractmethod
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from threading import Lock

from ..utils.logging import get_logger
from ..utils.exceptions import ProcessingError
from .types import Entity, Relation, Triplet

# The namespaces ExtractionCache manages. Kept as a module constant so backends
# and get_stats() agree on the set without hard-coding it in several places.
NAMESPACES = ("entities", "relations", "triplets", "classification", "embedding", "model_capacity")


class AcceptedReadContention(ProcessingError):
    """Retry the same paid-result read after transient owner contention."""

    retryable = True


def _check_accepted_value(value: Any) -> None:
    """Bound native JSON input before copying/serializing the complete result."""
    remaining = 1024 * 1024

    def visit(item, depth=0):
        nonlocal remaining
        if depth > 32:
            raise ProcessingError("Accepted extraction exceeds structure budget")
        if isinstance(item, str):
            if len(item) > remaining:
                raise ProcessingError("Accepted extraction exceeds byte budget")
            remaining -= 2
            for start in range(0, len(item), 4096):
                remaining -= len(json.dumps(item[start:start + 4096], ensure_ascii=False).encode("utf-8")) - 2
                if remaining < 0:
                    raise ProcessingError("Accepted extraction exceeds byte budget")
        elif item is None or isinstance(item, bool):
            remaining -= 5
        elif isinstance(item, (int, float)):
            if (isinstance(item, int) and item.bit_length() > 4096) or (isinstance(item, float) and not math.isfinite(item)):
                raise ProcessingError("Accepted extraction numeric value is unsupported")
            remaining -= len(str(item)) + 1
        elif isinstance(item, (Entity, Relation, Triplet)):
            visit({"__dc__": type(item).__name__, "fields": {f.name: getattr(item, f.name) for f in dataclasses.fields(item)}}, depth + 1)
        elif isinstance(item, list):
            remaining -= 2
            for child in item:
                remaining -= 2
                visit(child, depth + 1)
        elif isinstance(item, dict):
            remaining -= 2
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ProcessingError("Accepted extraction serialization requires string field names")
                remaining -= 4
                visit(key, depth + 1)
                visit(child, depth + 1)
        else:
            raise ProcessingError("Accepted extraction serialization requires native JSON fields")
        if remaining < 0:
            raise ProcessingError("Accepted extraction exceeds byte budget")

    visit(value)


# ---------------------------------------------------------------------------
# Default SQLite serialization codec (JSON-based, safe)
#
# The codec handles the three concrete value types stored by ExtractionCache:
#   List[Entity], List[Relation], List[Triplet]
#
# Dataclass instances are encoded as the *exact* two-key envelope:
#   {"__dc__": "<ClassName>", "fields": {<field>: <encoded-value>, ...}}
#
# A dict is treated as a codec envelope **only** when it has exactly these
# two keys and "fields" is itself a dict.  Any other dict — including one
# that merely happens to carry a ``__dc__`` key among other keys — falls
# through to the plain-dict path unchanged.  This means user metadata can
# freely contain ``__dc__``, ``__type__``, or any other key without risk of
# silent reconstruction or data loss.
#
# Plain dicts are encoded by recursing into their values without adding any
# wrapper, so their keys are never mistaken for envelope markers.
#
# All field values (str, int, float, bool, None, dict-of-primitives) are
# JSON-native, so no Python-specific serialisation is required.
# ---------------------------------------------------------------------------

# Sentinel frozenset used by _decode_value to recognise the exact envelope shape.
_ENVELOPE_KEYS = frozenset({"__dc__", "fields"})


def _encode_value(value: Any) -> Any:
    """Recursively encode *value* to a JSON-safe representation.

    Dataclass instances are represented as the exact two-key envelope
    ``{"__dc__": "<ClassName>", "fields": {…}}``.
    Lists are encoded element-wise.
    Plain dicts are encoded by recursing into their values — no wrapper is
    added, so user metadata keys (including ``__dc__`` or ``__type__``) are
    never reinterpreted by the decoder.
    Everything else is returned unchanged (it must already be
    JSON-serialisable; non-serialisable values surface as a ``TypeError``
    from ``json.dumps``, which ``SqliteCacheBackend.set`` already handles).
    """
    if isinstance(value, list):
        return [_encode_value(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        # Encode as the exact two-key envelope so _decode_value can
        # unambiguously distinguish codec output from user data.
        return {
            "__dc__": type(value).__name__,
            "fields": {
                f.name: _encode_value(getattr(value, f.name))
                for f in dataclasses.fields(value)
            },
        }
    if isinstance(value, dict):
        # Recurse into dict values so nested dataclasses inside metadata are
        # also encoded.  Do NOT add any wrapper: the dict's own keys must be
        # preserved exactly and must never be confused with envelope markers.
        return {k: _encode_value(v) for k, v in value.items()}
    # Primitive — returned as-is.
    return value


def _is_envelope(raw: dict) -> bool:
    """Return True iff *raw* is the exact two-key dataclass envelope written
    by :func:`_encode_value`.

    The guard requires **all** of:
    - exactly two keys: ``__dc__`` and ``fields``
    - ``fields`` is a ``dict``

    Any dict with more keys (or without ``fields`` being a dict) is treated
    as ordinary user data, even if it contains a ``__dc__`` key.
    """
    return (
        raw.keys() == _ENVELOPE_KEYS
        and isinstance(raw.get("fields"), dict)
    )


def _decode_value(raw: Any) -> Any:
    """Reconstruct Python objects from the JSON-decoded representation.

    Dicts that satisfy the exact envelope shape ``{"__dc__": str,
    "fields": dict}`` (and nothing else) are dataclass envelopes written by
    :func:`_encode_value` and are reconstructed as the corresponding type.
    Any dict that merely *contains* a ``__dc__`` key among other keys falls
    through to the plain-dict path and is returned with all keys intact.
    Lists are decoded element-wise.
    Primitives are returned as-is.
    """
    if isinstance(raw, list):
        return [_decode_value(item) for item in raw]
    if isinstance(raw, dict) and _is_envelope(raw):
        # Exact codec envelope — reconstruct the dataclass.
        type_tag = raw["__dc__"]
        fields = {k: _decode_value(v) for k, v in raw["fields"].items()}
        if type_tag == "Entity":
            return Entity(**fields)
        if type_tag == "Relation":
            return Relation(**fields)
        if type_tag == "Triplet":
            return Triplet(**fields)
        # Unknown tag from a future codec version — return the decoded fields
        # dict so callers get the data rather than an opaque envelope.
        return fields
    if isinstance(raw, dict):
        # Plain dict (e.g. user metadata): recurse into values so any codec
        # envelopes nested inside are decoded, but preserve all keys —
        # including ``__dc__`` or ``__type__`` — unchanged.
        return {k: _decode_value(v) for k, v in raw.items()}
    # Primitive (str, int, float, bool, None) — returned as-is.
    return raw


def _cache_serialize(value: Any) -> bytes:
    """Default SQLite cache serializer.  Converts *value* to UTF-8 JSON bytes.

    Safe to deserialize from an untrusted file because ``json.loads`` does
    not execute arbitrary code.
    """
    return json.dumps(_encode_value(value), ensure_ascii=False).encode("utf-8")


def _cache_deserialize(data: bytes) -> Any:
    """Default SQLite cache deserializer.  Reconstructs Python objects from
    the UTF-8 JSON bytes produced by :func:`_cache_serialize`.

    Note: JSON has no tuple type, so any tuple-valued metadata field is
    returned as a list after a round-trip.  All values stored by the
    production extraction pipeline are str/int/float/bool/None, so this
    does not affect normal operation.
    """
    return _decode_value(json.loads(data.decode("utf-8")))


class CacheItem:
    """Container for cached data with metadata.

    Holds the value exactly as passed by the caller of ``__init__``.  It is
    the responsibility of the owner (``InMemoryBackend``) to pass an already-
    isolated snapshot so that the stored value is immune to mutation of the
    object the original caller passed to ``set()``.
    """

    def __init__(self, value: Any, ttl: Optional[int] = None):
        self.value = value
        self.timestamp = time.time()
        self.ttl = ttl

    def is_expired(self) -> bool:
        """Check if item has expired."""
        if self.ttl is None:
            return False
        return time.time() - self.timestamp > self.ttl


class CacheBackend(ABC):
    """Storage backend for :class:`ExtractionCache`.

    A backend owns persistence, expiry and eviction for opaque
    ``(namespace, key) -> value`` entries. ``ExtractionCache`` owns key
    derivation (the stable SHA-256 hash over text + params) and the public
    API, so backends never see raw text or generation parameters — only the
    already-hashed key. This keeps the key policy in one place and lets a
    backend be swapped (in-memory vs persistent) with no behavioral change to
    callers.
    """

    @abstractmethod
    def get(self, namespace: str, key: str) -> Optional[Any]:
        """Return the cached value or ``None`` if missing/expired."""

    @abstractmethod
    def set(self, namespace: str, key: str, value: Any, ttl: Optional[int]) -> None:
        """Store ``value`` under ``(namespace, key)`` with an optional TTL (seconds)."""

    @abstractmethod
    def clear(self, namespace: Optional[str] = None) -> None:
        """Clear one namespace, or all namespaces when ``namespace`` is ``None``."""

    @abstractmethod
    def stats(self, namespace: str) -> Dict[str, int]:
        """Return backend statistics for ``namespace``.

        Must include at least ``size`` (stored entries) and ``max_size`` (the
        backend's own eviction limit) so callers see the limit actually in
        effect rather than a facade default. Implementations may add more keys.
        """

    def size(self, namespace: str) -> int:
        """Convenience: number of stored entries in ``namespace``."""
        return int(self.stats(namespace).get("size", 0))


class InMemoryBackend(CacheBackend):
    """Thread-safe in-memory LRU + TTL backend — the historical default.

    Preserves the original storage layout: one ``OrderedDict`` per namespace
    guarded by its own lock, LRU eviction at ``max_size``, and per-item TTL
    expiry checked lazily on read.
    """

    def __init__(self, max_size: int = 1000):
        self.max_size = max_size
        self._caches: Dict[str, "OrderedDict[str, CacheItem]"] = {
            ns: OrderedDict() for ns in NAMESPACES
        }
        self._locks: Dict[str, Lock] = {ns: Lock() for ns in NAMESPACES}

    # Sentinel distinguishing "no entry under this key" from a stored None.
    _MISSING = object()

    def get(self, namespace: str, key: str) -> Optional[Any]:
        if namespace not in self._caches:
            return None

        # Phase 1: look up the stored snapshot under the lock.  Only the
        # reference is captured here so lock hold-time is O(1) regardless of
        # value size.  The deepcopy happens in phase 2, outside the lock.
        snapshot = self._MISSING
        with self._locks[namespace]:
            cache = self._caches[namespace]
            item = cache.get(key)
            if item is None:
                return None
            if item.is_expired():
                del cache[key]
                return None
            cache.move_to_end(key)  # mark as recently used
            snapshot = item.value

        # Phase 2: return a caller-owned copy.  deepcopy is done outside the
        # lock so a large result does not block concurrent reads on the same
        # namespace.  If the stored snapshot cannot be copied (e.g. a value
        # that slipped through CacheItem's own fallback), treat it as a miss
        # and evict rather than surface a corrupt object.
        try:
            return copy.deepcopy(snapshot)
        except Exception:
            with self._locks[namespace]:
                self._caches[namespace].pop(key, None)
            return None

    def set(self, namespace: str, key: str, value: Any, ttl: Optional[int]) -> None:
        if namespace not in self._caches:
            return

        # Prepare the cache-owned snapshot BEFORE acquiring the lock so that
        # a large deepcopy does not hold the namespace lock and block
        # concurrent readers (mirroring the get() two-phase design).
        # If deepcopy fails the value is stored as-is: the writer's result
        # still caches, and get() will treat the uncopyable entry as a miss
        # (evict + return None) rather than returning an aliased mutable value.
        try:
            snapshot = copy.deepcopy(value)
        except Exception:
            snapshot = value

        with self._locks[namespace]:
            cache = self._caches[namespace]
            if key in cache:
                cache.move_to_end(key)
            cache[key] = CacheItem(snapshot, ttl)
            if len(cache) > self.max_size:
                cache.popitem(last=False)  # evict least recently used

    def clear(self, namespace: Optional[str] = None) -> None:
        if namespace is not None:
            if namespace in self._caches:
                with self._locks[namespace]:
                    self._caches[namespace].clear()
        else:
            for ns in self._caches:
                with self._locks[ns]:
                    self._caches[ns].clear()

    def stats(self, namespace: str) -> Dict[str, int]:
        cache = self._caches.get(namespace)
        return {
            "size": len(cache) if cache is not None else 0,
            "max_size": self.max_size,
        }


class SqliteCacheBackend(CacheBackend):
    """Persistent cache backend backed by the standard-library ``sqlite3``.

    Unlike :class:`InMemoryBackend`, entries survive a process restart, so a
    fresh process (CI job, notebook kernel, batch worker, extraction
    subprocess) reuses previous results instead of re-paying every LLM call.

    **Default serialization.** Values are stored as UTF-8 JSON with a thin
    tagged-envelope codec that reconstructs :class:`~semantica.semantic_extract.types.Entity`,
    :class:`~semantica.semantic_extract.types.Relation`, and
    :class:`~semantica.semantic_extract.types.Triplet` instances transparently.
    JSON is not executable, so a tampered cache file cannot achieve arbitrary
    code execution through the default deserializer.

    **Custom serializer/deserializer.** Pass explicit ``serializer`` and
    ``deserializer`` callables to override the default codec.  If you supply
    ``pickle.dumps`` / ``pickle.loads`` you accept full responsibility for the
    trust model: ``pickle`` deserializes arbitrary Python objects and a
    file an attacker can write is a remote-code-execution vector.

    **File security.** The backend creates the database file **atomically**
    with ``0o600`` (``O_CREAT | O_EXCL``, no validate-then-open window) and,
    when reusing an existing file, rejects symlinks, non-regular files, and
    files owned by another user — raising so the caller falls back to the
    in-memory backend.

    Concurrency/reliability: TTL and LRU (by last access) mirror
    :class:`InMemoryBackend`. A ``busy_timeout`` plus bounded retry handles
    cross-process lock contention; every sqlite failure rolls back within the
    same lock scope and is contained — reads degrade to a miss and writes to a
    skipped update, never aborting extraction.

    Cache-key invalidation is owned by :class:`ExtractionCache`: the key is a
    SHA-256 over the input text and parameters (provider, model, generation
    params, ...), so changing any of them yields a different key and old entries
    are simply bypassed rather than served stale — including after a model
    upgrade. There is no schema-version stamp; if a serialized value's shape
    changes incompatibly, point ``cache_path`` at a fresh file (or ``clear()``).
    """

    def __init__(
        self,
        db_path: str,
        max_size: int = 1000,
        serializer: Callable[[Any], bytes] = _cache_serialize,
        deserializer: Callable[[bytes], Any] = _cache_deserialize,
        busy_timeout: float = 5.0,
        max_retries: int = 3,
        retry_backoff: float = 0.05,
    ):
        self.max_size = max_size
        self._serialize = serializer
        self._deserialize = deserializer
        self._busy_timeout = busy_timeout
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._lock = threading.Lock()
        self.logger = get_logger("extraction_cache.sqlite")

        if db_path == ":memory:":
            self.db_path = ":memory:"
        else:
            # Expand "~" and make absolute exactly once (a "~/..." path must be
            # expanded before it reaches sqlite). Do NOT resolve() — that would
            # follow a symlinked final component we specifically want to reject.
            self.db_path = os.path.abspath(os.path.expanduser(db_path))
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            self._create_or_validate_secure_file(self.db_path)

        self._conn = sqlite3.connect(
            self.db_path, check_same_thread=False, timeout=self._busy_timeout
        )
        self._conn.execute(f"PRAGMA busy_timeout={int(self._busy_timeout * 1000)}")
        self._conn.execute("PRAGMA synchronous=FULL")
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:  # e.g. :memory: does not support WAL
            pass
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS cache ("
            "  namespace TEXT NOT NULL,"
            "  key TEXT NOT NULL,"
            "  value BLOB NOT NULL,"
            "  expires_at REAL,"
            "  last_access REAL NOT NULL,"
            "  accepted_digest TEXT,"
            "  PRIMARY KEY (namespace, key)"
            ")"
        )
        if "accepted_digest" not in {row[1] for row in self._conn.execute("PRAGMA table_info(cache)")}:
            self._conn.close()
            raise ProcessingError("Cache schema requires offline paid-result handoff; existing rows must be preserved")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS accepted_receipts (namespace TEXT NOT NULL, "
            "key TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(namespace,key))"
        )
        # Index supporting the LRU eviction scan (ORDER BY last_access per ns).
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cache_lru "
            "ON cache (namespace, last_access)"
        )
        # Capacity accounting visits pending metadata only, never generic bodies.
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cache_pending_capacity "
            "ON cache(namespace, length(value)) WHERE accepted_digest IS NOT NULL"
        )
        self._conn.commit()
        # One fixed read owner shares WAL visibility without queuing point reads
        # behind writer fsync. No per-thread or per-request connection growth.
        self._read_lock = threading.Lock()
        self._read_conn = (sqlite3.connect(Path(self.db_path).as_uri() + '?mode=ro',
                           uri=True, check_same_thread=False, timeout=0.1)
                           if self.db_path != ':memory:' else None)

    def _create_or_validate_secure_file(self, path: str) -> None:
        """Create the db file atomically with ``0o600``, or validate an existing one.

        Using ``O_CREAT | O_EXCL`` closes the TOCTOU/permission window of a
        validate-then-open-then-chmod sequence: a fresh file exists with private
        permissions from the very first moment. An existing file is only reused
        if it is a regular (non-symlink) file owned by the current user.
        """
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            return  # freshly created, private
        except FileExistsError:
            pass  # fall through to validate the existing file

        try:
            info = os.lstat(path)  # lstat: do not follow a symlinked final path
        except OSError as exc:
            raise PermissionError(f"Cannot stat cache database {path}: {exc}")

        if stat.S_ISLNK(info.st_mode):
            raise PermissionError(f"Refusing to use symlinked cache database: {path}")
        if not stat.S_ISREG(info.st_mode):
            raise PermissionError(f"Cache database is not a regular file: {path}")
        if hasattr(os, "getuid") and info.st_uid != os.getuid():  # POSIX only
            raise PermissionError(
                f"Refusing to use cache database owned by another user: {path}"
            )

    def _rollback_locked(self) -> None:
        """Roll back the current transaction. Caller MUST hold ``self._lock``
        so a later request cannot commit over a failed one on the shared conn."""
        try:
            self._conn.rollback()
        except sqlite3.Error:
            pass

    def _write_locked(self, operation: Callable[[sqlite3.Connection], None], *, strict=False, cancel_event=None) -> bool:
        """Run a write ``operation`` + commit under the lock, rolling back within
        the same lock scope on failure. Retries on 'database is locked' with
        bounded backoff (sleeping outside the lock). Returns success."""
        last_exc: Optional[sqlite3.Error] = None
        deadline = time.monotonic() + 0.5 if strict else None
        for attempt in range(self._max_retries):
            if strict and ((cancel_event is not None and cancel_event.is_set()) or time.monotonic() >= deadline):
                raise ProcessingError("Accepted extraction commit cancelled or deadline exceeded")
            retryable = False
            acquired = self._lock.acquire(timeout=max(0, deadline - time.monotonic())) if strict else self._lock.acquire()
            if not acquired:
                raise ProcessingError("Accepted extraction commit deadline exceeded waiting for owner")
            try:
                try:
                    if strict:
                        self._conn.execute("PRAGMA busy_timeout=100")
                        self._conn.set_progress_handler(lambda: int(time.monotonic() >= deadline or (cancel_event is not None and cancel_event.is_set())), 1000)
                    operation(self._conn)
                    if strict and (time.monotonic() >= deadline or (cancel_event is not None and cancel_event.is_set())):
                        raise ProcessingError("Accepted extraction commit cancelled or deadline exceeded")
                    self._conn.commit()
                    return True
                except sqlite3.OperationalError as exc:
                    self._rollback_locked()
                    last_exc = exc
                    retryable = "locked" in str(exc).lower()
                except sqlite3.Error as exc:
                    self._rollback_locked()
                    last_exc = exc
                except Exception:
                    self._rollback_locked()
                    raise
                finally:
                    if strict:
                        try:
                            self._conn.set_progress_handler(None, 0)
                            self._conn.execute(f"PRAGMA busy_timeout={int(self._busy_timeout * 1000)}")
                        except sqlite3.Error:
                            pass
            finally:
                self._lock.release()
            if not retryable or attempt == self._max_retries - 1:
                break
            delay = self._retry_backoff * (2**attempt)
            if strict:
                delay = min(delay, max(0, deadline - time.monotonic()))
            if cancel_event is not None:
                cancel_event.wait(delay)
            else:
                time.sleep(delay)
        if strict:
            raise ProcessingError("Accepted extraction commit failed") from last_exc
        self.logger.warning(f"sqlite cache write failed (skipped): {last_exc}")
        return False

    def get(self, namespace: str, key: str) -> Optional[Any]:
        now = time.time()
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT CASE WHEN accepted_digest IS NULL THEN value END, expires_at, accepted_digest FROM cache WHERE namespace=? AND key=?",
                    (namespace, key),
                ).fetchone()
            except sqlite3.Error as exc:
                self._rollback_locked()
                self.logger.warning(f"sqlite cache read failed (miss): {exc}")
                return None
            if row is None:
                return None
            value_blob, expires_at, accepted_digest = row
            if accepted_digest is not None:
                raise ProcessingError("Accepted extraction requires get_accepted; ordinary cache reads are prohibited")
            # ttl=0 -> expires_at == now: treat as expired (use <=), matching the
            # in-memory backend.
            if expires_at is not None and expires_at <= now:
                try:
                    self._conn.execute(
                        "DELETE FROM cache WHERE namespace=? AND key=?",
                        (namespace, key),
                    )
                    self._conn.commit()
                except sqlite3.Error as exc:
                    self._rollback_locked()
                    self.logger.warning(f"sqlite expired-entry cleanup failed: {exc}")
                return None

        # Deserialize OUTSIDE the lock but BEFORE bumping last_access: a
        # corrupt/incompatible row must not stay "recently used" (which would
        # keep it from being evicted), and must be dropped.
        try:
            value = self._deserialize(value_blob)
        except Exception as exc:
            self.logger.warning(
                f"Failed to deserialize cached value; dropping row: {exc}"
            )
            with self._lock:
                try:
                    self._conn.execute(
                        "DELETE FROM cache WHERE namespace=? AND key=?",
                        (namespace, key),
                    )
                    self._conn.commit()
                except sqlite3.Error:
                    self._rollback_locked()
            return None

        with self._lock:
            try:
                self._conn.execute(
                    "UPDATE cache SET last_access=? WHERE namespace=? AND key=?",
                    (now, namespace, key),
                )
                self._conn.commit()
            except sqlite3.Error as exc:  # non-fatal: value is already in hand
                self._rollback_locked()
                self.logger.debug(f"sqlite last_access update failed: {exc}")
        return value

    def set(self, namespace: str, key: str, value: Any, ttl: Optional[int]) -> None:
        now = time.time()
        # ttl=0 must expire immediately (parity with InMemoryBackend), so guard
        # on "is None" rather than truthiness.
        expires_at = now + ttl if ttl is not None else None
        try:
            blob = self._serialize(value)
        except Exception as exc:  # unserializable value — skip caching, never crash
            self.logger.warning(f"Failed to serialize value for caching: {exc}")
            return

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO cache (namespace, key, value, expires_at, last_access) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(namespace, key) DO UPDATE SET "
                "  value=excluded.value,"
                "  expires_at=excluded.expires_at,"
                "  last_access=excluded.last_access WHERE cache.accepted_digest IS NULL",
                (namespace, key, blob, expires_at, now),
            )
            count = conn.execute(
                "SELECT COUNT(*) FROM cache WHERE namespace=? AND accepted_digest IS NULL", (namespace,)
            ).fetchone()[0]
            if count > self.max_size:
                conn.execute(
                    "DELETE FROM cache WHERE rowid IN ("
                    "  SELECT rowid FROM cache WHERE namespace=? AND accepted_digest IS NULL "
                    "  ORDER BY last_access ASC LIMIT ?"
                    ")",
                    (namespace, count - self.max_size),
                )

        self._write_locked(operation)

    def accept(self, namespace: str, key: str, value: Any, *, cancel_event=None) -> str:
        """Durably protect a paid result until its unique final owner commits it."""
        if self.db_path == ":memory:":
            raise ProcessingError("Accepted extraction requires persistent storage")
        if self._serialize is not _cache_serialize or self._deserialize is not _cache_deserialize:
            raise ProcessingError("Accepted extraction serialization requires the native JSON codec")
        try:
            _check_accepted_value(value)
            blob = self._serialize(value)
            digest = hashlib.sha256(blob).hexdigest()
        except ProcessingError:
            raise
        except Exception as exc:
            raise ProcessingError("Accepted extraction serialization failed") from exc
        if len(blob) > 1024 * 1024:
            raise ProcessingError("Accepted extraction exceeds 1 MiB byte budget")

        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            receipt = conn.execute("SELECT digest FROM accepted_receipts WHERE namespace=? AND key=?", (namespace, key)).fetchone()
            row = conn.execute("SELECT value,accepted_digest FROM cache WHERE namespace=? AND key=?", (namespace, key)).fetchone()
            if receipt is not None and (row is None or row[1] is None):
                raise ProcessingError("Accepted extraction body missing; native adoption must be verified before reuse")
            if row is not None and row[1] is not None:
                if row != (blob, digest):
                    raise ProcessingError("Accepted extraction already contains a different result")
                return
            count = conn.execute("SELECT COUNT(*) FROM cache WHERE namespace=? AND accepted_digest IS NOT NULL", (namespace,)).fetchone()[0]
            size = conn.execute("SELECT COALESCE(SUM(length(value)),0) FROM cache WHERE accepted_digest IS NOT NULL").fetchone()[0]
            if count >= self.max_size or size + len(blob) > 64 * 1024 * 1024:
                raise ProcessingError("Accepted extraction capacity exhausted; adopt pending results before more paid work")
            conn.execute("INSERT INTO cache(namespace,key,value,expires_at,last_access,accepted_digest) VALUES(?,?,?,NULL,?,?) "
                         "ON CONFLICT(namespace,key) DO UPDATE SET value=excluded.value,expires_at=NULL,last_access=excluded.last_access,accepted_digest=excluded.accepted_digest",
                         (namespace, key, blob, time.time(), digest))
            conn.execute("INSERT INTO accepted_receipts(namespace,key,digest) VALUES(?,?,?)", (namespace, key, digest))

        self._write_locked(operation, strict=True, cancel_event=cancel_event)
        return digest

    def _accepted_read(self, operation, *, cancel_event=None):
        """Bound a WAL metadata/body read; codecs and writer commits stay outside."""
        if self._read_conn is None:
            raise ProcessingError("Accepted extraction requires persistent storage")
        deadline = time.monotonic() + 0.5
        def cancelled():
            return time.monotonic() >= deadline or (cancel_event is not None and cancel_event.is_set())
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise ProcessingError("Accepted extraction read cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AcceptedReadContention("Accepted extraction read deadline exceeded waiting for owner")
            if self._read_lock.acquire(timeout=min(.05, remaining)):
                break
        try:
            self._read_conn.set_progress_handler(lambda: int(cancelled()), 1000)
            self._read_conn.execute("BEGIN")
            result = operation(self._read_conn)
            # A scheduling pause after completed SQL must not invalidate a paid receipt.
            if cancel_event is not None and cancel_event.is_set():
                raise ProcessingError("Accepted extraction read cancelled")
            return result
        except ProcessingError:
            raise
        except sqlite3.Error as exc:
            raise ProcessingError("Accepted extraction read failed; paid work must not restart") from exc
        finally:
            try:
                self._read_conn.set_progress_handler(None, 0)
                self._read_conn.rollback()
            except sqlite3.Error:
                pass
            finally:
                self._read_lock.release()

    def accepted_digest(self, namespace: str, key: str) -> str | None:
        """Small durable acceptance identity; absence alone permits new work."""
        def operation(conn):
            row = conn.execute("SELECT digest FROM accepted_receipts WHERE namespace=? AND key=?", (namespace, key)).fetchone()
            if row is None:
                orphan = conn.execute("SELECT 1 FROM cache WHERE namespace=? AND key=? AND accepted_digest IS NOT NULL", (namespace, key)).fetchone()
                if orphan is not None:
                    raise ProcessingError("Accepted extraction receipt missing; explicit recovery required")
                return None
            return row[0]
        return self._accepted_read(operation)

    def has_accepted_body(self, namespace: str, key: str, digest: str) -> bool:
        return self._accepted_read(lambda conn: conn.execute(
            "SELECT 1 FROM cache WHERE namespace=? AND key=? AND accepted_digest=?",
            (namespace, key, digest)).fetchone() is not None)

    def get_accepted(self, namespace: str, key: str, *, cancel_event=None) -> Any:
        """Read a bounded immutable blob, then verify/decode outside all DB locks."""
        row = self._accepted_read(lambda conn: conn.execute(
            "SELECT CASE WHEN length(value)<=1048576 THEN value END,accepted_digest FROM cache WHERE namespace=? AND key=? AND accepted_digest IS NOT NULL",
            (namespace, key)).fetchone(), cancel_event=cancel_event)
        if row is None:
            raise ProcessingError("Accepted extraction result missing")
        blob, digest = row
        if blob is None:
            raise ProcessingError("Accepted extraction exceeds stored byte budget; preserved for recovery")
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ProcessingError("Accepted extraction digest mismatch")
        if cancel_event is not None and cancel_event.is_set():
            raise ProcessingError("Accepted extraction read cancelled")
        try:
            return self._deserialize(blob)
        except Exception as exc:
            raise ProcessingError("Accepted extraction read failed; paid work must not restart") from exc

    def release_accepted(self, namespace: str, key: str, digest: str, *, cancel_event=None) -> None:
        """Call only after the final native owner has durably adopted the value."""
        def operation(conn):
            deleted = conn.execute("DELETE FROM cache WHERE namespace=? AND key=? AND accepted_digest=?", (namespace, key, digest)).rowcount
            if deleted != 1:
                raise ProcessingError("Accepted extraction receipt mismatch or result missing")
        self._write_locked(operation, strict=True, cancel_event=cancel_event)

    def clear(self, namespace: Optional[str] = None) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            if namespace is None:
                conn.execute("DELETE FROM cache WHERE accepted_digest IS NULL")
            else:
                conn.execute("DELETE FROM cache WHERE namespace=? AND accepted_digest IS NULL", (namespace,))

        self._write_locked(operation)

    def stats(self, namespace: str) -> Dict[str, int]:
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM cache WHERE namespace=?", (namespace,)
                ).fetchone()
                size = int(row[0]) if row else 0
            except sqlite3.Error as exc:
                self._rollback_locked()
                self.logger.warning(f"sqlite cache stats failed: {exc}")
                size = 0
        return {"size": size, "max_size": self.max_size}

    def close(self) -> None:
        """Close the underlying connection (safe to call more than once)."""
        with self._lock:
            with self._read_lock:
                try:
                    if self._read_conn is not None:
                        self._read_conn.close()
                    self._conn.close()
                except sqlite3.Error:
                    pass


class ExtractionCache:
    """
    LRU Cache for extraction results.

    Owns stable key derivation and the public ``get``/``set``/``clear`` API;
    delegates storage to a pluggable :class:`CacheBackend`. Defaults to a
    thread-safe in-memory backend, preserving the original behavior. Pass a
    persistent backend (e.g. :class:`SqliteCacheBackend`) to survive restarts.
    """

    def __init__(
        self,
        max_size: int = 1000,
        ttl: int = 3600,
        backend: Optional[CacheBackend] = None,
        identity_policy: str = "execution",
    ):
        """
        Initialize the cache.

        Args:
            max_size: Maximum number of items to store per namespace (used by
                the default in-memory backend)
            ttl: Time to live in seconds (default 1 hour)
            backend: Storage backend. Defaults to :class:`InMemoryBackend`.
        """
        self.max_size = max_size
        if identity_policy not in {"execution", "content"}:
            raise ValueError("identity_policy must be execution or content")
        self.identity_policy = identity_policy
        self.ttl = ttl
        self.logger = get_logger("extraction_cache")
        self.enabled = True
        self._backend: CacheBackend = (
            backend if backend is not None else InMemoryBackend(max_size=max_size)
        )

    # Backward-compat: some callers/tests reach into the historical internal
    # attributes. Proxy them to the backend when it exposes them (the default
    # in-memory backend does); otherwise present empty mappings.
    @property
    def _caches(self) -> Dict[str, Any]:
        return getattr(self._backend, "_caches", {})

    @property
    def _locks(self) -> Dict[str, Any]:
        return getattr(self._backend, "_locks", {})

    def _generate_key(self, text: str, **params) -> str:
        """
        Generate a stable cache key based on text and parameters.

        Note: Sensitive parameters like 'api_key' are excluded from the cache key
        to prevent security risks and ensure cache sharing where appropriate.
        """
        if self.identity_policy == "content":
            from .methods import _GENERATION_CACHE_KEYS
            params = dict(params)
            for key in {"model", "provider", "max_text_length", "structured_output_mode", *_GENERATION_CACHE_KEYS}:
                params.pop(key, None)
            scope = params.get("provider_scope")
            if isinstance(scope, dict):
                params["provider_scope"] = {key: value for key, value in scope.items()
                                            if key not in {"binding", "contextWindowTokens", "maxOutputTokens", "recipe"}}
        # Filter out sensitive keys. Exact-match (not substring) so legitimate
        # params such as "max_tokens" are never dropped.
        sensitive_keys = {
            "api_key",
            "apikey",
            "api_secret",
            "token",
            "access_token",
            "refresh_token",
            "session_token",
            "bearer_token",
            "password",
            "secret",
            "client_secret",
            "private_key",
            "auth",
            "authorization",
            "credential",
            "credentials",
        }
        filtered_params = {
            k: v for k, v in params.items() if k.lower() not in sensitive_keys
        }

        # Create a stable string representation of params
        # Sort keys to ensure consistent ordering
        param_str = json.dumps(filtered_params, sort_keys=True, default=str)

        # Combine text and params
        content = f"{text}|{param_str}"

        # Return hash (SHA-256 for better security than MD5)
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def get(self, namespace: str, text: str, **params) -> Optional[Any]:
        """
        Retrieve item from cache.

        Args:
            namespace: Cache namespace ("entities", "relations", "triplets")
            text: Input text used for extraction
            **params: Extraction parameters used

        Returns:
            Cached result or None if not found/expired
        """
        if not self.enabled:
            return None

        if namespace not in NAMESPACES:
            return None

        key = self._generate_key(text, **params)
        return self._backend.get(namespace, key)

    def set(self, namespace: str, text: str, value: Any, **params) -> None:
        """
        Add item to cache.

        Args:
            namespace: Cache namespace
            text: Input text
            value: Result to cache
            **params: Extraction parameters
        """
        if not self.enabled:
            return

        if namespace not in NAMESPACES:
            self.logger.warning(f"Unknown cache namespace: {namespace}")
            return

        key = self._generate_key(text, **params)
        self._backend.set(namespace, key, value, self.ttl)

    def clear(self, namespace: Optional[str] = None):
        """Clear cache(s)."""
        self._backend.clear(namespace)

    def _accepted_backend(self, namespace: str) -> SqliteCacheBackend:
        if not self.enabled:
            raise ProcessingError("Accepted extraction cache disabled")
        if namespace not in NAMESPACES:
            raise ProcessingError("Unknown accepted extraction namespace")
        if not isinstance(self._backend, SqliteCacheBackend) or self._backend.db_path == ":memory:":
            raise ProcessingError("Accepted extraction requires persistent SQLite backend")
        return self._backend

    def accept(self, namespace: str, text: str, value: Any, *, cancel_event=None, **params) -> str:
        """Confirm a durable result before reporting paid extraction complete."""
        backend = self._accepted_backend(namespace)
        _check_accepted_value([text, params])
        return backend.accept(namespace, self._generate_key(text, **params), value, cancel_event=cancel_event)

    def get_accepted(self, namespace: str, text: str, *, cancel_event=None, **params) -> Any:
        _check_accepted_value([text, params])
        return self._accepted_backend(namespace).get_accepted(namespace, self._generate_key(text, **params), cancel_event=cancel_event)

    def accepted_digest(self, namespace: str, text: str, **params) -> str | None:
        _check_accepted_value([text, params])
        return self._accepted_backend(namespace).accepted_digest(namespace, self._generate_key(text, **params))

    def has_accepted_body(self, namespace: str, text: str, digest: str, **params) -> bool:
        _check_accepted_value([text, params])
        return self._accepted_backend(namespace).has_accepted_body(namespace, self._generate_key(text, **params), digest)

    def release_accepted(self, namespace: str, text: str, digest: str, *, cancel_event=None, **params) -> None:
        _check_accepted_value([text, params])
        self._accepted_backend(namespace).release_accepted(namespace, self._generate_key(text, **params), digest, cancel_event=cancel_event)

    def get_stats(self) -> Dict[str, Dict[str, int]]:
        """Get cache statistics (delegated to the backend so the reported
        ``max_size`` reflects the limit actually in effect)."""
        return {ns: dict(self._backend.stats(ns)) for ns in NAMESPACES}


# Global cache instance
extraction_cache = ExtractionCache()
