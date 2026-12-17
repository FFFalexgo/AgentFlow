"""Steps 1 and 2.2-5 of the node-construction flow as one deterministic computation.

`compute` is the only entry point the server needs: ruleset + unit fields (+ UI edits and slider values) -> everything the page shows
and everything node.json / unit_graph.json need. The front end only displays the result.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any

from construction.graph_builder import Flow, Graph, build_graph, expr_tree, flow_data, via_text, via_tree
from construction.nodes import Node, build_nodes, node_category, node_json, validate_nodes
from construction.scoring import DEFAULT_PARAMS, PHI, Scorer, partition as merge_partition

PARAM_KEYS = tuple(DEFAULT_PARAMS)
EDITABLE = ("llm_required", "update_memory", "speak_to_user")
PLACEHOLDER_MEMORY = [{"name": "(field)", "type": "str", "definition": "(edited in UI)", "scope": "-", "scope_kind": "Execution", "consumers": []}]


class ParamsError(ValueError):
    """A slider value is missing or not a finite number."""


def clean_params(raw: dict[str, Any] | None) -> dict[str, float]:
    params: dict[str, float] = dict(DEFAULT_PARAMS)
    for key, value in (raw or {}).items():
        if key not in params:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
            raise ParamsError(f"Parameter {key} must be a finite number")
        params[key] = value
    return params


def _apply_edits(fields: dict[str, Any], edits: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    """The φ checkboxes of the UI as edits of the unit fields; returns a copy."""

    fields = copy.deepcopy(fields)
    for unit_id, changes in (edits or {}).items():
        record = fields["conds"].get(unit_id) or fields["rules"].get(unit_id)
        if record is None or not isinstance(changes, dict):
            continue
        for name, value in changes.items():
            if name not in EDITABLE:
                continue
            if name == "update_memory":
                record["memory_fields"] = (record["memory_fields"] or PLACEHOLDER_MEMORY) if value else []
            elif name == "speak_to_user" and unit_id in fields["conds"]:
                continue
            else:
                record[name] = bool(value)
    return fields


def _serialise_unit(unit: dict[str, Any], graph: Graph, fields: dict[str, Any]) -> dict[str, Any]:
    out = dict(unit)
    if unit["kind"] == "decide":
        out["via_text"] = via_text(unit["cond"], graph.cm)
        out["cond_tree"] = via_tree(unit["cond"], graph.cm)
        out["expr_tree"] = expr_tree(unit["expr"], graph.cm)
    return out


def _serialise_node(node: Node) -> dict[str, Any]:
    return {
        "nid": node.nid,
        "ids": [u["id"] for u in node.units],
        "category": node_category(node.units),
        "next": [m.nid for m in node.next],
        "group": node.group,
        "line": node.line,
        "ev": node.ev,
    }


@dataclass
class Run:
    flow: Flow
    fields: dict[str, Any]
    graph: Graph
    scorer: Scorer
    nodes: list[Node]
    valid: list[str]
    params: dict[str, float]
    from_saved_partition: bool


def run(
    dataset: dict[str, Any],
    fields: dict[str, Any],
    params: dict[str, Any] | None = None,
    edits: dict[str, dict[str, Any]] | None = None,
    partition_ids: list[list[list[str]]] | None = None,
) -> Run:
    """Steps 1, 2.2, 3, 4 and 5.

    `fields` are the step 2.1 unit fields; `edits` are applied on top of them. `partition_ids` (from a saved node.json) replaces the
    step 4 search for the node partition; the scores of those nodes are still computed.
    """

    flow = flow_data(dataset)
    fields = _apply_edits(fields, edits)
    graph = build_graph(flow, fields)
    use = clean_params(params)
    scorer = Scorer(graph, flow, use)
    if partition_ids is None:
        partition = merge_partition(scorer, use["lam"])
    else:
        partition = [[[graph.units[i] for i in ids] for ids in chain] for chain in partition_ids]
    nodes = build_nodes(partition, graph, scorer)
    return Run(flow, fields, graph, scorer, nodes, validate_nodes(nodes, graph), use, partition_ids is not None)


def result_of(done: Run) -> dict[str, Any]:
    """Everything the page displays, as JSON-able data."""

    graph, scorer = done.graph, done.scorer
    result = {
        "params": done.params,
        "units": [_serialise_unit(u, graph, done.fields) for u in graph.units.values()],
        "edges": graph.edges,
        "chains": graph.chains,
        "groups": graph.groups,
        "globals": [r["id"] for r in graph.globals],
        "errors": graph.errors,
        "features": scorer.features,
        "phi_names": PHI,
        "phi": scorer.phi,
        "b": scorer.b,
        "ctx": scorer.totals,
        "nodes": [_serialise_node(n) for n in done.nodes],
        "valid": done.valid,
        "node_json": node_json(done.nodes),
        "partition_source": "node.json" if done.from_saved_partition else "computed",
        # each unit scored as a node on its own (the score stage's table and detail card)
        "alone": {unit_id: {key: ev[key] for key in ("p", "g", "noLLM")} for unit_id, ev in ((i, scorer.evaluate([u])) for i, u in graph.units.items())},
        "rules": done.flow.rules,
        "info": done.flow.info,
        "summary": {"units": len(graph.units), "chains": len(graph.chains), "nodes": len(done.nodes), "errors": [*graph.errors, *done.valid]},
    }
    return _jsonable(result)


def compute(dataset: dict[str, Any], fields: dict[str, Any], params: dict[str, Any] | None = None, edits: dict[str, Any] | None = None,
            partition_ids: list[list[list[str]]] | None = None) -> dict[str, Any]:
    return result_of(run(dataset, fields, params, edits, partition_ids))


def _jsonable(value: Any) -> Any:
    """Infinite line numbers (units whose conditions are unknown) become null."""

    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value
