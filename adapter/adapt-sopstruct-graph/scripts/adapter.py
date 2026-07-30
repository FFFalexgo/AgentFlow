"""Prepare and compile source-grounded SOPStruct adaptation plans."""

import argparse
import hashlib
import json
import re
import shutil
import sys
import unicodedata
from collections import Counter, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


SKILL_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SKILL_ROOT.parent.parent
PLAN_SCHEMA_PATH = SKILL_ROOT / "references" / "adaptation-plan.schema.json"
GRAPH_SCHEMA_PATH = REPO_ROOT / "schema" / "graph.schema.json"
OVERLAY_SCHEMA_PATH = REPO_ROOT / "schema" / "overlay.schema.json"
DEFAULT_OUTPUT_DIR = SKILL_ROOT.parent / "adapted-input"


class AdapterError(Exception):
    """Raised when adapter input or output cannot be handled safely."""


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise AdapterError(f"Cannot read text file {path}: {exc}") from exc


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise AdapterError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise AdapterError(f"Expected a JSON object in {path}")
    return value


def write_json(path: Path, value: dict[str, Any], *, force: bool) -> None:
    if path.exists() and not force:
        raise AdapterError(f"Refusing to overwrite existing file without --force: {path}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise AdapterError(f"Cannot write JSON file {path}: {exc}") from exc


def sha256_bytes(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}"


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize current-schema JSON using its RFC 8785-compatible subset."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def normalize_identifier(value: str, *, fallback: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    identifier = re.sub(r"[^a-z0-9]+", "_", ascii_value).strip("_")
    if not identifier:
        identifier = fallback
    if not identifier[0].isalpha():
        identifier = f"{fallback}_{identifier}"
    return identifier


def legacy_diagnostics(legacy: dict[str, Any]) -> list[dict[str, str]]:
    diagnostics: list[dict[str, str]] = []
    nodes = legacy.get("structured_sop")
    edges = legacy.get("edges")
    segments = legacy.get("segments")

    if not isinstance(nodes, dict) or not nodes:
        return [
            {
                "severity": "error",
                "code": "legacy_nodes_missing",
                "message": "structured_sop must be a non-empty object",
            }
        ]
    if not isinstance(edges, list):
        diagnostics.append(
            {
                "severity": "error",
                "code": "legacy_edges_missing",
                "message": "edges must be an array",
            }
        )
        edges = []

    node_ids = set(nodes)
    explicit_edges: set[tuple[str, str]] = set()
    for index, edge in enumerate(edges):
        if not isinstance(edge, dict):
            diagnostics.append(
                {
                    "severity": "error",
                    "code": "legacy_edge_invalid",
                    "message": f"edges[{index}] is not an object",
                }
            )
            continue
        source = edge.get("from")
        target = edge.get("to")
        if source not in node_ids or target not in node_ids:
            diagnostics.append(
                {
                    "severity": "error",
                    "code": "legacy_edge_endpoint_missing",
                    "message": f"Edge {source!r} -> {target!r} references an unknown node",
                }
            )
        if isinstance(source, str) and isinstance(target, str):
            explicit_edges.add((source, target))

    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            diagnostics.append(
                {
                    "severity": "error",
                    "code": "legacy_node_invalid",
                    "message": f"Node {node_id!r} is not an object",
                }
            )
            continue
        if node.get("name") != node_id:
            diagnostics.append(
                {
                    "severity": "warning",
                    "code": "legacy_node_name_mismatch",
                    "message": f"Node key {node_id!r} does not match its name field",
                }
            )
        dependencies = node.get("dependencies", [])
        if not isinstance(dependencies, list):
            diagnostics.append(
                {
                    "severity": "error",
                    "code": "legacy_dependencies_invalid",
                    "message": f"Node {node_id!r} dependencies must be an array",
                }
            )
            continue
        for dependency in dependencies:
            if dependency not in node_ids:
                diagnostics.append(
                    {
                        "severity": "error",
                        "code": "legacy_dependency_missing",
                        "message": f"Node {node_id!r} depends on unknown node {dependency!r}",
                    }
                )
            elif (dependency, node_id) not in explicit_edges:
                diagnostics.append(
                    {
                        "severity": "warning",
                        "code": "legacy_dependency_edge_missing",
                        "message": f"Dependency {dependency!r} -> {node_id!r} has no explicit edge",
                    }
                )

    if isinstance(segments, list):
        memberships: Counter[str] = Counter()
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            for node_id in segment.get("subtask_names", []):
                memberships[node_id] += 1
                if node_id not in node_ids:
                    diagnostics.append(
                        {
                            "severity": "error",
                            "code": "legacy_segment_node_missing",
                            "message": f"Segment references unknown node {node_id!r}",
                        }
                    )
        for node_id in sorted(node_ids):
            if memberships[node_id] == 0:
                diagnostics.append(
                    {
                        "severity": "warning",
                        "code": "legacy_node_without_segment",
                        "message": f"Node {node_id!r} is not assigned to a segment",
                    }
                )
            elif memberships[node_id] > 1:
                diagnostics.append(
                    {
                        "severity": "warning",
                        "code": "legacy_node_multiple_segments",
                        "message": f"Node {node_id!r} appears in multiple segments",
                    }
                )
    return diagnostics


def legacy_segment_catalog(legacy: dict[str, Any]) -> list[dict[str, Any]]:
    """Create stable segment IDs without interpreting policy text."""
    catalog: list[dict[str, Any]] = []
    used_ids: Counter[str] = Counter()
    for index, segment in enumerate(legacy.get("segments", []), start=1):
        if not isinstance(segment, dict):
            continue
        raw_id = str(segment.get("segment_id", index))
        base_id = normalize_identifier(f"segment_{raw_id}", fallback="segment")
        used_ids[base_id] += 1
        segment_id = base_id
        if used_ids[base_id] > 1:
            segment_id = f"{base_id}_{used_ids[base_id]}"
        catalog.append(
            {
                "segment_id": segment_id,
                "title": segment.get("title") or f"Segment {raw_id}",
                "source_node_ids": segment.get("subtask_names", []),
                "source_segment": segment,
            }
        )
    return catalog


def prepare_context(policy_path: Path, legacy_path: Path) -> dict[str, Any]:
    policy_text = read_text(policy_path)
    legacy = read_json(legacy_path)
    categories = Counter(
        node.get("category", "<missing>")
        for node in legacy.get("structured_sop", {}).values()
        if isinstance(node, dict)
    )

    return {
        "context_version": "2.0.0",
        "inputs": {
            "policy_path": str(policy_path.resolve()),
            "legacy_path": str(legacy_path.resolve()),
        },
        "policy": {
            "text": policy_text,
        },
        "segment_catalog": legacy_segment_catalog(legacy),
        "legacy_summary": {
            "node_count": len(legacy.get("structured_sop", {})),
            "edge_count": len(legacy.get("edges", [])),
            "categories": dict(sorted(categories.items())),
        },
        "diagnostics": legacy_diagnostics(legacy),
        "legacy": legacy,
    }


def schema_errors(instance: Any, schema: dict[str, Any], *, formats: bool = False) -> list[str]:
    checker = FormatChecker() if formats else None
    validator = Draft202012Validator(schema, format_checker=checker)
    errors: list[str] = []
    for error in sorted(
        validator.iter_errors(instance),
        key=lambda item: tuple(str(part) for part in item.absolute_path),
    ):
        path = ".".join(str(part) for part in error.absolute_path) or "<root>"
        errors.append(f"{path}: {error.message}")
    return errors


def build_segments(context: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Map legacy SOPStruct segments to adapted node IDs."""
    return [
        {
            "segment_id": segment["segment_id"],
            "title": segment["title"],
            "node_ids": [
                node_id
                for node_id, node in plan["nodes"].items()
                if node["segment_id"] == segment["segment_id"]
            ],
        }
        for segment in context.get("segment_catalog", [])
    ]


def build_graph(
    context: dict[str, Any],
    plan: dict[str, Any],
    *,
    model: str,
    reasoning_effort: str,
    generated_at: str,
) -> dict[str, Any]:
    metadata = plan["adapter_metadata"]
    policy_source = metadata["policy_source"]
    source_id = policy_source["source_id"]
    default_control = metadata["default_control"]
    nodes: dict[str, Any] = {}

    for node_id, adapted in plan["nodes"].items():
        node = {
            "title": adapted["title"],
            "category": adapted["category"],
            "prompt": adapted["prompt"],
            "result_requirement": adapted["result_requirement"],
            "policy_refs": [
                {
                    "source_id": source_id,
                    "segment_id": segment_id,
                }
                for segment_id in adapted["policy_segment_ids"]
            ],
            "knowledge_refs": adapted["knowledge_refs"],
            "skills": adapted["skills"],
            "control": adapted.get("control", default_control),
        }
        node.update(adapted["routing"])
        nodes[node_id] = node

    return {
        "graph_metadata": {
            "graph_id": metadata["graph_id"],
            "graph_version": metadata["graph_version"],
            "schema_version": "2.0.0",
            "policy_id": metadata["policy_id"],
            "generated_at": generated_at,
            "lifecycle_status": "generated",
            "generator": {
                "model": model,
                "reasoning_effort": reasoning_effort,
            },
        },
        "policy_sources": {
            source_id: {
                "title": policy_source["title"],
                "version": policy_source["version"],
                "uri": "policy.md",
            }
        },
        "segments": build_segments(context, plan),
        "entry_nodes": plan["entry_nodes"],
        "nodes": nodes,
    }


def build_overlay(
    context: dict[str, Any],
    plan: dict[str, Any],
    graph: dict[str, Any],
    *,
    overlay_id: str,
    overlay_version: str,
) -> dict[str, Any]:
    """Copy legacy human-authored static prompts into a graph-bound overlay."""
    legacy_nodes = context.get("legacy", {}).get("structured_sop", {})
    overlay_nodes: dict[str, Any] = {}

    for target_node_id, adapted in plan["nodes"].items():
        guidance: list[str] = []
        for source_node_id in adapted["source_node_ids"]:
            source_node = legacy_nodes.get(source_node_id, {})
            static_prompt = source_node.get("static_prompt")
            if isinstance(static_prompt, str) and static_prompt and static_prompt not in guidance:
                guidance.append(static_prompt)
        if guidance:
            overlay_nodes[target_node_id] = {"guidance": "\n\n".join(guidance)}

    return {
        "overlay_metadata": {
            "overlay_id": overlay_id,
            "version": overlay_version,
            "target_graph": {
                "graph_id": graph["graph_metadata"]["graph_id"],
                "graph_hash": sha256_bytes(canonical_json_bytes(graph)),
            },
        },
        "nodes": overlay_nodes,
    }


def render_memory_template(plan: dict[str, Any], graph: dict[str, Any]) -> str:
    """Render an empty policy-specific runtime memory template."""
    lines = [
        "# Runtime Memory",
        "",
        "## Metadata",
        "",
        "- Memory format: 1.0.0",
        "- Execution ID: `<execution_id>`",
        f"- Graph ID: `{graph['graph_metadata']['graph_id']}`",
        "",
        "## Predefined variables",
        "",
    ]
    for variable in plan["memory_variables"]:
        value_label = "Value" if variable["scope"].casefold() == "execution" else "Values"
        lines.extend(
            [
                f"### `{variable['name']}`",
                "",
                f"Definition: {variable['definition']}",
                "",
                f"Scope: {variable['scope']}",
                "",
                f"{value_label}:",
                "",
                "_None recorded._",
                "",
            ]
        )
    lines.extend(["## Agent working memory", ""])
    return "\n".join(lines)


def adjacency(graph: dict[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for node_id, node in graph.get("nodes", {}).items():
        targets: set[str] = set()
        if "next" in node:
            targets.update(node["next"])
        for branch in node.get("branches", {}).values():
            targets.update(branch["next"])
        result[node_id] = targets
    return result


def graph_aware_errors(
    context: dict[str, Any],
    plan: dict[str, Any],
    graph: dict[str, Any],
) -> list[str]:
    errors: list[str] = []
    legacy_nodes = set(context.get("legacy", {}).get("structured_sop", {}))
    target_nodes = set(graph.get("nodes", {}))
    segment_catalog = context.get("segment_catalog", [])
    valid_segment_ids = {segment["segment_id"] for segment in segment_catalog}
    source_segments: dict[str, set[str]] = {}
    for segment in segment_catalog:
        for source_node_id in segment["source_node_ids"]:
            source_segments.setdefault(source_node_id, set()).add(segment["segment_id"])

    mapped_sources: set[str] = set()
    unknown_mappings: set[str] = set()
    for node_id, node in plan.get("nodes", {}).items():
        assigned_segment = node.get("segment_id")
        if assigned_segment not in valid_segment_ids:
            errors.append(
                f"Node {node_id!r} uses unknown segment ID {assigned_segment!r}"
            )
        policy_segments = set(node.get("policy_segment_ids", []))
        unknown_policy_segments = sorted(policy_segments - valid_segment_ids)
        if unknown_policy_segments:
            errors.append(
                f"Node {node_id!r} uses unknown policy segment IDs: "
                f"{unknown_policy_segments}"
            )
        if assigned_segment not in policy_segments:
            errors.append(
                f"Node {node_id!r} does not include its origin segment "
                f"{assigned_segment!r} in policy_segment_ids"
            )
        mapped_segments: set[str] = set()
        for source_node_id in node.get("source_node_ids", []):
            mapped_sources.add(source_node_id)
            if source_node_id not in legacy_nodes:
                unknown_mappings.add(source_node_id)
            mapped_segments.update(source_segments.get(source_node_id, set()))
        if len(mapped_segments) > 1:
            errors.append(
                f"Node {node_id!r} maps source nodes from multiple segments: "
                f"{sorted(mapped_segments)}"
            )
        elif mapped_segments and assigned_segment not in mapped_segments:
            errors.append(
                f"Node {node_id!r} is assigned to segment {assigned_segment!r} "
                f"but its mapped source belongs to {next(iter(mapped_segments))!r}"
            )
        elif not mapped_segments:
            errors.append(
                f"Node {node_id!r} has no mapped source node in the segment catalog"
            )

    removed_ids = [item.get("node_id") for item in plan.get("removed_nodes", [])]
    removed_set = {node_id for node_id in removed_ids if isinstance(node_id, str)}
    duplicate_removed = sorted(
        node_id for node_id, count in Counter(removed_ids).items() if count > 1
    )
    if duplicate_removed:
        errors.append(f"Legacy nodes are removed more than once: {duplicate_removed}")
    overlap = sorted(mapped_sources & removed_set)
    if overlap:
        errors.append(f"Legacy nodes cannot be both mapped and removed: {overlap}")
    missing_coverage = sorted(legacy_nodes - mapped_sources - removed_set)
    if missing_coverage:
        errors.append(f"Legacy nodes are not accounted for: {missing_coverage}")
    unknown_removed = sorted(removed_set - legacy_nodes)
    if unknown_removed:
        errors.append(f"Removed nodes do not exist in the legacy graph: {unknown_removed}")
    if unknown_mappings:
        errors.append(f"Mapped source nodes do not exist in the legacy graph: {sorted(unknown_mappings)}")

    for correction in plan.get("source_corrections", []):
        node_id = correction.get("legacy_node_id")
        segment_id = correction.get("segment_id")
        if node_id not in legacy_nodes:
            errors.append(f"Source correction references unknown legacy node {node_id!r}")
        if segment_id not in valid_segment_ids:
            errors.append(f"Source correction uses unknown segment ID {segment_id!r}")

    variable_names = [variable["name"] for variable in plan.get("memory_variables", [])]
    duplicate_variables = sorted(
        name for name, count in Counter(variable_names).items() if count > 1
    )
    if duplicate_variables:
        errors.append(f"Predefined memory variable names are duplicated: {duplicate_variables}")
    for variable in plan.get("memory_variables", []):
        for segment_id in variable.get("segment_ids", []):
            if segment_id not in valid_segment_ids:
                errors.append(
                    f"Memory variable {variable['name']!r} uses unknown segment ID "
                    f"{segment_id!r}"
                )

    entries = graph.get("entry_nodes", [])
    unknown_entries = sorted(set(entries) - target_nodes)
    if unknown_entries:
        errors.append(f"Entry nodes do not exist: {unknown_entries}")

    segment_ids = [segment["segment_id"] for segment in graph.get("segments", [])]
    duplicate_segment_ids = sorted(
        segment_id
        for segment_id, count in Counter(segment_ids).items()
        if count > 1
    )
    if duplicate_segment_ids:
        errors.append(f"Segment IDs are duplicated: {duplicate_segment_ids}")

    segment_memberships: Counter[str] = Counter()
    for segment in graph.get("segments", []):
        segment_memberships.update(segment["node_ids"])
    unknown_segment_nodes = sorted(set(segment_memberships) - target_nodes)
    if unknown_segment_nodes:
        errors.append(f"Segments reference unknown nodes: {unknown_segment_nodes}")
    unassigned_nodes = sorted(target_nodes - set(segment_memberships))
    if unassigned_nodes:
        errors.append(f"Target nodes are not assigned to a segment: {unassigned_nodes}")
    multiple_segments = sorted(
        node_id
        for node_id, count in segment_memberships.items()
        if count > 1 and node_id in target_nodes
    )
    if multiple_segments:
        errors.append(f"Target nodes belong to multiple segments: {multiple_segments}")

    edges = adjacency(graph)
    unknown_targets = sorted(
        {target for targets in edges.values() for target in targets if target not in target_nodes}
    )
    if unknown_targets:
        errors.append(f"Route targets do not exist: {unknown_targets}")

    reachable: set[str] = set()
    queue: deque[str] = deque(node_id for node_id in entries if node_id in target_nodes)
    while queue:
        node_id = queue.popleft()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        queue.extend(edges.get(node_id, set()) - reachable)
    unreachable = sorted(target_nodes - reachable)
    if unreachable:
        errors.append(f"Target nodes are unreachable from entry nodes: {unreachable}")

    indegree = {node_id: 0 for node_id in target_nodes}
    for targets in edges.values():
        for target in targets:
            if target in indegree:
                indegree[target] += 1
    zero_indegree = deque(node_id for node_id, degree in indegree.items() if degree == 0)
    visited = 0
    while zero_indegree:
        node_id = zero_indegree.popleft()
        visited += 1
        for target in edges.get(node_id, set()):
            if target not in indegree:
                continue
            indegree[target] -= 1
            if indegree[target] == 0:
                zero_indegree.append(target)
    if visited != len(target_nodes):
        errors.append("Target graph contains a cycle")

    return errors


def conversion_report(
    context: dict[str, Any],
    plan: dict[str, Any] | None,
    *,
    status: str,
    errors: list[str],
) -> dict[str, Any]:
    mappings = []
    if plan:
        mappings = [
            {
                "target_node_id": node_id,
                "legacy_node_ids": node["source_node_ids"],
            }
            for node_id, node in plan.get("nodes", {}).items()
        ]
    return {
        "status": status,
        "inputs": context.get("inputs", {}),
        "legacy_summary": context.get("legacy_summary", {}),
        "preparation_diagnostics": context.get("diagnostics", []),
        "node_mappings": mappings,
        "memory_variables": plan.get("memory_variables", []) if plan else [],
        "removed_nodes": plan.get("removed_nodes", []) if plan else [],
        "source_corrections": plan.get("source_corrections", []) if plan else [],
        "topology_notes": plan.get("topology_notes", []) if plan else [],
        "warnings": plan.get("warnings", []) if plan else [],
        "validation_errors": errors,
    }


def ensure_distinct_outputs(
    context: dict[str, Any],
    *,
    context_path: Path,
    plan_path: Path,
    output_dir: Path,
    report_output: Path,
) -> None:
    protected = {
        Path(context["inputs"]["policy_path"]).resolve(),
        Path(context["inputs"]["legacy_path"]).resolve(),
        context_path.resolve(),
        plan_path.resolve(),
    }
    outputs = (
        output_dir / "policy.md",
        output_dir / "graph.json",
        output_dir / "overlay.json",
        output_dir / "memory.md",
        report_output,
    )
    for output in outputs:
        if output.resolve() in protected:
            raise AdapterError(f"Output path would overwrite an input: {output}")
    if len({output.resolve() for output in outputs}) != len(outputs):
        raise AdapterError("Execution-input and report outputs must be different files")
    if report_output.parent.resolve() == output_dir.resolve():
        raise AdapterError("The conversion report must be outside the execution-input folder")


def prepare_command(args: argparse.Namespace) -> int:
    policy_path = Path(args.policy)
    legacy_path = Path(args.legacy)
    output_path = Path(args.output)
    if output_path.resolve() in {policy_path.resolve(), legacy_path.resolve()}:
        raise AdapterError("Prepared context output must not overwrite an input")
    context = prepare_context(policy_path, legacy_path)
    write_json(output_path, context, force=args.force)
    error_count = sum(
        diagnostic["severity"] == "error" for diagnostic in context["diagnostics"]
    )
    print(
        f"Prepared {output_path} with {context['legacy_summary']['node_count']} legacy nodes "
        f"and {error_count} error diagnostics"
    )
    return 1 if error_count else 0


def compile_command(args: argparse.Namespace) -> int:
    context_path = Path(args.context)
    plan_path = Path(args.plan)
    output_dir = Path(args.output_dir)
    report_output = Path(args.report_output)
    context = read_json(context_path)
    plan = read_json(plan_path)
    ensure_distinct_outputs(
        context,
        context_path=context_path,
        plan_path=plan_path,
        output_dir=output_dir,
        report_output=report_output,
    )
    bundle_paths = (
        output_dir / "policy.md",
        output_dir / "graph.json",
        output_dir / "overlay.json",
        output_dir / "memory.md",
    )
    if output_dir.exists():
        allowed_names = {path.name for path in bundle_paths}
        unexpected = sorted(
            str(path)
            for path in output_dir.iterdir()
            if path.name not in allowed_names
        )
        if unexpected:
            raise AdapterError(
                "Execution-input folder contains unsupported files: "
                + ", ".join(unexpected)
            )
    if not args.force:
        existing_outputs = [
            str(path)
            for path in (*bundle_paths, report_output)
            if path.exists()
        ]
        if existing_outputs:
            raise AdapterError(
                "Refusing to overwrite existing outputs without --force: "
                + ", ".join(existing_outputs)
            )

    plan_schema = read_json(PLAN_SCHEMA_PATH)
    errors = schema_errors(plan, plan_schema)
    graph: dict[str, Any] | None = None
    overlay: dict[str, Any] | None = None
    if not errors:
        generated_at = args.generated_at or datetime.now(UTC).isoformat().replace("+00:00", "Z")
        graph = build_graph(
            context,
            plan,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            generated_at=generated_at,
        )
        graph_schema = read_json(GRAPH_SCHEMA_PATH)
        errors.extend(schema_errors(graph, graph_schema, formats=True))
        errors.extend(graph_aware_errors(context, plan, graph))
        overlay_id = args.overlay_id or normalize_identifier(
            f"{graph['graph_metadata']['graph_id']}_overlay",
            fallback="overlay",
        )
        overlay_version = args.overlay_version or graph["graph_metadata"]["graph_version"]
        overlay = build_overlay(
            context,
            plan,
            graph,
            overlay_id=overlay_id,
            overlay_version=overlay_version,
        )
        overlay_schema = read_json(OVERLAY_SCHEMA_PATH)
        errors.extend(schema_errors(overlay, overlay_schema))

    report = conversion_report(
        context,
        plan,
        status="valid" if not errors else "invalid",
        errors=errors,
    )
    write_json(report_output, report, force=args.force)
    if errors:
        print(f"Compilation failed with {len(errors)} validation errors; see {report_output}")
        return 1

    assert graph is not None and overlay is not None
    output_dir.mkdir(parents=True, exist_ok=True)
    source_policy = Path(context["inputs"]["policy_path"])
    try:
        shutil.copyfile(source_policy, output_dir / "policy.md")
        (output_dir / "memory.md").write_text(
            render_memory_template(plan, graph),
            encoding="utf-8",
        )
    except OSError as exc:
        raise AdapterError(f"Cannot write execution-input bundle: {exc}") from exc
    write_json(output_dir / "graph.json", graph, force=True)
    write_json(output_dir / "overlay.json", overlay, force=True)
    print(f"Wrote execution-input bundle to {output_dir}")
    print(f"Wrote conversion report to {report_output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prepare and compile legacy SOPStruct graph adaptations."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare_parser = subparsers.add_parser(
        "prepare", help="Create source-grounded adaptation context."
    )
    prepare_parser.add_argument("--policy", required=True)
    prepare_parser.add_argument("--legacy", required=True)
    prepare_parser.add_argument("--output", required=True)
    prepare_parser.add_argument("--force", action="store_true")
    prepare_parser.set_defaults(handler=prepare_command)

    compile_parser = subparsers.add_parser(
        "compile", help="Compile and validate a reviewed adaptation plan."
    )
    compile_parser.add_argument("--context", required=True)
    compile_parser.add_argument("--plan", required=True)
    compile_parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    compile_parser.add_argument("--report-output", required=True)
    compile_parser.add_argument("--overlay-id")
    compile_parser.add_argument("--overlay-version")
    compile_parser.add_argument("--model", required=True)
    compile_parser.add_argument("--reasoning-effort", required=True)
    compile_parser.add_argument("--generated-at")
    compile_parser.add_argument("--force", action="store_true")
    compile_parser.set_defaults(handler=compile_command)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.handler(args)
    except AdapterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
