"""Schema-valid atomic writes for finalized node history."""

import copy
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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


@dataclass(slots=True)
class HistorySession:
    """In-memory history owned by one execution session."""

    path: Path
    execution_id: str
    graph: PolicyGraph
    _document: dict[str, Any]
    schema_path: Path = DEFAULT_HISTORY_SCHEMA

    @classmethod
    def initialize(
        cls,
        path: Path,
        execution_id: str,
        graph: PolicyGraph,
        schema_path: Path = DEFAULT_HISTORY_SCHEMA,
        created_at: datetime | None = None,
    ) -> "HistorySession":
        """Create and persist empty history for a new execution."""

        if path.exists():
            raise FileExistsError(f"Node history already exists: {path}")
        timestamp = created_at or datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            raise ValueError("created_at must include timezone information.")
        schema = load_json_object(schema_path)
        properties = schema["$defs"]["HistoryMetadata"]["properties"]
        document = {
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
            schema_path=schema_path,
        )
        atomic_write_text(path, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        return cls(
            path=path,
            execution_id=execution_id,
            graph=graph,
            _document=document,
            schema_path=schema_path,
        )

    @classmethod
    def load(
        cls,
        path: Path,
        execution_id: str,
        graph: PolicyGraph,
        schema_path: Path = DEFAULT_HISTORY_SCHEMA,
    ) -> "HistorySession":
        """Load and validate history once for an execution session."""

        document = load_json_object(path)
        validate_history(
            document,
            execution_id,
            graph_id=graph.graph_id,
            graph_version=graph.graph_version,
            graph_hash=graph.graph_hash,
            schema_path=schema_path,
        )
        validate_history_graph(document, graph)
        document.setdefault("hook_entries", [])
        return cls(
            path=path,
            execution_id=execution_id,
            graph=graph,
            _document=document,
            schema_path=schema_path,
        )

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
        node_id: str | None = None,
        attempt: int | None = None,
        status: str | None = None,
        *,
        fields: tuple[str, ...] | None = None,
        hook_phase: HookPhase | None = None,
    ) -> dict[str, Any] | None:
        """Copy selected fields from the latest matching node entry or hook slot."""
        collection = "entries" if hook_phase is None else "hook_entries"
        for entry in reversed(self._document[collection]):
            if hook_phase is not None and entry["phase"] != hook_phase:
                continue
            if (node_id is not None or hook_phase is not None) and entry["node_id"] != node_id:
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

        self._append("entries", entry)

    def append_hook(self, entry: dict[str, Any]) -> None:
        """Validate and atomically persist one finalized hook attempt."""

        self._append("hook_entries", entry)

    def finalize(self) -> None:
        """Compute, validate, and atomically persist the execution summary."""

        summary = build_execution_summary(
            self._document["entries"],
            self._document["hook_entries"],
        )
        document = {**self._document, "execution_graph_summary": summary}
        self._write_update(document, "execution_graph_summary")
        self._document = document

    def _append(self, collection: str, entry: dict[str, Any]) -> None:
        entries = self._document[collection]
        entries.append(copy.deepcopy(entry))
        try:
            self._write_update(self._document, collection)
        except Exception:
            entries.pop()
            raise

    def _write_update(self, document: dict[str, Any], field: str) -> None:
        if self.schema_path == DEFAULT_HISTORY_SCHEMA:
            validate_history_update(document, field)
        else:
            # A custom schema may constrain several entries together.
            validate_history(
                document,
                self.execution_id,
                graph_id=self.graph.graph_id,
                graph_version=self.graph.graph_version,
                graph_hash=self.graph.graph_hash,
                schema_path=self.schema_path,
            )
        atomic_write_text(self.path, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
