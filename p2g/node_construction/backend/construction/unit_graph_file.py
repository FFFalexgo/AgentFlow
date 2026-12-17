"""The `unit_graph.json` file format: step 1+2.1+2.2 field shapes and document assembly.

Only the shape of this one file: reading an existing document back into fields (`read_fields`, for resume), and
building the full document from a computed graph/fields/features (`build_document`). UI-edit application and
generic JSON-safety live in run.py instead, since neither is specific to this file's shape.
"""

from __future__ import annotations

from typing import Any

from construction.graph_builder import Graph, _field

SCHEMA_VERSION = "1.1"
MEMORY_TYPES = ["dict", "list", "str", "int", "float", "bool"]
SCOPE_KINDS = ["Execution", "Document", "Subject"]
ORIGINS = ["memory", "env", "constant"]


def read_fields(document: dict[str, Any]) -> dict[str, Any]:
    """unit_graph.json units (step 1 + 2.1 fields) -> the fields shape build_graph expects."""

    fields: dict[str, Any] = {"rules": {}, "conds": {}}
    for unit in document["units"]:
        if unit.get("category") == "decide":
            fields["conds"][unit["id"]] = {
                "memory_fields": unit.get("memory_fields"),
                "llm_required": unit.get("llm_required"),
                "expr": unit.get("expr"),
            }
        else:
            fields["rules"][unit["id"]] = {
                "category": unit.get("category"),
                "tools": unit.get("tools"),
                "memory_fields": unit.get("memory_fields"),
                "speak_to_user": unit.get("speak_to_user"),
                "llm_required": unit.get("llm_required"),
            }
    return fields


def build_document(
    graph: Graph,
    fields: dict[str, Any],
    features: dict[str, dict[str, Any]],
    generator: dict[str, Any] | None = None,
    features_extracted: bool = True,
) -> dict[str, Any]:
    """The complete unit_graph.json: units with their step 2.1 fields and the step 2.2 `features` dict, edges and chains.

    `features_extracted` is False for the no-LLM graph-only preview (stub step 2.1 fields): it lets a reload of the
    folder tell that preview apart from a real LLM result, so stages 2-5 stay locked until the LLM actually ran.
    """

    units = []
    for unit in graph.units.values():
        if unit["kind"] == "decide":
            record = _field(fields, "conds", unit["id"])
            body = {
                "id": unit["id"],
                "category": "decide",
                "memory_fields": record["memory_fields"],
                "llm_required": record["llm_required"],
                "expr": record["expr"],
            }
        else:
            record = _field(fields, "rules", unit["id"])
            body = {
                "id": unit["id"],
                "category": record["category"],
                "memory_fields": record["memory_fields"],
                "llm_required": record["llm_required"],
                "tools": record["tools"],
                "speak_to_user": record["speak_to_user"],
            }
        units.append({**body, "features": features[unit["id"]]})
    document: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
    if generator:
        document["generator"] = generator
    document["units"] = units
    document["edges"] = [{"from": e["from"], "to": e["to"], **({"branch": e["label"]} if e["label"] is not None else {})} for e in graph.edges]
    document["chains"] = graph.chains
    document["features_extracted"] = features_extracted
    return document
