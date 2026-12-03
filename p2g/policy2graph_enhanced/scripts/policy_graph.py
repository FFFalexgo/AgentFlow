"""policy2graph command-line interface.

Deterministic commands supporting the policy2graph skill. The semantic authoring
steps (segmentation proposal, decomposition, classification, prompt authoring,
and semantic review) are performed by the model. These commands own the
deterministic work: preparation, compilation, validation, and review rendering.
"""

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_VERSION = "2.0.0"
DEFAULT_GRAPH_VERSION = "1.0.0"
DEFAULT_POLICY_VERSION = "unversioned"
BUNDLED_POLICY_URI = "policy.md"
AUTHORING_PLAN_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "references" / "authoring-plan.schema.json"
BLOCK_LABELER_PATH = Path(__file__).resolve().parent / "label_node_blocks.py"
DEFAULT_CONTROL = {
    "control_action": {
        "on_broken_workspace": "fail",
        "on_missing_input": "retry",
        "on_invalid_output": "retry",
        "on_error": "needs_review",
    },
    "max_attempts": 2,
}


class PreparationError(Exception):
    """Raised when the prepare command cannot proceed safely."""


def normalize_identifier(text: str) -> str:
    """Normalize free text into a graph identifier.

    Purpose: produce a value matching ^[a-z][a-z0-9_]*$ from arbitrary text.
    Inputs:
    - text (str): source text such as a policy title or file stem.
    Outputs:
    - str: a normalized identifier.
    Typical response: "dispute_notification_cce0001" from "Dispute Notification (CCE0001)".
    """

    slug = re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")
    if slug and slug[0].isdigit():
        slug = f"p_{slug}"
    if not re.fullmatch(r"[a-z][a-z0-9_]*", slug or ""):
        raise PreparationError(f"Cannot derive a valid identifier from {text!r}.")
    return slug


def extract_title(markdown: str) -> str | None:
    """Extract the first Markdown H1 title.

    Purpose: read a leading `# ` heading when the policy provides one.
    Inputs:
    - markdown (str): the policy text.
    Outputs:
    - str | None: the H1 text, or None when no H1 is present.
    Typical response: "Dispute Notification" or None.
    """

    for line in markdown.splitlines():
        match = re.match(r"^#\s+(.+?)\s*$", line)
        if match:
            return match.group(1).strip()
    return None


def scan_outline(markdown: str) -> list[dict[str, Any]]:
    """Scan Markdown ATX headings as non-authoritative segmentation hints.

    Purpose: list headings with line numbers so repeated headings are distinct.
    Inputs:
    - markdown (str): the policy text.
    Outputs:
    - list[dict]: entries of {"level": int, "title": str, "line": int} in order.
    Typical response: [{"level": 2, "title": "Eligibility", "line": 12}].
    """

    outline: list[dict[str, Any]] = []
    for index, line in enumerate(markdown.splitlines(), start=1):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if match:
            outline.append({"level": len(match.group(1)), "title": match.group(2).strip(), "line": index})
    return outline


def _within(directory: Path, path: Path) -> bool:
    """Return whether one path is inside a directory.

    Purpose: support output path-safety checks.
    Inputs:
    - directory (Path): the candidate parent directory.
    - path (Path): the path to test.
    Outputs:
    - bool: True when path is inside directory.
    Typical response: True when the policy sits inside the package directory.
    """

    try:
        path.relative_to(directory)
        return True
    except ValueError:
        return False


def build_prepare_context(*, policy: str, output_root: str | None, policy_id: str | None) -> dict[str, Any]:
    """Assemble the deterministic prepare context.

    Purpose: read the policy, derive identity metadata and safe output paths,
    and collect non-authoritative segmentation hints for the authoring model.
    Inputs:
    - policy (str): path to the source Markdown policy.
    - output_root (str | None): output directory; defaults to ./<policy_id>.
    - policy_id (str | None): explicit policy identifier; derived when absent.
    Outputs:
    - dict: the prepare context (metadata, defaults, paths, policy text, outline, diagnostics).
    Typical response: {"metadata": {"policy_id": "sample_policy", ...}, "paths": {...}, ...}.
    """

    policy_path = Path(policy).resolve()
    if not policy_path.is_file():
        raise PreparationError(f"Policy path is not a file: {policy_path}")
    try:
        text = policy_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise PreparationError(f"Policy is not valid UTF-8: {error}") from error
    if not text.strip():
        raise PreparationError("Policy file is empty.")

    title_heading = extract_title(text)
    display_title = title_heading or policy_path.stem
    if policy_id:
        resolved_policy_id = normalize_identifier(policy_id)
        identity_source = "explicit"
    elif title_heading:
        resolved_policy_id = normalize_identifier(title_heading)
        identity_source = "title"
    else:
        resolved_policy_id = normalize_identifier(policy_path.stem)
        identity_source = "filename"

    root = Path(output_root).resolve() if output_root else (Path.cwd() / resolved_policy_id).resolve()
    package_dir = root / "package"
    artifacts_dir = root / "artifacts"
    for directory in (package_dir, artifacts_dir):
        if _within(directory, policy_path):
            raise PreparationError(f"Refusing to write outputs over the source policy at {policy_path}.")

    outline = scan_outline(text)
    titles = [str(entry["title"]) for entry in outline]
    repeated_headings = sorted({title for title in titles if titles.count(title) > 1})
    return {
        "metadata": {
            "policy_id": resolved_policy_id,
            "graph_id": resolved_policy_id,
            "graph_version": DEFAULT_GRAPH_VERSION,
            "schema_version": SCHEMA_VERSION,
            "policy_title": display_title,
            "policy_version": DEFAULT_POLICY_VERSION,
            "source_uri": BUNDLED_POLICY_URI,
            "identity_source": identity_source,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "defaults": {
            "control": DEFAULT_CONTROL,
            "lifecycle_status": "generated",
        },
        "paths": {
            "policy_source": str(policy_path),
            "output_root": str(root),
            "package_dir": str(package_dir),
            "artifacts_dir": str(artifacts_dir),
        },
        "policy_text": text,
        "outline": outline,
        "diagnostics": {
            "repeated_headings": repeated_headings,
        },
    }


def command_prepare(args: argparse.Namespace) -> int:
    """Read the policy and produce the deterministic prepare context.

    Purpose: run deterministic preparation and write the prepare context.
    Inputs:
    - args.policy (str): path to one UTF-8 Markdown policy or SOP.
    - args.output_root (str | None): output directory; defaults to ./<policy_id>.
    - args.policy_id (str | None): stable policy identifier; derived when absent.
    Outputs:
    - int: process exit code (0 on success, 1 on a preparation error).
    Typical response: writes "<output_root>/artifacts/prepare-context.json" and returns 0.
    """

    try:
        context = build_prepare_context(policy=args.policy, output_root=args.output_root, policy_id=args.policy_id)
    except PreparationError as error:
        print(f"prepare failed: {error}", file=sys.stderr)
        return 1
    artifacts_dir = Path(context["paths"]["artifacts_dir"])
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "prepare-context.json"
    out_path.write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_path}")
    return 0


def _load_executor_validation() -> tuple[Any, Any, Any]:
    """Import executor graph validation with the runtime package on the path.

    Purpose: lazily import the executor validators so prepare works without them.
    Inputs: none.
    Outputs:
    - tuple: (validate_graph, validate_overlay, canonical_graph_hash).
    Typical response: three callables from executor.validation.
    """

    src = Path(__file__).resolve().parents[3] / "service" / "agentflow-agentcore-runtime"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from executor.validation import (  # noqa: PLC0415  (intentional lazy import)
        canonical_graph_hash,
        validate_graph,
        validate_overlay,
    )

    return validate_graph, validate_overlay, canonical_graph_hash


def _validate_plan_schema(plan: dict[str, Any]) -> list[str]:
    """Validate an authoring plan against its JSON Schema.

    Purpose: confirm the plan matches the closed authoring-plan contract.
    Inputs:
    - plan (dict): the authoring plan.
    Outputs:
    - list[str]: human-readable schema errors, empty when valid.
    Typical response: [] for a valid plan.
    """

    schema = json.loads(AUTHORING_PLAN_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    return [f"{list(error.absolute_path)}: {error.message}" for error in validator.iter_errors(plan)]


def _plan_integrity_issues(plan: dict[str, Any]) -> list[str]:
    """Check authoring-plan referential integrity beyond the JSON Schema.

    Purpose: verify identifiers cross-reference correctly and coverage holds.
    Inputs:
    - plan (dict): the authoring plan.
    Outputs:
    - list[str]: integrity issues, empty when the plan is internally consistent.
    Typical response: ["node 'x' cites unknown source item 'y'"] or [].
    """

    issues: list[str] = []
    segment_ids = {segment["segment_id"] for segment in plan["segments"]}
    source_ids = set(plan["policy_sources"])
    node_ids = {node["node_id"] for node in plan["target_nodes"]}
    source_item_ids = {item["source_item_id"] for item in plan["source_items"]}

    for entry in plan["entry_nodes"]:
        if entry not in node_ids:
            issues.append(f"entry node {entry!r} is not a target node")

    for item in plan["source_items"]:
        if item["segment_id"] not in segment_ids:
            issues.append(f"source item {item['source_item_id']!r} references unknown segment {item['segment_id']!r}")

    cited_items: set[str] = set()
    for node in plan["target_nodes"]:
        if node["segment_id"] not in segment_ids:
            issues.append(f"node {node['node_id']!r} references unknown segment {node['segment_id']!r}")
        for ref in node["policy_refs"]:
            if ref["source_id"] not in source_ids:
                issues.append(f"node {node['node_id']!r} policy_ref source {ref['source_id']!r} not in policy_sources")
            if ref["segment_id"] not in segment_ids:
                issues.append(f"node {node['node_id']!r} policy_ref segment {ref['segment_id']!r} not a declared segment")
        for source_item_id in node["source_item_ids"]:
            if source_item_id not in source_item_ids:
                issues.append(f"node {node['node_id']!r} cites unknown source item {source_item_id!r}")
            cited_items.add(source_item_id)

    for item in plan["source_items"]:
        if item["disposition"] == "node" and item["source_item_id"] not in cited_items:
            issues.append(f"source item {item['source_item_id']!r} has disposition 'node' but no node cites it")

    for variable in plan["memory_variables"]:
        for consumer in variable["consuming_node_ids"]:
            if consumer not in node_ids:
                issues.append(f"memory variable {variable['name']!r} references unknown consuming node {consumer!r}")

    return issues


def _strip_node(node: dict[str, Any]) -> dict[str, Any]:
    """Reduce an authoring target node to the executor node shape.

    Purpose: drop authoring-only fields and keep only graph-schema node fields.
    The default control profile (DEFAULT_CONTROL) is applied here in code to
    every node; a node may still set its own `control` in the plan to override it.
    Inputs:
    - node (dict): one authoring target node.
    Outputs:
    - dict: the executor node object (no node_id, segment_id, or source_item_ids).
    Typical response: {"title": ..., "category": "observe", "next": [...], ...}.
    """

    stripped = {
        "title": node["title"],
        "category": node["category"],
        "prompt": node["prompt"],
        "result_requirement": node["result_requirement"],
        "policy_refs": node["policy_refs"],
        "knowledge_refs": node["knowledge_refs"],
        "skills": node["skills"],
        "control": node.get("control", DEFAULT_CONTROL),
    }
    if node["category"] == "decide":
        stripped["branches"] = node["branches"]
    else:
        stripped["next"] = node["next"]
    return stripped


def build_graph(plan: dict[str, Any]) -> dict[str, Any]:
    """Build the executor graph from a reviewed authoring plan.

    Purpose: compile plan metadata, sources, segments, and nodes into graph.json.
    Inputs:
    - plan (dict): the authoring plan.
    Outputs:
    - dict: a graph object conforming to schema/graph.schema.json.
    Typical response: {"graph_metadata": {...}, "nodes": {...}, ...}.
    """

    meta = plan["plan_metadata"]
    return {
        "graph_metadata": {
            "graph_id": meta["graph_id"],
            "graph_version": meta["graph_version"],
            "schema_version": SCHEMA_VERSION,
            "policy_id": meta["policy_id"],
            "generated_at": meta["generated_at"],
            "lifecycle_status": "generated",
            "generator": {
                "model": meta.get("model") or "policy2graph",
                "reasoning_effort": meta.get("reasoning_effort") or "unspecified",
            },
        },
        "policy_sources": plan["policy_sources"],
        "segments": [
            {
                "segment_id": segment["segment_id"],
                "title": segment["title"],
                "node_ids": [node["node_id"] for node in plan["target_nodes"] if node["segment_id"] == segment["segment_id"]],
            }
            for segment in plan["segments"]
        ],
        "entry_nodes": plan["entry_nodes"],
        "nodes": {node["node_id"]: _strip_node(node) for node in plan["target_nodes"]},
    }


def _load_block_labeler() -> Any:
    """Import the block-reference labeler module (label_node_blocks.py).

    Purpose: reuse the labeler's registry, identity, and block-reference checks
    so compile and standalone labeling enforce one contract.
    Inputs: none.
    Outputs:
    - module: the loaded label_node_blocks module.
    Typical response: a module exposing NeedsReviewError and _apply_refs.
    """

    spec = importlib.util.spec_from_file_location("label_node_blocks", BLOCK_LABELER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load block labeler from {BLOCK_LABELER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _has_block_refs(graph: dict[str, Any]) -> bool:
    """Return whether any node policy reference carries block_refs."""

    return any("block_refs" in ref for node in graph["nodes"].values() for ref in node["policy_refs"])


def apply_block_registry(
    graph: dict[str, Any], registry_path: Path, policy_source: Path
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Validate the plan's block_refs against the registered policy blocks.

    Purpose: require every policy reference to cite registered blocks of the
    same source policy, using label_node_blocks.py's rules.
    Inputs:
    - graph (dict): the compiled graph whose policy_refs carry plan block_refs.
    - registry_path (Path): the block-registry.json written by register_blocks.py.
    - policy_source (Path): the source policy the package is compiled from.
    Outputs:
    - tuple: (labeled graph, registry summary for the report, error list).
    Typical response: (graph, {"path": ..., "block_count": 12, ...}, []).
    """

    labeler = _load_block_labeler()
    try:
        registry = labeler._load_json(registry_path, "block registry")
        blocks = labeler._validate_registry(registry)
        if registry.get("status") != "ready":
            raise labeler.NeedsReviewError("Block registry status is not 'ready'.")
        expected_hash = f"sha256:{hashlib.sha256(policy_source.read_bytes()).hexdigest()}"
        if registry["policy"].get("content_hash") != expected_hash:
            raise labeler.NeedsReviewError("Block registry was not built from the source policy (content_hash mismatch).")
        labeler._validate_policy_identity(graph, registry)
        decisions = {
            "nodes": {node_id: {"policy_refs": node["policy_refs"]} for node_id, node in graph["nodes"].items()}
        }
        labeled = labeler._apply_refs(labeler._remove_block_refs(graph), decisions, blocks)
    except labeler.NeedsReviewError as error:
        return graph, {}, [f"block references: {error}"]

    cited = {block_id for node in labeled["nodes"].values() for ref in node["policy_refs"] for block_id in ref["block_refs"]}
    summary = {
        "path": str(registry_path),
        "policy_content_hash": registry["policy"]["content_hash"],
        "block_count": len(blocks),
        "unreferenced_task_blocks": [
            block_id for block_id, block in blocks.items() if block.get("classification") != "info" and block_id not in cited
        ],
    }
    return labeled, summary, []


def _infer_scope_kind(scope: str) -> str:
    """Map a plan's free-text memory-variable scope to the executor's scope_kind enum.

    Purpose: pick the `MemoryVariable.scope_kind` ("Document", "Subject", or
    "Execution") that memory.json requires (see schema/MEMORY.md).
    Inputs:
    - scope (str): the plan's free-text scope, e.g. "document", "policy", "execution".
    Outputs:
    - str: one of "Document", "Subject", "Execution".
    Typical response: "document" -> "Document".
    """

    lowered = scope.lower()
    if "document" in lowered:
        return "Document"
    if "subject" in lowered:
        return "Subject"
    return "Execution"


def build_memory(plan: dict[str, Any], graph_id: str) -> dict[str, Any]:
    """Build the memory document from the plan's memory variables.

    Purpose: emit memory.json with one <execution_id> placeholder and predefined variables.
    Inputs:
    - plan (dict): the authoring plan.
    - graph_id (str): the graph identifier written into metadata.
    Outputs:
    - dict: the memory document, matching the executor's MemoryDocument shape
      (schema/MEMORY.md).
    Typical response: {"metadata": {...}, "predefined_variables": {...}, "working_variables": {}, "notes": ""}.
    """

    predefined_variables = {}
    for variable in plan["memory_variables"]:
        value = variable.get("value") if variable["kind"] == "static" else None
        predefined_variables[variable["name"]] = {
            "definition": variable["definition"],
            "scope": variable["scope"],
            "scope_kind": _infer_scope_kind(variable["scope"]),
            "type": variable["type"],
            "value": value,
            "note": None,
        }
    return {
        "metadata": {
            "format_version": "1.0.0",
            "execution_id": "<execution_id>",
            "graph_id": graph_id,
        },
        "predefined_variables": predefined_variables,
        "working_variables": {},
        "notes": "",
    }


def build_overlay(graph_id: str, graph_hash: str) -> dict[str, Any]:
    """Build the empty human-owned overlay skeleton bound to the graph.

    Purpose: emit overlay.json with empty guidance and skills for a human to fill.
    Inputs:
    - graph_id (str): the target graph identifier.
    - graph_hash (str): the canonical graph hash pinning the overlay.
    Outputs:
    - dict: a valid overlay skeleton.
    Typical response: {"overlay_metadata": {...}, "graph_guidance": "", "nodes": {}}.
    """

    return {
        "overlay_metadata": {
            "overlay_id": f"{graph_id}_overlay",
            "version": "1.0.0",
            "target_graph": {"graph_id": graph_id, "graph_hash": graph_hash},
        },
        "graph_guidance": "",
        "nodes": {},
    }


def _write_report(path: Path, payload: dict[str, Any]) -> None:
    """Write the generation report JSON.

    Purpose: persist compile status and diagnostics as an audit artifact.
    Inputs:
    - path (Path): the report path.
    - payload (dict): the report contents.
    Outputs: none; writes the file.
    Typical response: writes "<artifacts>/generation-report.json".
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def command_compile(args: argparse.Namespace) -> int:
    """Compile a reviewed authoring plan into the executor package.

    Purpose: validate the plan, build and validate the graph, then write the package.
    Inputs:
    - args.context (str): path to the prepare context JSON.
    - args.plan (str): path to the reviewed authoring plan JSON.
    - args.block_registry (str | None): block-registry.json; when set, every
      policy_refs entry must carry block_refs that pass the registry checks.
    Outputs:
    - int: process exit code (0 on success, 1 on any validation failure).
    Typical response: writes the package under <output_root>/package/ and returns 0.
    """

    context = json.loads(Path(args.context).read_text(encoding="utf-8"))
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    artifacts_dir = Path(context["paths"]["artifacts_dir"])
    package_dir = Path(context["paths"]["package_dir"])
    report_path = artifacts_dir / "generation-report.json"

    errors = _validate_plan_schema(plan) or _plan_integrity_issues(plan)
    validate_graph, validate_overlay, canonical_graph_hash = _load_executor_validation()
    graph: dict[str, Any] | None = None
    block_registry: dict[str, Any] | None = None
    registry_arg = getattr(args, "block_registry", None)
    if not errors:
        graph = build_graph(plan)
        if registry_arg:
            graph, block_registry, block_errors = apply_block_registry(
                graph, Path(registry_arg), Path(context["paths"]["policy_source"])
            )
            errors.extend(block_errors)
        elif _has_block_refs(graph):
            errors.append("plan policy_refs carry block_refs but no --block-registry was supplied to validate them")
        try:
            validate_graph(graph)
        except Exception as error:  # boundary: translate validator failure into a report entry
            errors.append(f"graph validation failed: {error}")

    if errors or graph is None:
        _write_report(report_path, {"status": "failed", "errors": errors})
        print(f"compile failed with {len(errors)} error(s); see {report_path}", file=sys.stderr)
        return 1

    graph_id = graph["graph_metadata"]["graph_id"]
    graph_hash = canonical_graph_hash(graph)
    memory = build_memory(plan, graph_id)
    overlay = build_overlay(graph_id, graph_hash)
    validate_overlay(overlay, graph)
    memory_text = json.dumps(memory, indent=2) + "\n"
    if memory_text.count("<execution_id>") != 1:
        _write_report(report_path, {"status": "failed", "errors": ["memory template must contain exactly one <execution_id> placeholder"]})
        return 1

    package_dir.mkdir(parents=True, exist_ok=True)
    (package_dir / "graph.json").write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    (package_dir / "memory.json").write_text(memory_text, encoding="utf-8")
    (package_dir / "overlay.json").write_text(json.dumps(overlay, indent=2) + "\n", encoding="utf-8")
    (package_dir / "policy.md").write_bytes(Path(context["paths"]["policy_source"]).read_bytes())
    _write_report(
        report_path,
        {
            "status": "compiled",
            "graph_id": graph_id,
            "graph_hash": graph_hash,
            "node_count": len(graph["nodes"]),
            "segment_count": len(graph["segments"]),
            "review_status": plan.get("review_status"),
            "warnings": plan.get("warnings", []),
            "block_registry": block_registry,
        },
    )
    print(f"wrote package to {package_dir}")
    return 0


def command_validate(args: argparse.Namespace) -> int:
    """Validate a compiled package against the executor contract.

    Purpose: validate graph.json against the JSON Schema and
    executor.validation.validate_graph(), then load the package through
    PolicyGraph.load().
    Inputs:
    - args.package (str): path to the compiled package directory.
    Outputs:
    - int: process exit code (0 when the package is valid and loadable).
    Typical response: prints "package valid" and returns 0.
    """

    _load_executor_validation()  # ensures the repository src is importable
    from executor.graph import PolicyGraph  # noqa: PLC0415  (intentional lazy import)

    try:
        graph = PolicyGraph.load(Path(args.package))
    except Exception as error:  # boundary: report load/validation failure
        print(f"package invalid: {error}", file=sys.stderr)
        return 1
    print(f"package valid: {graph.graph_id}@{graph.graph_version}")
    return 0


def _is_terminal(node: dict[str, Any]) -> bool:
    """Return whether a node ends its path.

    Purpose: detect terminal nodes for the review catalog and diagram.
    Inputs:
    - node (dict): an executor node.
    Outputs:
    - bool: True when the node has no outgoing route.
    Typical response: True for a Decide node whose branches all have empty next.
    """

    if node["category"] == "decide":
        return all(len(branch["next"]) == 0 for branch in node["branches"].values())
    return len(node["next"]) == 0


def _segment_of(graph: dict[str, Any], node_id: str) -> str:
    """Return the segment id that owns a node.

    Purpose: attribute each node to its origin segment in the catalog.
    Inputs:
    - graph (dict): the executor graph.
    - node_id (str): the node to locate.
    Outputs:
    - str: the segment id, or "-" when none.
    Typical response: "segment_1".
    """

    for segment in graph.get("segments", []):
        if node_id in segment["node_ids"]:
            return segment["segment_id"]
    return "-"


def _render_mermaid(graph: dict[str, Any]) -> str:
    """Render the routing view as a Mermaid flowchart.

    Purpose: visualize nodes (shaped by category) and routes for review.
    Inputs:
    - graph (dict): the executor graph.
    Outputs:
    - str: a fenced Mermaid code block.
    Typical response: "```mermaid\ngraph TD\n ...\n```".
    """

    lines = [
        "```mermaid",
        "graph TD",
        "    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000",
        "    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000",
        "    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000",
    ]
    for node_id, node in graph["nodes"].items():
        title = node["title"].replace('"', "'")
        if node["category"] == "observe":
            lines.append(f'    {node_id}(["{title}"]):::observe')
        elif node["category"] == "decide":
            lines.append(f'    {node_id}{{"{title}"}}:::decide')
        else:
            lines.append(f'    {node_id}["{title}"]:::process')
    for node_id, node in graph["nodes"].items():
        if node["category"] == "decide":
            for key, branch in node["branches"].items():
                for target in branch["next"]:
                    lines.append(f"    {node_id} -->|{key}| {target}")
        else:
            for target in node["next"]:
                lines.append(f"    {node_id} --> {target}")
    lines.append("```")
    return "\n".join(lines)


def _node_catalog(graph: dict[str, Any]) -> str:
    """Render the node catalog table.

    Purpose: list every node with category, segment, terminal flag, and provenance.
    Inputs:
    - graph (dict): the executor graph.
    Outputs:
    - str: a Markdown table.
    Typical response: "| Node ID | Title | ... |".
    """

    rows = [
        "| Node ID | Title | Category | Segment | Terminal | Policy refs |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for node_id, node in graph["nodes"].items():
        refs = ", ".join(
            f"{ref['source_id']}/{ref['segment_id']}" + (f" [{', '.join(ref['block_refs'])}]" if ref.get("block_refs") else "")
            for ref in node["policy_refs"]
        )
        terminal = "yes" if _is_terminal(node) else "no"
        rows.append(f"| `{node_id}` | {node['title']} | {node['category']} | {_segment_of(graph, node_id)} | {terminal} | {refs} |")
    return "\n".join(rows)


def _branch_catalog(graph: dict[str, Any]) -> str:
    """Render the Decide-branch catalog table.

    Purpose: list every Decide outcome with its description and route.
    Inputs:
    - graph (dict): the executor graph.
    Outputs:
    - str: a Markdown table, or a note when there are no Decide nodes.
    Typical response: "| Decide node | Outcome | Description | Next |".
    """

    rows = ["| Decide node | Outcome | Description | Next |", "| --- | --- | --- | --- |"]
    found = False
    for node_id, node in graph["nodes"].items():
        if node["category"] != "decide":
            continue
        for key, branch in node["branches"].items():
            found = True
            nxt = ", ".join(branch["next"]) or "(terminal)"
            rows.append(f"| `{node_id}` | `{key}` | {branch['description']} | {nxt} |")
    return "\n".join(rows) if found else "_No Decide nodes._"


def _memory_catalog(memory: dict[str, Any]) -> str:
    """Render the predefined-variable catalog from the memory document.

    Purpose: list the memory variables carried into the package.
    Inputs:
    - memory (dict): the parsed memory.json document.
    Outputs:
    - str: a Markdown table, or a note when there are no variables.
    Typical response: "| Variable | Definition | Scope |".
    """

    variables = memory.get("predefined_variables", {})
    if not variables:
        return "_No predefined variables._"
    rows = ["| Variable | Definition | Scope |", "| --- | --- | --- |"]
    rows += [f"| `{name}` | {variable['definition']} | {variable['scope']} |" for name, variable in variables.items()]
    return "\n".join(rows)


def build_review(graph: dict[str, Any], memory: dict[str, Any]) -> str:
    """Build the graph-review Markdown document.

    Purpose: assemble the overview, Mermaid view, and review catalogs.
    Inputs:
    - graph (dict): the executor graph.
    - memory (dict): the parsed memory.json document.
    Outputs:
    - str: the graph-review Markdown.
    Typical response: a document beginning with "# Graph Review: <graph_id>".
    """

    meta = graph["graph_metadata"]
    terminal_count = sum(1 for node in graph["nodes"].values() if _is_terminal(node))
    overview = "\n".join(
        [
            f"# Graph Review: {meta['graph_id']}",
            "",
            f"- Graph version: {meta['graph_version']}",
            f"- Nodes: {len(graph['nodes'])} ({terminal_count} terminal)",
            f"- Segments: {len(graph.get('segments', []))}",
            f"- Entry nodes: {', '.join(graph['entry_nodes'])}",
        ]
    )
    return "\n\n".join(
        [
            overview,
            "## Routes\n\n" + _render_mermaid(graph),
            "## Nodes\n\n" + _node_catalog(graph),
            "## Decide branches\n\n" + _branch_catalog(graph),
            "## Predefined variables\n\n" + _memory_catalog(memory),
            "",
        ]
    )


def command_render_review(args: argparse.Namespace) -> int:
    """Render the human review artifact from a validated graph.

    Purpose: generate the Mermaid route view and node, branch, and memory catalogs.
    Inputs:
    - args.package (str): path to the compiled package directory.
    Outputs:
    - int: process exit code (0 on success, 1 when graph.json is missing).
    Typical response: writes "<output_root>/artifacts/graph-review.md" and returns 0.
    """

    package = Path(args.package)
    graph_path = package / "graph.json"
    if not graph_path.is_file():
        print(f"render-review failed: no graph.json in {package}", file=sys.stderr)
        return 1
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    memory_path = package / "memory.json"
    memory = json.loads(memory_path.read_text(encoding="utf-8")) if memory_path.is_file() else {}
    out_dir = package.parent / "artifacts"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "graph-review.md"
    out_path.write_text(build_review(graph, memory), encoding="utf-8")
    print(f"wrote {out_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the policy2graph argument parser.

    Purpose: define the prepare, compile, validate, and render-review commands.
    Inputs: none.
    Outputs:
    - argparse.ArgumentParser: the configured parser.
    Typical response: a parser whose parsed args carry a "handler" callable.
    """

    parser = argparse.ArgumentParser(prog="policy_graph", description="policy2graph deterministic commands")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="Read the policy and produce the prepare context")
    prepare.add_argument("--policy", required=True)
    prepare.add_argument("--output-root")
    prepare.add_argument("--policy-id")
    prepare.set_defaults(handler=command_prepare)

    compile_cmd = subparsers.add_parser("compile", help="Compile a reviewed plan into the package")
    compile_cmd.add_argument("--context", required=True)
    compile_cmd.add_argument("--plan", required=True)
    compile_cmd.add_argument(
        "--block-registry",
        help="block-registry.json for the source policy; validates and emits each policy_refs entry's block_refs",
    )
    compile_cmd.set_defaults(handler=command_compile)

    validate = subparsers.add_parser("validate", help="Validate a compiled package")
    validate.add_argument("--package", required=True)
    validate.set_defaults(handler=command_validate)

    review = subparsers.add_parser("render-review", help="Render the review artifact")
    review.add_argument("--package", required=True)
    review.set_defaults(handler=command_render_review)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one policy2graph command.

    Purpose: parse arguments and dispatch to the selected command handler.
    Inputs:
    - argv (list[str] | None): argument vector; uses sys.argv when None.
    Outputs:
    - int: the command's process exit code.
    Typical response: returns 0 on success or a non-zero code on failure.
    """

    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
