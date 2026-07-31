"""Immutable graph and optional overlay lifecycle."""

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from policy_graph_executor.validation import (
    DEFAULT_GRAPH_SCHEMA,
    DEFAULT_OVERLAY_SCHEMA,
    canonical_graph_hash,
    load_json_object,
    validate_graph,
    validate_overlay,
)


@dataclass(frozen=True, slots=True)
class PolicyGraph:
    """One validated graph with optional additive overlay."""

    _graph: dict[str, Any]
    _graph_path: Path
    _graph_hash: str
    _overlay: dict[str, Any] | None = None
    _overlay_path: Path | None = None

    @classmethod
    def load(
        cls,
        graph_path: Path,
        overlay_path: Path | None = None,
        graph_schema_path: Path = DEFAULT_GRAPH_SCHEMA,
        overlay_schema_path: Path = DEFAULT_OVERLAY_SCHEMA,
    ) -> "PolicyGraph":
        """Load and validate one graph and its optional overlay."""

        graph = load_json_object(graph_path)
        validate_graph(graph, schema_path=graph_schema_path)
        graph_hash = canonical_graph_hash(graph)
        overlay: dict[str, Any] | None = None
        if overlay_path is not None:
            overlay = load_json_object(overlay_path)
            validate_overlay(overlay, graph, schema_path=overlay_schema_path)
        return cls(
            _graph=graph,
            _graph_path=graph_path,
            _graph_hash=graph_hash,
            _overlay=overlay,
            _overlay_path=overlay_path,
        )

    @property
    def policy_id(self) -> str:
        return self._graph["graph_metadata"]["policy_id"]

    @property
    def graph_id(self) -> str:
        return self._graph["graph_metadata"]["graph_id"]

    @property
    def graph_version(self) -> str:
        return self._graph["graph_metadata"]["graph_version"]

    @property
    def graph_hash(self) -> str:
        return self._graph_hash

    @property
    def graph_path(self) -> Path:
        return self._graph_path

    @property
    def overlay_path(self) -> Path | None:
        return self._overlay_path

    @property
    def has_overlay(self) -> bool:
        return self._overlay is not None

    @property
    def entry_nodes(self) -> tuple[str, ...]:
        return tuple(self._graph["entry_nodes"])

    @property
    def graph_guidance(self) -> str:
        if self._overlay is None:
            return ""
        return self._overlay.get("graph_guidance", "")

    def node(self, node_id: str) -> dict[str, Any]:
        """Return an isolated copy of one graph node."""

        return copy.deepcopy(self._graph["nodes"][node_id])

    def node_guidance(self, node_id: str) -> str:
        overlay_node = self._overlay_node(node_id)
        return overlay_node.get("guidance", "")

    def knowledge_refs(self, node_id: str) -> list[dict[str, Any]]:
        """Return graph and overlay knowledge references merged by ref."""

        node = self._graph["nodes"][node_id]
        overlay_node = self._overlay_node(node_id)
        return _merge_references(
            node["knowledge_refs"],
            overlay_node.get("knowledge_refs", []),
        )

    def skill_bindings(self, node_id: str) -> list[dict[str, Any]]:
        """Return graph and overlay skill bindings merged by ref."""

        node = self._graph["nodes"][node_id]
        overlay_node = self._overlay_node(node_id)
        return _merge_references(
            node["skills"],
            overlay_node.get("skills", []),
        )

    def _overlay_node(self, node_id: str) -> dict[str, Any]:
        if self._overlay is None:
            return {}
        return self._overlay["nodes"].get(node_id, {})


def _merge_references(
    graph_references: list[dict[str, Any]],
    overlay_references: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for reference in [*graph_references, *overlay_references]:
        ref = reference["ref"]
        if ref not in seen:
            seen.add(ref)
            merged.append(reference.copy())
    return merged
