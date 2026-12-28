"""Cross-process coordination for persisted ContextGraph files."""

from __future__ import annotations

import contextlib
import os
import threading
import time
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

_LOCK_TIMEOUT_SECONDS = 30.0
_guard = threading.Lock()
_thread_locks: dict[str, threading.RLock] = {}
_held = threading.local()
_T = TypeVar("_T")


class GraphFileLockError(RuntimeError):
    """The graph sidecar lock could not be acquired safely."""


def normalized_graph_path(path: str | os.PathLike[str]) -> Path:
    """Return the canonical absolute path used to derive a graph lock name."""
    return Path(path).expanduser().resolve(strict=False)


def graph_lock_path(path: str | os.PathLike[str]) -> Path:
    """Return the permanent sidecar path, e.g. ``graph.json.lock``."""
    graph_path = normalized_graph_path(path)
    return graph_path.with_name(graph_path.name + ".lock")


def _try_lock(fd: int) -> bool:
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
    if msvcrt is not None:  # pragma: no cover - Windows
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    raise GraphFileLockError(
        "This platform has no supported OS file-locking primitive."
    )


def _unlock(fd: int) -> None:
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
    elif msvcrt is not None:  # pragma: no cover - Windows
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def graph_file_lock(
    path: str | os.PathLike[str], timeout: float = _LOCK_TIMEOUT_SECONDS
) -> Iterator[None]:
    """Exclusively lock a graph transaction using its permanent sidecar file.

    The OS releases the lock on process exit. The sidecar itself must never be
    removed: doing so can split participants across different locked inodes.
    Nested calls in one thread reuse the outer OS lock.
    """
    graph_path = normalized_graph_path(path)
    key = str(graph_path)
    with _guard:
        local_lock = _thread_locks.setdefault(key, threading.RLock())
    if not local_lock.acquire(timeout=max(timeout, 0)):
        raise GraphFileLockError(
            f"Timed out waiting for graph lock {graph_lock_path(graph_path)}; "
            "no write was performed."
        )
    held = getattr(_held, "locks", None)
    if held is None:
        held = _held.locks = {}
    nested = held.get(key)
    if nested is not None:
        held[key] = (nested[0], nested[1] + 1)
        try:
            yield
        finally:
            held[key] = (nested[0], nested[1])
            local_lock.release()
        return

    sidecar = graph_lock_path(graph_path)
    fd = -1
    os_locked = False
    try:
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(sidecar), os.O_CREAT | os.O_RDWR, 0o600)
        if (
            msvcrt is not None and os.fstat(fd).st_size == 0
        ):  # pragma: no cover - Windows
            os.write(fd, b"\0")
        deadline = time.monotonic() + timeout
        while True:
            if _try_lock(fd):
                os_locked = True
                break
            if time.monotonic() >= deadline:
                raise GraphFileLockError(
                    f"Timed out waiting for graph lock {sidecar}; no write was performed."
                )
            time.sleep(0.05)
        held[key] = (fd, 1)
        yield
    except GraphFileLockError:
        raise
    except OSError as exc:
        if os_locked:
            raise
        raise GraphFileLockError(
            f"Could not acquire graph lock {sidecar}: {exc}"
        ) from exc
    finally:
        held.pop(key, None)
        if fd >= 0:
            try:
                if os_locked:
                    _unlock(fd)
            finally:
                os.close(fd)
        local_lock.release()


def edit_graph_file(path: str | os.PathLike[str], update: Callable[[Any], _T]) -> _T:
    """Safely load, modify and atomically save a graph under the shared lock.

    Independent Python writers should use this API instead of calling
    ``ContextGraph.save_to_file`` directly when sharing an MCP/CLI graph file.
    """
    graph_path = normalized_graph_path(path)
    from .context_graph import ContextGraph

    with graph_file_lock(graph_path):
        graph = ContextGraph(advanced_analytics=True)
        if graph_path.is_file() and graph_path.stat().st_size:
            graph.load_from_file(graph_path)
        result = update(graph)
        graph.save_to_file(graph_path)
        return result


def locked_graph_session(function: Callable[..., _T]) -> Callable[..., _T]:
    """Run an MCP entrypoint under the configured graph's shared lock."""

    @wraps(function)
    def wrapped(*args: Any, **kwargs: Any) -> _T:
        path = os.environ.get("SEMANTICA_KG_PATH", "").strip()
        if not path:
            return function(*args, **kwargs)
        with graph_file_lock(path):
            return function(*args, **kwargs)

    return wrapped


def locked_graph_write(function: Callable[..., Any]) -> Callable[..., Any]:
    """Run a mutating MCP tool's full read-modify-write under the shared lock."""

    @wraps(function)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        try:
            return locked_graph_session(function)(*args, **kwargs)
        except GraphFileLockError as exc:
            return {"error": str(exc)}
        except Exception as exc:
            return {"error": f"Graph operation failed: {exc}"}

    return wrapped
