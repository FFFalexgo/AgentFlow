"""Immutable policy graph package lifecycle."""

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from executor.settings import DEFAULT_MEMORY_FORMAT
from executor.tool.tool_utils import ToolConfig
from executor.types import ExecutorType, HookPhase, MemoryFormat
from executor.validation import (
    DEFAULT_GRAPH_SCHEMA,
    DEFAULT_OVERLAY_SCHEMA,
    canonical_graph_hash,
    load_json_object,
    validate_graph,
    validate_graph_hook_sources,
    validate_node_hook_sources,
    validate_overlay,
    validate_resources_directory,
    validate_tool_sources,
)


@dataclass(frozen=True, slots=True)
class PolicyGraph:
    """One validated policy graph package with an optional overlay."""

    _graph: dict[str, Any]
    _package_root: Path
    _graph_path: Path
    _memory_template_path: Path
    _memory_format: MemoryFormat
    _graph_hash: str
    _resources_directory: Path | None = None
    _overlay: dict[str, Any] | None = None
    _overlay_path: Path | None = None

    @classmethod
    def load(
        cls,
        package_root: Path,
        graph_schema_path: Path = DEFAULT_GRAPH_SCHEMA,
        overlay_schema_path: Path = DEFAULT_OVERLAY_SCHEMA,
    ) -> "PolicyGraph":
        """Load and validate one policy graph package."""

        resolved_package_root = package_root.resolve()
        if not resolved_package_root.is_dir():
            raise ValueError(
                f"Policy graph package must be a directory: "
                f"{resolved_package_root}"
            )
        graph_path = resolved_package_root / "graph.json"
        memory_template_json = resolved_package_root / "memory.json"
        memory_template_md = resolved_package_root / "memory.md"
        skills_candidate = resolved_package_root / "skills"
        resources_candidate = resolved_package_root / "resources"
        overlay_candidate = resolved_package_root / "overlay.json"
        if not graph_path.is_file():
            raise ValueError(
                f"Policy graph package is missing graph.json: "
                f"{resolved_package_root}"
            )
        # JSON is preferred when a package ships both, e.g. mid-migration.
        memory_format: MemoryFormat
        if memory_template_json.is_file():
            memory_template_path = memory_template_json
            memory_format = DEFAULT_MEMORY_FORMAT
        elif memory_template_md.is_file():
            memory_template_path = memory_template_md
            memory_format = "md"
        else:
            raise ValueError(
                "Policy graph package is missing memory.json or memory.md: "
                f"{resolved_package_root}"
            )
        if skills_candidate.exists() and not skills_candidate.is_dir():
            raise ValueError(
                f"Policy graph package skills must be a directory: "
                f"{skills_candidate}"
            )
        resources_directory = validate_resources_directory(
            resources_candidate
        )
        if overlay_candidate.exists() and not overlay_candidate.is_file():
            raise ValueError(
                f"Policy graph package overlay.json must be a file: "
                f"{overlay_candidate}"
            )
        overlay_path = overlay_candidate if overlay_candidate.is_file() else None
        graph = load_json_object(graph_path)
        validate_graph(graph, schema_path=graph_schema_path)
        graph_hash = canonical_graph_hash(graph)
        overlay: dict[str, Any] | None = None
        if overlay_path is not None:
            overlay = load_json_object(overlay_path)
            validate_overlay(overlay, graph, schema_path=overlay_schema_path)
            validate_graph_hook_sources(resolved_package_root, overlay)
            validate_node_hook_sources(resolved_package_root, overlay)
            validate_tool_sources(resolved_package_root, overlay)
        return cls(
            _graph=graph,
            _package_root=resolved_package_root,
            _graph_path=graph_path,
            _memory_template_path=memory_template_path,
            _memory_format=memory_format,
            _graph_hash=graph_hash,
            _resources_directory=resources_directory,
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
    def package_root(self) -> Path:
        return self._package_root

    @property
    def graph_path(self) -> Path:
        return self._graph_path

    @property
    def memory_template_path(self) -> Path:
        return self._memory_template_path

    @property
    def memory_format(self) -> MemoryFormat:
        """Return the format the package's memory template is written in."""

        return self._memory_format

    @property
    def skills_directory(self) -> Path:
        """Return the package's default native skills directory."""

        return self._package_root / "skills"

    @property
    def resources_directory(self) -> Path | None:
        """Return the validated optional graph resources directory."""

        return self._resources_directory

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

    @property
    def graph_hooks(self) -> dict[str, dict[str, Any]]:
        """Return copied human-owned pre-run and post-run hook slots."""

        if self._overlay is None:
            return {}
        return dict(self._overlay.get("hooks", {}))

    def node_hooks(self, node_id: str) -> dict[str, dict[str, Any]]:
        """Return copied pre-node and post-node hook slots for a node."""

        return dict(self._overlay_node(node_id).get("hooks", {}))

    def hook_class(
        self,
        phase: HookPhase,
        node_id: str | None = None,
    ) -> str | None:
        """Return the class reference configured for one hook slot."""

        slot = self._hook_slot(phase, node_id)
        return None if slot is None else slot["hook_class"]

    def hook_max_attempts(
        self,
        phase: HookPhase,
        node_id: str | None = None,
    ) -> int | None:
        """Return one hook slot's required attempt cap, or None if unconfigured."""

        slot = self._hook_slot(phase, node_id)
        return None if slot is None else slot["max_attempts"]

    def hook_model_config(
        self,
        phase: HookPhase,
        node_id: str | None = None,
    ) -> dict[str, str] | None:
        """Return one hook slot's overlay model_config (`model`, optional `alias`), or None."""

        slot = self._hook_slot(phase, node_id)
        config = None if slot is None else slot.get("model_config")
        return None if config is None else copy.deepcopy(config)

    def _hook_slot(
        self,
        phase: HookPhase,
        node_id: str | None,
    ) -> dict[str, Any] | None:
        if node_id is None:
            return self.graph_hooks.get(phase)
        return self.node_hooks(node_id).get(phase)

    def hook_source_paths(self) -> tuple[Path, ...]:
        """Return every validated package path referenced by a hook."""

        if self._overlay is None:
            return ()
        references = list(self.graph_hooks.values())
        for overlay_node in self._overlay["nodes"].values():
            references.extend(overlay_node.get("hooks", {}).values())
        paths = {
            self._package_root
            / Path(*reference["hook_class"].rpartition(":")[0].split("/"))
            for reference in references
        }
        return tuple(sorted(paths, key=str))

    def node_local_tools(self, node_id: str) -> tuple[str, ...]:
        """Return one node's overlay `local_tools` references (`<path>.py:<symbol>`)."""

        return tuple(
            entry["tool_reference"]
            for entry in self._overlay_node(node_id).get("local_tools", [])
        )

    def node_mcp_tools(self, node_id: str) -> tuple[str, ...]:
        """Return one node's overlay `mcp_tools` references (`<server>:<tool>`)."""

        return tuple(
            entry["tool_reference"]
            for entry in self._overlay_node(node_id).get("mcp_tools", [])
        )

    def node_local_tool_configs(self, node_id: str) -> dict[str, ToolConfig]:
        """Return one node's `local_tools` configs keyed by tool reference."""

        return {
            entry["tool_reference"]: ToolConfig(**entry)
            for entry in self._overlay_node(node_id).get("local_tools", [])
        }

    def node_mcp_tool_configs(self, node_id: str) -> dict[str, ToolConfig]:
        """Return one node's `mcp_tools` configs keyed by tool reference."""

        return {
            entry["tool_reference"]: ToolConfig(**entry)
            for entry in self._overlay_node(node_id).get("mcp_tools", [])
        }

    def tool_source_paths(self) -> tuple[Path, ...]:
        """Return package source files of `local_tools` only; MCP tools have no package file."""

        if self._overlay is None:
            return ()
        paths = {
            self._package_root / Path(*entry["tool_reference"].rpartition(":")[0].split("/"))
            for overlay_node in self._overlay["nodes"].values()
            for entry in overlay_node.get("local_tools", [])
        }
        return tuple(sorted(paths, key=str))

    def mcp_tool_references(self) -> tuple[str, ...]:
        """Return every distinct `mcp_tools` reference in the overlay, in first-seen order."""

        if self._overlay is None:
            return ()
        return tuple(dict.fromkeys(
            entry["tool_reference"]
            for overlay_node in self._overlay["nodes"].values()
            for entry in overlay_node.get("mcp_tools", [])
        ))

    def local_tool_references(self) -> tuple[str, ...]:
        """Return every distinct `local_tools` reference in the overlay, in first-seen order."""

        if self._overlay is None:
            return ()
        return tuple(dict.fromkeys(
            entry["tool_reference"]
            for overlay_node in self._overlay["nodes"].values()
            for entry in overlay_node.get("local_tools", [])
        ))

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

    def skill_names(self, node_id: str) -> list[str]:
        """Return graph and overlay skill names in first-seen order."""

        node = self._graph["nodes"][node_id]
        overlay_node = self._overlay_node(node_id)
        return list(
            dict.fromkeys(
                [*node["skills"], *overlay_node.get("skills", [])]
            )
        )

    def output_schema(self, node_id: str) -> dict[str, Any] | None:
        """Return the overlay output schema for a node, or None."""

        overlay_node = self._overlay_node(node_id)
        schema = overlay_node.get("output_schema")
        return copy.deepcopy(schema) if schema else None

    def agent_type(self, node_id: str) -> ExecutorType | None:
        """Return the overlay agent_type for a node, or None."""

        overlay_node = self._overlay_node(node_id)
        return overlay_node.get("agent_type")

    def node_model_config(self, node_id: str) -> dict[str, str] | None:
        """Return the overlay model_config (`model`, optional `alias`) for a node, or None."""

        config = self._overlay_node(node_id).get("model_config")
        return None if config is None else copy.deepcopy(config)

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
