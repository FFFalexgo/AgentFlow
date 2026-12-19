"""JSON Schema and graph-aware validation."""

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Iterator, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError as JsonSchemaError

from executor.settings import PROJECT_ROOT
from executor.tool.local_tool import load_local_tools
from executor.tool.tool_utils import ToolLoadError
from executor.types import ExecutionStatus
from executor.utils import format_hook_id

if TYPE_CHECKING:
    from executor.node import NodeResult

DEFAULT_GRAPH_SCHEMA = PROJECT_ROOT / "schema" / "graph.schema.json"
DEFAULT_HISTORY_SCHEMA = PROJECT_ROOT / "schema" / "node-history.schema.json"
DEFAULT_OVERLAY_SCHEMA = PROJECT_ROOT / "schema" / "overlay.schema.json"


def validate_filename(name: str) -> str:
    """Validate and return one cross-platform filename."""

    if (
        not isinstance(name, str)
        or not name
        or name in {".", ".."}
        or "\0" in name
        or PurePosixPath(name).name != name
        or PureWindowsPath(name).name != name
    ):
        raise ValueError(f"Unsafe filename: {name!r}")
    return name


def validate_relative_path(path_text: str) -> PurePosixPath:
    """Validate and return one normalized relative POSIX path."""

    if not isinstance(path_text, str):
        raise ValueError("Relative path must be a string")
    if "\0" in path_text:
        raise ValueError("Relative path must not contain NUL characters")
    if "\\" in path_text:
        raise ValueError(f"Unsafe relative path: {path_text!r}")
    posix_path = PurePosixPath(path_text)
    if (
        posix_path.is_absolute()
        or ".." in posix_path.parts
        or posix_path.as_posix() != path_text
        or not posix_path.parts
    ):
        raise ValueError(f"Unsafe relative path: {path_text!r}")
    win_path = PureWindowsPath(path_text)
    if (
        win_path.is_absolute()
        or ".." in win_path.parts
        or win_path.as_posix() != path_text
        or not win_path.parts
    ):
        raise ValueError(f"Unsafe relative path: {path_text!r}")

    return posix_path


def validate_resources_directory(candidate: Path) -> Path | None:
    """Validate and return an optional graph resources directory."""

    if candidate.is_symlink():
        raise ValueError(
            f"Policy graph package resources must be a real directory: "
            f"{candidate}"
        )
    if not candidate.exists():
        return None
    if not candidate.is_dir():
        raise ValueError(
            f"Policy graph package resources must be a real directory: "
            f"{candidate}"
        )
    for path in candidate.rglob("*"):
        if path.is_symlink():
            raise ValueError(
                f"Graph resources must not contain symbolic links: {path}"
            )
        if not path.is_file() and not path.is_dir():
            raise ValueError(f"Unsupported graph resource path: {path}")
    return candidate


def validate_graph_hook_sources(
    package_root: Path,
    overlay: dict[str, Any],
) -> None:
    """Validate the source paths and classes of graph-level hooks.

    Checks that each hook's source file exists within the package and
    that it names a concrete `GraphHook` subclass, against the live
    package root at load time.
    """

    from executor.hook import GraphHook, HookError, load_hook_class

    for phase, slot in overlay.get("hooks", {}).items():
        hook_id = format_hook_id(phase, None)
        label = f"hook {hook_id!r}"
        class_reference = slot["hook_class"]
        _validate_source_path(package_root, label, class_reference.rpartition(":")[0])
        try:
            load_hook_class(package_root, class_reference, expected_base=GraphHook)
        except HookError as error:
            raise ValueError(f"Overlay {label} is invalid: {error}") from error


def validate_node_hook_sources(
    package_root: Path,
    overlay: dict[str, Any],
) -> None:
    """Validate the source paths and classes of node-level hooks.

    Checks that each hook's source file exists within the package and
    that it names a concrete `NodeHook` subclass, against the live
    package root at load time.
    """

    from executor.hook import HookError, NodeHook, load_hook_class

    for node_id, overlay_node in overlay.get("nodes", {}).items():
        for phase, slot in overlay_node.get("hooks", {}).items():
            hook_id = format_hook_id(phase, node_id)
            label = f"hook {hook_id!r}"
            class_reference = slot["hook_class"]
            _validate_source_path(package_root, label, class_reference.rpartition(":")[0])
            try:
                load_hook_class(package_root, class_reference, expected_base=NodeHook)
            except HookError as error:
                raise ValueError(f"Overlay {label} is invalid: {error}") from error


def validate_tool_sources(
    package_root: Path,
    overlay: dict[str, Any],
) -> None:
    """Validate `local_tools` paths, then load every referenced symbol as a BaseTool.

    Local-only: `mcp_tools` reference a server by name, so only their shape is
    checked (by the overlay schema) and they are resolved at node run time.
    Each source file is executed once, however many nodes reference it.
    """

    references: list[str] = []
    for node_id, overlay_node in overlay.get("nodes", {}).items():
        for entry in overlay_node.get("local_tools", []):
            reference = entry["tool_reference"]
            label = f"tool for node {node_id!r}"
            path_text, _, symbol = reference.rpartition(":")
            _validate_source_path(
                package_root, label, path_text
            )
            source_path = package_root / Path(
                *validate_relative_path(path_text).parts
            )
            references.append(f"{source_path}:{symbol}")
    try:
        load_local_tools(references)
    except ToolLoadError as error:
        raise ValueError(f"Overlay local tool is invalid: {error}") from error


def _validate_source_path(
    package_root: Path,
    label: str,
    path_text: str,
) -> None:
    resolved_root = package_root.resolve()
    try:
        relative_path = validate_relative_path(path_text)
    except ValueError as error:
        raise ValueError(
            f"Overlay {label} has an unsafe source path: {path_text}"
        ) from error
    candidate = package_root / Path(*relative_path.parts)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(resolved_root):
        raise ValueError(
            f"Overlay {label} leaves the policy package: {path_text}"
        )
    current = package_root
    has_symlink = False
    for part in relative_path.parts:
        current /= part
        if current.is_symlink():
            has_symlink = True
            break
    if has_symlink or not candidate.is_file():
        raise ValueError(
            f"Overlay {label} source does not exist as a "
            f"regular file: {candidate}"
        )


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """One deterministic validation failure."""

    code: str
    path: str
    message: str
    invalid_value: str | int | float | bool | None = None


class ValidationError(ValueError):
    """Raised when validation produces one or more structured issues."""

    def __init__(self, issues: list[ValidationIssue]) -> None:
        self.issues = tuple(issues)
        summary = "; ".join(f"{issue.code} at {issue.path}: {issue.message}" for issue in issues)
        super().__init__(summary)


class GraphValidationError(ValidationError):
    """Raised when a graph violates its schema or graph-aware contracts."""


class OverlayValidationError(ValidationError):
    """Raised when an overlay violates its schema or target graph."""


class HistoryValidationError(ValidationError):
    """Raised when node history violates its schema or execution identity."""


class HistoryGraphValidationError(ValueError):
    """Raised when loaded history conflicts with its policy graph."""


class NodeResultCategoryError(ValueError):
    """Raised when a result violates its graph node category."""


@dataclass(frozen=True, slots=True)
class Route:
    source: str
    target: str
    path: str


def load_json_object(path: Path) -> dict[str, Any]:
    """Load one UTF-8 JSON object without applying a domain schema."""

    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        issue = ValidationIssue(code="invalid_json", path="$", message=str(error))
        raise ValidationError([issue]) from error
    if not isinstance(value, dict):
        issue = ValidationIssue(
            code="schema_type",
            path="$",
            message="The document must be a JSON object.",
            invalid_value=_safe_invalid_value(value),
        )
        raise ValidationError([issue])
    return value


def validate_graph(graph: dict[str, Any], schema_path: Path | None = None) -> None:
    """Validate graph schema, references, topology, and provenance."""

    try:
        schema = _load_schema(schema_path or DEFAULT_GRAPH_SCHEMA)
    except ValidationError as error:
        raise GraphValidationError(list(error.issues)) from error
    schema_issues = _schema_issues(graph, schema)
    if schema_issues:
        raise GraphValidationError(schema_issues)
    graph_issues = _graph_issues(graph)
    if graph_issues:
        raise GraphValidationError(graph_issues)


def validate_history(
    history: dict[str, Any],
    execution_id: str,
    graph_id: str | None = None,
    graph_version: str | None = None,
    graph_hash: str | None = None,
    schema_path: Path | None = None,
) -> None:
    """Validate history schema, execution ID, and optional graph identity."""

    try:
        schema = _load_schema(schema_path or DEFAULT_HISTORY_SCHEMA)
    except ValidationError as error:
        raise HistoryValidationError(list(error.issues)) from error
    issues = _schema_issues(history, schema)
    if not issues:
        metadata = history["history_metadata"]
        actual_execution_id = metadata["execution_id"]
        if actual_execution_id != execution_id:
            issues.append(
                ValidationIssue(
                    code="history_execution_id_mismatch",
                    path="$.history_metadata.execution_id",
                    message=(
                        f"History execution ID {actual_execution_id!r} does not "
                        f"match {execution_id!r}."
                    ),
                    invalid_value=actual_execution_id,
                )
            )
        expected_graph = {
            "graph_id": graph_id,
            "graph_version": graph_version,
            "graph_hash": graph_hash,
        }
        for field_name, expected in expected_graph.items():
            if expected is not None and metadata[field_name] != expected:
                issues.append(
                    ValidationIssue(
                        code=f"history_{field_name}_mismatch",
                        path=f"$.history_metadata.{field_name}",
                        message=(
                            f"History {field_name.replace('_', ' ')} "
                            f"{metadata[field_name]!r} does not match {expected!r}."
                        ),
                        invalid_value=metadata[field_name],
                    )
                )
    if issues:
        raise HistoryValidationError(issues)


@lru_cache(maxsize=3)
def _history_part_validator(field: str) -> Draft202012Validator:
    """Select a bundled history subschema while retaining its root reference scope.

    For `entries` and `hook_entries`, the item schema is returned, so callers
    validate a single entry rather than the list.
    """
    root = _load_schema(DEFAULT_HISTORY_SCHEMA)
    schema = root["properties"][field]
    if field in ("entries", "hook_entries"):
        schema = schema["items"]
    return Draft202012Validator(root, format_checker=FormatChecker()).evolve(schema=schema)


def validate_history_update(history: dict[str, Any], field: str) -> None:
    """Validate a new entry or final summary in an already validated bundled history.

    For `entries` and `hook_entries`, only the newly appended last item is validated
    (reported at its indexed path, e.g. `$.hook_entries[2]`), not the whole list.
    """
    value = history[field]
    path = f"$.{field}"
    if field in ("entries", "hook_entries"):
        path += f"[{len(value) - 1}]"
        value = value[-1]
    issues = _validation_issues(_history_part_validator(field).iter_errors(value), path)
    if issues:
        raise HistoryValidationError(issues)


def validate_history_graph(history: dict[str, Any], graph: Any) -> None:
    """Check the graph facts needed to resume trusted scheduling state."""

    hook_attempts: dict[str, int] = {}
    completed_hooks: set[str] = set()

    for index, entry in enumerate(history.get("hook_entries", [])):
        hook_id = format_hook_id(entry["phase"], entry["node_id"])
        if hook_id in completed_hooks:
            raise HistoryGraphValidationError(
                f"Hook entry {index} follows a completed {hook_id!r} hook."
            )
        expected_class = graph.hook_class(entry["phase"], entry["node_id"])
        if expected_class is None:
            raise HistoryGraphValidationError(
                f"Hook entry {index} references unconfigured hook {hook_id!r}."
            )
        if entry["hook_class"] != expected_class:
            raise HistoryGraphValidationError(
                f"Hook entry {index} does not match the configured hook class."
            )
        expected_attempt = hook_attempts.get(hook_id, 0) + 1
        if entry["attempt"] != expected_attempt:
            raise HistoryGraphValidationError(
                f"Hook attempts for {hook_id!r} must be contiguous from 1."
            )
        hook_attempts[hook_id] = entry["attempt"]
        if entry["status"] == ExecutionStatus.completed:
            completed_hooks.add(hook_id)

    attempts: dict[str, int] = {}
    for index, entry in enumerate(history["entries"]):
        node_id = entry["node_id"]
        try:
            node = graph.node(node_id)
        except KeyError as error:
            raise HistoryGraphValidationError(
                f"History entry {index} references unknown node {node_id!r}."
            ) from error

        expected_attempt = attempts.get(node_id, 0) + 1
        if entry["category"] != node["category"]:
            raise HistoryGraphValidationError(
                f"History entry {index} has the wrong node category."
            )
        if entry["attempt"] != expected_attempt:
            raise HistoryGraphValidationError(
                f"History attempts for {node_id!r} must be contiguous from 1."
            )
        if entry["attempt"] > node["control"]["max_attempts"]:
            raise HistoryGraphValidationError(
                f"History attempts for {node_id!r} exceed max_attempts."
            )
        attempts[node_id] = entry["attempt"]

        if entry["status"] != ExecutionStatus.completed:
            continue
        result = entry["result"]
        if node["category"] == "decide":
            decision = result["decision"]
            if decision not in node["branches"]:
                raise HistoryGraphValidationError(
                    f"History entry {index} has an undeclared decision."
                )
            expected_next = node["branches"][decision]["next"]
        else:
            expected_next = node["next"]
        if entry["next_nodes"] != expected_next:
            raise HistoryGraphValidationError(
                f"History entry {index} next_nodes do not match the graph."
            )


def validate_node_result(
    result: "NodeResult",
    node: Mapping[str, Any],
) -> "NodeResult":
    """Validate a bounded result against one validated graph node."""

    category = node.get("category")
    if category == "observe":
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Observe results require at least one evidence reference."
            )
    elif category == "process":
        # ProcessResult has no `decision` field; nothing further to validate.
        pass
    elif category == "decide":
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Decide results require at least one evidence reference."
            )
        allowed_outcomes = node.get("branches", {})
        decision = getattr(result, "decision", None)
        if decision not in allowed_outcomes:
            declared = ", ".join(allowed_outcomes) or "<none>"
            raise NodeResultCategoryError(
                f"Decide decision must be one of: {declared}."
            )
    else:
        raise NodeResultCategoryError(
            f"Unsupported node category: {category!r}."
        )
    return result


def validate_overlay(
    overlay: dict[str, Any],
    graph: dict[str, Any],
    schema_path: Path | None = None,
) -> None:
    """Validate overlay schema and its target graph identity."""

    try:
        schema = _load_schema(schema_path or DEFAULT_OVERLAY_SCHEMA)
    except ValidationError as error:
        raise OverlayValidationError(list(error.issues)) from error
    schema_issues = _schema_issues(overlay, schema)
    if schema_issues:
        raise OverlayValidationError(schema_issues)
    metadata = graph["graph_metadata"]
    target = overlay["overlay_metadata"]["target_graph"]
    issues: list[ValidationIssue] = []
    if target["graph_id"] != metadata["graph_id"]:
        issues.append(
            ValidationIssue(
                code="overlay_graph_id_mismatch",
                path="$.overlay_metadata.target_graph.graph_id",
                message=(
                    f"Overlay graph ID {target['graph_id']!r} does not match "
                    f"runtime graph {metadata['graph_id']!r}."
                ),
                invalid_value=target["graph_id"],
            )
        )
    expected_hash = canonical_graph_hash(graph)
    if target["graph_hash"] != expected_hash:
        issues.append(
            ValidationIssue(
                code="overlay_graph_hash_mismatch",
                path="$.overlay_metadata.target_graph.graph_hash",
                message="Overlay graph hash does not match the canonical runtime graph hash.",
                invalid_value=target["graph_hash"],
            )
        )
    for node_id in overlay["nodes"]:
        if node_id not in graph["nodes"]:
            issues.append(
                ValidationIssue(
                    code="overlay_node_missing",
                    path=f"$.nodes.{node_id}",
                    message=f"Overlay node {node_id!r} does not exist in the runtime graph.",
                    invalid_value=node_id,
                )
            )
    for node_id, overlay_node in overlay["nodes"].items():
        for key in ("local_tools", "mcp_tools"):
            references = [entry["tool_reference"] for entry in overlay_node.get(key, [])]
            for reference in sorted({ref for ref in references if references.count(ref) > 1}):
                issues.append(
                    ValidationIssue(
                        code="overlay_tool_duplicate",
                        path=f"$.nodes.{node_id}.{key}",
                        message=f"Tool {reference!r} is listed more than once for node {node_id!r}.",
                        invalid_value=reference,
                    )
                )
    if issues:
        raise OverlayValidationError(
            sorted(issues, key=lambda issue: (issue.path, issue.code))
        )


def canonical_graph_hash(graph: dict[str, Any]) -> str:
    """Return the SHA-256 digest of canonical JSON graph content."""

    content = json.dumps(graph, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(content).hexdigest()}"


@lru_cache(maxsize=None)
def _load_schema(path: Path) -> dict[str, Any]:
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        issue = ValidationIssue(code="schema_unavailable", path="$", message=f"Cannot load schema {path}: {error}")
        raise ValidationError([issue]) from error
    if not isinstance(schema, dict):
        issue = ValidationIssue(code="schema_unavailable", path="$", message=f"Schema {path} is not a JSON object.")
        raise ValidationError([issue])
    return schema


def _schema_issues(instance: object, schema: dict[str, Any]) -> list[ValidationIssue]:
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    return _validation_issues(validator.iter_errors(instance))


def _validation_issues(errors: Iterator[JsonSchemaError], path: str = "$") -> list[ValidationIssue]:
    ordered_errors = sorted(
        errors,
        key=lambda error: (
            error.json_path,
            str(error.validator),
            error.message,
        ),
    )
    return [
        ValidationIssue(
            code=f"schema_{error.validator}",
            path=path + error.json_path[1:],
            message=error.message,
            invalid_value=_safe_invalid_value(error.instance),
        )
        for error in ordered_errors
    ]


def _safe_invalid_value(value: object) -> str | int | float | bool | None:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return None


def _graph_issues(graph: dict[str, Any]) -> list[ValidationIssue]:
    nodes: dict[str, dict[str, Any]] = graph["nodes"]
    entries: list[str] = graph["entry_nodes"]
    routes = list(_iter_routes(nodes))
    issues: list[ValidationIssue] = []
    issues.extend(_entry_issues(entries, nodes, routes))
    issues.extend(_route_issues(nodes, routes))
    issues.extend(_policy_reference_issues(graph))
    issues.extend(_segment_issues(graph))
    valid_routes = [route for route in routes if route.target in nodes]
    issues.extend(_topology_issues(entries, nodes, valid_routes))
    return sorted(issues, key=lambda issue: (issue.path, issue.code, issue.message))


def _iter_routes(nodes: dict[str, dict[str, Any]]) -> Iterator[Route]:
    for node_id, node in nodes.items():
        if node["category"] in {"observe", "process"}:
            for index, target in enumerate(node["next"]):
                yield Route(source=node_id, target=target, path=f"$.nodes.{node_id}.next[{index}]")
        else:
            for branch_id, branch in node["branches"].items():
                for index, target in enumerate(branch["next"]):
                    yield Route(source=node_id, target=target, path=f"$.nodes.{node_id}.branches.{branch_id}.next[{index}]")


def _entry_issues(entries: list[str], nodes: dict[str, dict[str, Any]], routes: list[Route]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    incoming_targets = {route.target for route in routes}
    for index, entry in enumerate(entries):
        if entry not in nodes:
            issues.append(ValidationIssue(code="entry_node_missing", path=f"$.entry_nodes[{index}]", message=f"Entry node {entry!r} does not exist.", invalid_value=entry))
        elif entry in incoming_targets:
            issues.append(ValidationIssue(code="entry_node_has_incoming_route", path=f"$.entry_nodes[{index}]", message=f"Entry node {entry!r} must not have an incoming route.", invalid_value=entry))
    return issues


def _route_issues(nodes: dict[str, dict[str, Any]], routes: list[Route]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for node_id, node in nodes.items():
        if node["category"] in {"observe", "process"} and len(node["next"]) > 1:
            issues.append(ValidationIssue(code="fan_out_unsupported", path=f"$.nodes.{node_id}.next", message="A successful route may select at most one next node."))
        if node["category"] == "decide":
            for branch_id, branch in node["branches"].items():
                if len(branch["next"]) > 1:
                    path = f"$.nodes.{node_id}.branches.{branch_id}.next"
                    issues.append(ValidationIssue(code="fan_out_unsupported", path=path, message="A successful branch may select at most one next node."))
    for route in routes:
        if route.target not in nodes:
            issues.append(ValidationIssue(code="route_target_missing", path=route.path, message=f"Route target {route.target!r} does not exist.", invalid_value=route.target))
    return issues


def _policy_reference_issues(graph: dict[str, Any]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    source_ids = set(graph["policy_sources"])
    for node_id, node in graph["nodes"].items():
        for index, policy_ref in enumerate(node["policy_refs"]):
            source_id = policy_ref["source_id"]
            if source_id not in source_ids:
                path = f"$.nodes.{node_id}.policy_refs[{index}].source_id"
                issues.append(ValidationIssue(code="policy_source_missing", path=path, message=f"Policy source {source_id!r} is not declared.", invalid_value=source_id))
    return issues


def _segment_issues(graph: dict[str, Any]) -> list[ValidationIssue]:
    segments = graph.get("segments")
    if segments is None:
        return []
    issues: list[ValidationIssue] = []
    nodes = set(graph["nodes"])
    seen_segment_ids: dict[str, int] = {}
    assignments: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for segment_index, segment in enumerate(segments):
        segment_id = segment["segment_id"]
        if segment_id in seen_segment_ids:
            path = f"$.segments[{segment_index}].segment_id"
            issues.append(ValidationIssue(code="segment_id_duplicate", path=path, message=f"Segment ID {segment_id!r} is duplicated.", invalid_value=segment_id))
        else:
            seen_segment_ids[segment_id] = segment_index
        for node_index, node_id in enumerate(segment["node_ids"]):
            path = f"$.segments[{segment_index}].node_ids[{node_index}]"
            if node_id not in nodes:
                issues.append(ValidationIssue(code="segment_node_missing", path=path, message=f"Segment node {node_id!r} does not exist.", invalid_value=node_id))
            else:
                assignments[node_id].append(path)
    for node_id, paths in assignments.items():
        if not paths:
            issues.append(ValidationIssue(code="segment_assignment_missing", path=f"$.nodes.{node_id}", message=f"Node {node_id!r} does not belong to a segment."))
        elif len(paths) > 1:
            issues.append(ValidationIssue(code="segment_assignment_duplicate", path=paths[1], message=f"Node {node_id!r} belongs to more than one segment.", invalid_value=node_id))
    return issues


def _topology_issues(entries: list[str], nodes: dict[str, dict[str, Any]], routes: list[Route]) -> list[ValidationIssue]:
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in nodes}
    for route in routes:
        adjacency[route.source].add(route.target)
    valid_entries = [entry for entry in entries if entry in nodes]
    reachable = _reachable_nodes(valid_entries, adjacency)
    issues = [
        ValidationIssue(code="unreachable_node", path=f"$.nodes.{node_id}", message=f"Node {node_id!r} is not reachable from an entry node.")
        for node_id in sorted(set(nodes) - reachable)
    ]
    entry_sources: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for entry in valid_entries:
        for node_id in _reachable_nodes([entry], adjacency):
            entry_sources[node_id].append(entry)
    for node_id, sources in entry_sources.items():
        if len(sources) > 1:
            issues.append(ValidationIssue(code="cross_entry_convergence_unsupported", path=f"$.nodes.{node_id}", message=f"Node {node_id!r} is reachable from multiple entry nodes: {', '.join(sorted(sources))}."))
    cycle_nodes = _cycle_nodes(adjacency)
    if cycle_nodes:
        joined = ", ".join(sorted(cycle_nodes))
        issues.append(ValidationIssue(code="cycle_detected", path="$.nodes", message=f"The graph contains a cycle involving: {joined}."))
    return issues


def _reachable_nodes(entries: list[str], adjacency: dict[str, set[str]]) -> set[str]:
    reachable: set[str] = set()
    pending = list(reversed(entries))
    while pending:
        node_id = pending.pop()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        pending.extend(sorted(adjacency[node_id], reverse=True))
    return reachable


def _cycle_nodes(adjacency: dict[str, set[str]]) -> set[str]:
    indegree = {node_id: 0 for node_id in adjacency}
    for targets in adjacency.values():
        for target in targets:
            indegree[target] += 1
    pending = sorted(node_id for node_id, degree in indegree.items() if degree == 0)
    visited: set[str] = set()
    while pending:
        node_id = pending.pop(0)
        visited.add(node_id)
        for target in sorted(adjacency[node_id]):
            indegree[target] -= 1
            if indegree[target] == 0:
                pending.append(target)
                pending.sort()
    return set(adjacency) - visited
