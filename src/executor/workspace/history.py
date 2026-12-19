"""Stage completed attempts as JSON Lines and publish the final history as JSON."""

import copy
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, RLock
from typing import Any, BinaryIO

from executor.utils import atomic_write_text
from executor.graph import PolicyGraph
from executor.telemetry.trajectory import build_execution_summary
from executor.types import HookPhase
from executor.validation import (
    DEFAULT_HISTORY_SCHEMA,
    load_json_object,
    validate_history,
    validate_history_graph,
    validate_history_update,
)


_history_lock_registry_lock = Lock()
_history_locks: dict[str, RLock] = {}


def _history_lock_for(path: Path) -> RLock:
    """Return the process-wide re-entrant lock for one history path."""
    key = str(path.resolve())
    with _history_lock_registry_lock:
        lock = _history_locks.get(key)
        if lock is None:
            lock = RLock()
            _history_locks[key] = lock
        return lock


def _read_history(path: Path) -> tuple[dict[str, Any], int | None]:
    """Return the saved history and the end of its last complete staging line."""
    stage = Path(str(path).removesuffix(".json") + ".jsonl")
    if not stage.is_file():
        return load_json_object(path), None
    with stage.open("rb") as stream:
        header = stream.readline()
        if not header.endswith(b"\n"):
            # An interrupted first append to an older JSON history can use its original base.
            return load_json_object(path), 0
        document = json.loads(header)
        offset = len(header)
        for line in stream:
            if not line.endswith(b"\n"):
                break
            collection, entry = json.loads(line)
            if collection in ("entries", "hook_entries"):
                document[collection].append(entry)
                document.pop("execution_graph_summary", None)
            elif collection == "execution_graph_summary":
                document[collection] = entry
            else:
                raise ValueError(f"Unknown staged history collection: {collection}")
            offset += len(line)
    return document, offset


def _seek_for_append(stream: BinaryIO, offset: int) -> None:
    """Reject a stale writer and discard only an unterminated last line."""
    end = stream.seek(0, os.SEEK_END)
    if end == offset:
        return
    stream.seek(offset)
    if end < offset or stream.readline().endswith(b"\n"):
        raise RuntimeError("Node history changed since it was loaded.")
    stream.seek(offset)
    stream.truncate()


@dataclass(slots=True)
class HistorySession:
    """In-memory history owned by one execution session."""

    path: Path
    execution_id: str
    graph: PolicyGraph
    _document: dict[str, Any]
    _staged_bytes: int | None = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def initialize(
        cls,
        path: Path,
        execution_id: str,
        graph: PolicyGraph,
        created_at: datetime | None = None,
    ) -> "HistorySession":
        """Create and persist empty history for a new execution."""

        timestamp = created_at or datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            raise ValueError("created_at must include timezone information.")
        schema = load_json_object(DEFAULT_HISTORY_SCHEMA)
        properties = schema["$defs"]["HistoryMetadata"]["properties"]
        document: dict[str, Any] = {
            "history_metadata": {
                "schema_version": properties["schema_version"]["const"],
                "execution_id": execution_id,
                "graph_id": graph.graph_id,
                "graph_version": graph.graph_version,
                "graph_hash": graph.graph_hash,
                "created_at": timestamp.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            },
            "hook_entries": [],
            "entries": [],
        }
        validate_history(
            document,
            execution_id,
            graph_id=graph.graph_id,
            graph_version=graph.graph_version,
            graph_hash=graph.graph_hash,
            schema_path=DEFAULT_HISTORY_SCHEMA,
        )
        session = cls(path, execution_id, graph, document)
        with _history_lock_for(path):
            session._stage()
        return session

    @classmethod
    def load(
        cls,
        path: Path,
        execution_id: str,
        graph: PolicyGraph,
    ) -> "HistorySession":
        """Load and validate history once for an execution session."""

        with _history_lock_for(path):
            document, staged_bytes = _read_history(path)
        validate_history(
            document,
            execution_id,
            graph_id=graph.graph_id,
            graph_version=graph.graph_version,
            graph_hash=graph.graph_hash,
            schema_path=DEFAULT_HISTORY_SCHEMA,
        )
        validate_history_graph(document, graph)
        session = cls(path, execution_id, graph, document)
        session._staged_bytes = staged_bytes
        return session

    @property
    def document(self) -> dict[str, Any]:
        return copy.deepcopy(self._document)

    @property
    def entries(self) -> tuple[dict[str, Any], ...]:
        return tuple(copy.deepcopy(self._document["entries"]))

    @property
    def hook_entries(self) -> tuple[dict[str, Any], ...]:
        return tuple(copy.deepcopy(self._document["hook_entries"]))

    def find_entry(
        self,
        node_id: str,
        attempt: int | None = None,
        status: str | None = None,
        *,
        fields: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        """Copy selected fields from the latest matching node entry."""
        for entry in reversed(self._document["entries"]):
            if entry["node_id"] != node_id:
                continue
            if attempt is not None and entry["attempt"] != attempt:
                continue
            if status is not None and entry["status"] != status:
                continue
            if fields is not None:
                entry = {key: entry[key] for key in fields}
            return copy.deepcopy(entry)
        return None

    def find_hook_entry(
        self,
        phase: HookPhase,
        node_id: str | None = None,
        attempt: int | None = None,
        status: str | None = None,
        *,
        fields: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        """Copy selected fields from the latest matching hook entry."""
        for entry in reversed(self._document["hook_entries"]):
            if entry["phase"] != phase or entry["node_id"] != node_id:
                continue
            if attempt is not None and entry["attempt"] != attempt:
                continue
            if status is not None and entry["status"] != status:
                continue
            if fields is not None:
                entry = {key: entry[key] for key in fields}
            return copy.deepcopy(entry)
        return None

    def append(self, entry: dict[str, Any]) -> None:
        """Validate and atomically persist one finalized history entry."""

        with _history_lock_for(self.path):
            self._append("entries", copy.deepcopy(entry))

    def append_hook(self, entry: dict[str, Any]) -> None:
        """Validate and atomically persist one finalized hook attempt."""

        with _history_lock_for(self.path):
            self._append("hook_entries", copy.deepcopy(entry))

    def finalize(self) -> None:
        """Compute, validate, and atomically persist the execution summary."""

        with _history_lock_for(self.path):
            self._finalize()

    def _finalize(self) -> None:
        summary = build_execution_summary(
            self._document["entries"],
            self._document["hook_entries"],
        )
        document: dict[str, Any] = {
            **self._document,
            "execution_graph_summary": summary,
        }
        validate_history_update(document, "execution_graph_summary")
        stage = Path(str(self.path).removesuffix(".json") + ".jsonl")
        if self._staged_bytes is None:
            if summary == self._document.get("execution_graph_summary"):
                return
            self._check_saved_json()
        else:
            with stage.open("r+b") as stream:
                _seek_for_append(stream, self._staged_bytes)
        atomic_write_text(self.path, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        if self._staged_bytes is not None:
            stage.unlink()
        self._staged_bytes = None
        self._document = document

    def _append(self, collection: str, entry: dict[str, Any]) -> None:
        # Keep readers on the previous snapshot until the append reaches disk.
        document: dict[str, Any] = {
            **self._document,
            collection: [*self._document[collection], entry],
        }
        document.pop("execution_graph_summary", None)
        validate_history_update(document, collection)
        if collection == "entries":
            previous = self.find_entry(entry["node_id"], entry["attempt"])
        else:
            previous = self.find_hook_entry(
                entry["phase"], entry["node_id"], entry["attempt"]
            )
        if previous is not None:
            if previous != entry:
                raise ValueError(f"Conflicting finalized history attempt: {entry['node_id']}, {entry['attempt']}")
            return
        self._stage((collection, entry))
        self._document = document

    def _check_saved_json(self) -> None:
        """Check for newer history before extending a previously exported JSON."""
        saved, staged_bytes = _read_history(self.path)
        if staged_bytes is not None or saved != self._document:
            raise RuntimeError("Node history changed since it was loaded.")

    def _stage(self, record: tuple[str, dict[str, Any]] | None = None) -> None:
        stage = Path(str(self.path).removesuffix(".json") + ".jsonl")
        offset = self._staged_bytes or 0
        if self._staged_bytes is None:
            if record is not None:
                self._check_saved_json()
            elif self.path.exists():
                raise FileExistsError(f"Node history already exists: {self.path}")
        rows: list[object] = [self._document] if offset == 0 else []
        if record is not None:
            rows.append(record)
        lines = [json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows]
        data = ("\n".join(lines) + "\n").encode("utf-8")
        with stage.open("xb" if self._staged_bytes is None else "r+b") as stream:
            _seek_for_append(stream, offset)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            except OSError:
                if self._staged_bytes is None:
                    stream.close()
                    stage.unlink()
                else:
                    stream.truncate(offset)
                raise
        self._staged_bytes = offset + len(data)
