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
from executor.validation import (
    DEFAULT_HISTORY_SCHEMA,
    load_json_object,
    validate_history,
    validate_history_graph,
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
        node_id: str,
        attempt: int | None = None,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        """Return one node's most recent matching attempt without copying history."""

        for entry in reversed(self._document["entries"]):
            if entry["node_id"] != node_id:
                continue
            if attempt is not None and entry["attempt"] != attempt:
                continue
            if status is not None and entry["status"] != status:
                continue
            return copy.deepcopy(entry)
        return None

    def append(self, entry: dict[str, Any]) -> None:
        """Validate and atomically persist one finalized history entry."""

        self._append("entries", entry)

    def append_hook(self, entry: dict[str, Any]) -> None:
        """Validate and atomically persist one finalized hook attempt."""

        self._append("hook_entries", entry)

    def finalize(self) -> None:
        """Compute and persist the execution_graph_summary after all nodes complete."""

        summary = build_execution_summary(
            self._document["entries"],
            self._document["hook_entries"],
        )
        self._document["execution_graph_summary"] = summary
        atomic_write_text(self.path, json.dumps(self._document, indent=2, ensure_ascii=False) + "\n")

    def _append(self, collection: str, entry: dict[str, Any]) -> None:
        self._document[collection].append(copy.deepcopy(entry))
        try:
            validate_history(
                self._document,
                self.execution_id,
                graph_id=self.graph.graph_id,
                graph_version=self.graph.graph_version,
                graph_hash=self.graph.graph_hash,
                schema_path=self.schema_path,
            )
            atomic_write_text(self.path, json.dumps(self._document, indent=2, ensure_ascii=False) + "\n")
        except Exception:
            self._document[collection].pop()
            raise
