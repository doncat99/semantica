"""Session-local caching of a persisted ContextGraph's file revision."""

from __future__ import annotations

import os
import stat
import threading
from typing import Any, NamedTuple, Optional


class _FileRevision(NamedTuple):
    size: int
    modified_ns: int
    changed_ns: int
    directory_modified_ns: int
    directory_changed_ns: int


class _PersistedGraphCache:
    """Replace the cached graph only after a complete, stable native load."""

    def __init__(self) -> None:
        self.graph: Optional[Any] = None
        self.path: Optional[str] = None
        self.revision: Optional[_FileRevision] = None
        self._reload_required = False
        self._lock = threading.RLock()

    @staticmethod
    def _revision(path: str) -> Optional[_FileRevision]:
        try:
            source = os.stat(path)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(source.st_mode):
            raise OSError("The configured graph source is not a regular file.")
        directory = os.stat(os.path.dirname(os.path.abspath(path)))
        return _FileRevision(
            source.st_size,
            source.st_mtime_ns,
            source.st_ctime_ns,
            directory.st_mtime_ns,
            directory.st_ctime_ns,
        )

    def get_graph(self, graph: Optional[Any], path: str) -> Any:
        with self._lock:
            if graph is not self.graph:
                self.graph = graph
                self.path = None
                self.revision = None
                self._reload_required = False

            revision = self._revision(path) if path else None
            if (
                graph is not None
                and self.path == path
                and self.revision == revision
                and not self._reload_required
            ):
                return graph
            if graph is not None and self.path is None and not path:
                self.path = path
                return graph

            populated = (
                self.path == path
                and self.revision is not None
                and self.revision.size > 0
            )
            if path and populated and (revision is None or revision.size == 0):
                raise ValueError(
                    "A populated graph source is missing or empty; repair it before retrying."
                )

            from .context_graph import ContextGraph

            candidate = ContextGraph(advanced_analytics=True)
            if path:
                if revision is not None and revision.size > 0:
                    candidate.load_from_file(path)
                if self._revision(path) != revision:
                    raise ValueError(
                        "The graph source changed while loading; retry after it is stable."
                    )

            self.graph = candidate
            self.path = path
            self.revision = revision
            self._reload_required = False
            return candidate

    def save_graph(self, graph: Any, path: str) -> None:
        with self._lock:
            try:
                if (
                    graph is not self.graph
                    or path != self.path
                    or self._reload_required
                    or self._revision(path) != self.revision
                ):
                    raise ValueError(
                        "The graph source changed before saving; retry after reloading it."
                    )
                graph.save_to_file(path)
                self.revision = self._revision(path)
            except Exception:
                # Atomic graph saves leave the prior file intact when they
                # fail before replacement. Keep the live graph usable when
                # its recorded source revision is still unchanged; force a
                # reload only if the file actually moved during the attempt.
                self._reload_required = self._revision(path) != self.revision
                raise
