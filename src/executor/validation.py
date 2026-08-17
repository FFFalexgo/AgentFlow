"""JSON Schema and graph-aware validation."""

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Iterator, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError

if TYPE_CHECKING:
    from executor.node import NodeResult

PROJECT_ROOT = Path(__file__).resolve().parents[2]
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
    path = PurePosixPath(path_text)
    if (
        path.is_absolute()
        or ".." in path.parts
        or path.as_posix() != path_text
        or not path.parts
    ):
        raise ValueError(f"Unsafe relative path: {path_text!r}")
    return path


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


def validate_hook_sources(
    package_root: Path,
    overlay: dict[str, Any],
) -> None:
    resolved_root = package_root.resolve()
    for node_id, reference in overlay.get("hooks", {}).items():
        path_text = reference.rpartition(":")[0]
        try:
            relative_path = validate_relative_path(path_text)
        except ValueError as error:
            raise ValueError(
                f"Overlay hook {node_id!r} has an unsafe source path: "
                f"{path_text}"
            ) from error
        candidate = package_root / Path(*relative_path.parts)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(resolved_root):
            raise ValueError(
                f"Overlay hook {node_id!r} leaves the policy package: "
                f"{path_text}"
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
                f"Overlay hook {node_id!r} source does not exist as a "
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


class NodeResultSchemaError(ValueError):
    """Raised when a result violates its per-node output schema."""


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
        for field, expected in expected_graph.items():
            if expected is not None and metadata[field] != expected:
                issues.append(
                    ValidationIssue(
                        code=f"history_{field}_mismatch",
                        path=f"$.history_metadata.{field}",
                        message=(
                            f"History {field.replace('_', ' ')} "
                            f"{metadata[field]!r} does not match {expected!r}."
                        ),
                        invalid_value=metadata[field],
                    )
                )
    if issues:
        raise HistoryValidationError(issues)


def validate_history_graph(history: dict[str, Any], graph: Any) -> None:
    """Check the graph facts needed to resume trusted scheduling state."""

    hook_attempts: dict[str, int] = {}
    completed_hooks: set[str] = set()
    configured_hooks = graph.hook_classes
    for index, entry in enumerate(history.get("hook_entries", [])):
        node_id = entry["node_id"]
        if node_id in completed_hooks:
            raise HistoryGraphValidationError(
                f"Hook entry {index} follows a completed {node_id!r} hook."
            )
        expected_class = configured_hooks.get(node_id)
        if expected_class is None:
            raise HistoryGraphValidationError(
                f"Hook entry {index} references unconfigured hook {node_id!r}."
            )
        if entry["hook_class"] != expected_class:
            raise HistoryGraphValidationError(
                f"Hook entry {index} does not match the configured hook class."
            )
        expected_attempt = hook_attempts.get(node_id, 0) + 1
        if entry["attempt"] != expected_attempt:
            raise HistoryGraphValidationError(
                f"Hook attempts for {node_id!r} must be contiguous from 1."
            )
        hook_attempts[node_id] = entry["attempt"]
        if entry["status"] == "completed":
            completed_hooks.add(node_id)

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

        if entry["status"] != "completed":
            continue
        result = entry["result"]
        if node["category"] == "decide":
            outcome = result["outcome"]
            if outcome not in node["branches"]:
                raise HistoryGraphValidationError(
                    f"History entry {index} has an undeclared outcome."
                )
            expected_next = node["branches"][outcome]["next"]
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
        if result.outcome is not None:
            raise NodeResultCategoryError(
                "Observe results must not include an outcome."
            )
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Observe results require at least one evidence reference."
            )
    elif category == "process":
        if result.outcome is not None:
            raise NodeResultCategoryError(
                "Process results must not include an outcome."
            )
    elif category == "decide":
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Decide results require at least one evidence reference."
            )
        allowed_outcomes = node.get("branches", {})
        if result.outcome not in allowed_outcomes:
            declared = ", ".join(allowed_outcomes) or "<none>"
            raise NodeResultCategoryError(
                f"Decide outcome must be one of: {declared}."
            )
    else:
        raise NodeResultCategoryError(
            f"Unsupported node category: {category!r}."
        )
    return result


def validate_node_output_schema(
    result: "NodeResult",
    output_schema: Mapping[str, Any] | None,
) -> "NodeResult":
    """Validate a node result against its optional overlay JSON Schema."""

    if output_schema is None:
        return result
    errors = sorted(
        Draft202012Validator(output_schema).iter_errors(
            result.model_dump(exclude_none=True)
        ),
        key=lambda error: (error.json_path, error.message),
    )
    if errors:
        details = "; ".join(
            f"{error.json_path}: {error.message}" for error in errors
        )
        raise NodeResultSchemaError(details)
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
        output_schema = overlay["nodes"][node_id].get("output_schema")
        if output_schema is not None:
            try:
                Draft202012Validator.check_schema(output_schema)
            except SchemaError as error:
                issues.append(
                    ValidationIssue(
                        code="overlay_output_schema_invalid",
                        path=f"$.nodes.{node_id}.output_schema",
                        message=str(error),
                    )
                )
            else:
                issues.extend(
                    _node_output_contract_issues(
                        node_id,
                        output_schema,
                        graph["nodes"].get(node_id),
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


def _node_output_contract_issues(
    node_id: str,
    output_schema: dict[str, Any],
    node: dict[str, Any] | None,
) -> list[ValidationIssue]:
    """Check the P2G output contract against the fixed NodeResult envelope."""

    if node is None:
        return []
    path = f"$.nodes.{node_id}.output_schema"
    properties = output_schema.get("properties", {})
    required = set(output_schema.get("required", []))
    expected_required = {
        "summary",
        "evidence_refs",
        "reason_codes",
        "state_updates",
    }
    issues: list[ValidationIssue] = []
    if output_schema.get("type") != "object":
        issues.append(
            ValidationIssue(
                "overlay_output_contract",
                path,
                "Output schema type must be object.",
            )
        )
    if output_schema.get("additionalProperties") is not False:
        issues.append(
            ValidationIssue(
                "overlay_output_contract",
                path,
                "Output schema must close the NodeResult envelope with "
                "additionalProperties: false.",
            )
        )
    if not expected_required.issubset(required):
        missing = ", ".join(sorted(expected_required - required))
        issues.append(
            ValidationIssue(
                "overlay_output_contract",
                path,
                f"Output schema must require: {missing}.",
            )
        )
    if not expected_required.issubset(properties):
        missing = ", ".join(sorted(expected_required - set(properties)))
        issues.append(
            ValidationIssue(
                "overlay_output_contract",
                path,
                f"Output schema must define: {missing}.",
            )
        )

    outcome = properties.get("outcome")
    if node["category"] == "decide":
        if "outcome" not in required or not isinstance(outcome, dict):
            issues.append(
                ValidationIssue(
                    "overlay_output_contract",
                    path,
                    "Decide output schema must define and require outcome.",
                )
            )
        elif set(outcome.get("enum", [])) != set(node["branches"]):
            issues.append(
                ValidationIssue(
                    "overlay_output_contract",
                    path,
                    "Decide outcome enum must equal the graph branch keys.",
                )
            )
    elif outcome is not None or "outcome" in required:
        issues.append(
            ValidationIssue(
                "overlay_output_contract",
                path,
                "Observe and Process output schemas must forbid outcome.",
            )
        )
    return issues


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
    errors = sorted(
        validator.iter_errors(instance),
        key=lambda error: (
            error.json_path,
            str(error.validator),
            error.message,
        ),
    )
    return [
        ValidationIssue(
            code=f"schema_{error.validator}",
            path=error.json_path,
            message=error.message,
            invalid_value=_safe_invalid_value(error.instance),
        )
        for error in errors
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
    incoming_sources: dict[str, set[str]] = {node_id: set() for node_id in nodes}
    for route in routes:
        if route.target in nodes:
            incoming_sources[route.target].add(route.source)
    for node_id, sources in incoming_sources.items():
        if len(sources) > 1:
            issues.append(ValidationIssue(code="fan_in_unsupported", path=f"$.nodes.{node_id}", message=f"Node {node_id!r} has incoming routes from multiple nodes: {', '.join(sorted(sources))}."))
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
