"""Ruleset + saved results (unit_graph.json / node.json / params.json) -> a run, without calling the LLM.

Readiness levels: 0 = nothing reusable (the unit fields have to come from the LLM), 1 = unit_graph.json is complete (steps 2.2-5 run without
an LLM), 2 = level 1 plus a node.json that is a valid partition of the units. Problems are findings {level: error | warn | info, text};
checking the saved artifacts never raises -- `prepare` degrades to a lower level instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from construction.graph_builder import Flow, Graph, build_graph, flow_data, leaves_of, stub_fields
from construction.nodes import round4
from construction.run import Run, clean_params, result_of, run
from construction.scoring import DECIDE_PHI, RULE_PHI, raw_features
from construction.unit_graph_file import MEMORY_TYPES, ORIGINS, SCOPE_KINDS, read_fields
from ruleset.validate import check_dataset

P_NODE_TOLERANCE = 1.5e-4  # p_node is stored with 4 decimals


@dataclass
class Readiness:
    level: int = 0
    findings: list[dict[str, str]] = field(default_factory=list)
    fields: dict[str, Any] | None = None
    partition_ids: list[list[list[str]]] | None = None
    params: dict[str, float] | None = None  # from params.json

    def add(self, level: str, text: str) -> None:
        self.findings.append({"level": level, "text": text})


@dataclass
class Outcome:
    level: int
    findings: list[dict[str, Any]]
    result: dict[str, Any] | None
    features_extracted: bool = True


def _is_str(x: Any) -> bool:
    return isinstance(x, str)


def _list_ids(ids: list[str]) -> str:
    return ", ".join(ids[:5]) + (f" and {len(ids) - 5} more" if len(ids) > 5 else "")


def _expr_leaf_ids(node: dict[str, Any], out: list[str]) -> list[str]:
    if node.get("condition_id"):
        out.append(node["condition_id"])
    else:
        for child in node["children"]:
            _expr_leaf_ids(child, out)
    return out


def _check_expr(node: Any, unit_id: str, errors: list[str]) -> None:
    if not isinstance(node, dict):
        errors.append(f"{unit_id}: expr is not an object")
        return
    if _is_str(node.get("condition_id")) and node["condition_id"]:
        for role in ("subject", "value"):
            operand = node.get(role)
            if not isinstance(operand, dict) or operand.get("origin") not in ORIGINS or not _is_str(operand.get("ref")):
                errors.append(f"{unit_id}: expr leaf {node['condition_id']} has no valid origin / ref for {role}")
    elif not _is_str(node.get("type")) or not isinstance(node.get("children"), list):
        errors.append(f"{unit_id}: an expr node has no type / children")
    else:
        for child in node["children"]:
            _check_expr(child, unit_id, errors)


def check_unit_graph(document: Any, base: Graph) -> list[str]:
    """Does unit_graph.json agree with the units / edges / chains rebuilt from the ruleset, and does every unit carry its step 2.1 fields?"""

    errors: list[str] = []
    if not isinstance(document, dict) or not isinstance(document.get("units"), list):
        return ["Missing units list"]
    by_id: dict[str, dict[str, Any]] = {}
    for unit in document["units"]:
        if not isinstance(unit, dict) or not _is_str(unit.get("id")):
            errors.append("A unit has no id")
        elif unit["id"] in by_id:
            errors.append(f"Duplicate unit {unit['id']}")
        else:
            by_id[unit["id"]] = unit
    missing = [i for i in base.units if i not in by_id]
    extra = [i for i in by_id if i not in base.units]
    if missing:
        errors.append("Units from the ruleset are missing: " + _list_ids(missing))
    if extra:
        errors.append("Units not in the ruleset: " + _list_ids(extra))

    def edge_key(source: Any, target: Any, branch: Any) -> str:
        return f"{source} > {target} [{branch or ''}]"

    file_edges = [edge_key(e.get("from"), e.get("to"), e.get("branch")) if isinstance(e, dict) else edge_key(None, None, None) for e in document["edges"]] if isinstance(document.get("edges"), list) else None
    want_edges = [edge_key(e["from"], e["to"], e["label"]) for e in base.edges]
    if file_edges is None or len(file_edges) != len(want_edges) or any(k not in file_edges for k in want_edges):
        errors.append("edges differ from the unit graph rebuilt from the ruleset")
    chain_key = lambda c: " > ".join(map(str, c)) if isinstance(c, list) else "?"  # noqa: E731
    file_chains = [chain_key(c) for c in document["chains"]] if isinstance(document.get("chains"), list) else None
    want_chains = [chain_key(c) for c in base.chains]
    if file_chains is None or len(file_chains) != len(want_chains) or any(k not in file_chains for k in want_chains):
        errors.append("chains differ from the unit graph rebuilt from the ruleset")
    if errors:
        return errors

    for unit in by_id.values():
        decide = base.units[unit["id"]]["kind"] == "decide"
        category = unit.get("category")
        if (category != "decide") if decide else (category not in ("observe", "process")):
            errors.append(f"{unit['id']}: invalid category: {category!r}")
        if not isinstance(unit.get("llm_required"), bool):
            errors.append(f"{unit['id']} is missing llm_required")
        if not isinstance(unit.get("memory_fields"), list):
            errors.append(f"{unit['id']} is missing memory_fields")
        else:
            for item in unit["memory_fields"]:
                ok = (
                    isinstance(item, dict)
                    and _is_str(item.get("name"))
                    and item.get("type") in MEMORY_TYPES
                    and _is_str(item.get("definition"))
                    and _is_str(item.get("scope"))
                    and item.get("scope_kind") in SCOPE_KINDS
                    and isinstance(item.get("consumers"), list)
                    and all(_is_str(c) for c in item["consumers"])
                )
                if not ok:
                    name = f" {item['name']}" if isinstance(item, dict) and item.get("name") else ""
                    errors.append(f"{unit['id']} has an incomplete memory_fields item{name}")
        if decide:
            before = len(errors)
            _check_expr(unit.get("expr"), unit["id"], errors)
            if len(errors) == before:
                want = ",".join(sorted(set(leaves_of(base.units[unit["id"]]["cond"]))))
                got = ",".join(sorted(set(_expr_leaf_ids(unit["expr"], []))))
                if want != got:
                    errors.append(f"{unit['id']}: expr leaves differ from the condition in relations.json")
        else:
            if not isinstance(unit.get("tools"), list) or not all(_is_str(t) for t in unit["tools"]):
                errors.append(f"{unit['id']} is missing tools")
            if not isinstance(unit.get("speak_to_user"), bool):
                errors.append(f"{unit['id']} is missing speak_to_user")
    return errors


def stale_features(document: dict[str, Any], graph: Graph) -> dict[str, str] | None:
    """Step 2.2: the stored raw φ values must equal the recomputed ones; the recomputed values are always the ones used."""

    units = document["units"]
    if not any("features" in u for u in units):
        return {"level": "info", "text": "unit_graph.json has no features; φ was recomputed from the unit fields"}
    diffs: list[str] = []
    for stored_unit in units:
        raw = raw_features(graph.units[stored_unit["id"]])
        stored = stored_unit.get("features")
        if not isinstance(stored, dict):
            diffs.append(f"{stored_unit['id']} has no features")
            continue
        for key in DECIDE_PHI if graph.units[stored_unit["id"]]["kind"] == "decide" else RULE_PHI:
            value = stored.get(key)
            try:
                number = float(0 if value is None else value)
            except (TypeError, ValueError):
                number = float("nan")
            if not abs(number - raw[key]) < 1e-9:
                diffs.append(f"{stored_unit['id']}.{key} file={value} computed={raw[key]}")
    if not diffs:
        return None
    more = f" and {len(diffs) - 3} more" if len(diffs) > 3 else ""
    return {"level": "warn", "text": f"The features in unit_graph.json are stale ({'; '.join(diffs[:3])}{more}); recomputed from the unit fields"}


def partition_from_node_json(document: Any, graph: Graph) -> tuple[list[str], list[list[list[str]]] | None]:
    """node.json -> a partition of the chains as unit ids; returns (errors, partition)."""

    errors: list[str] = []
    if not isinstance(document, dict) or not isinstance(document.get("nodes"), list):
        return ["Missing nodes list"], None
    owner: dict[str, int] = {}
    lists: list[list[str]] = []
    for i, node in enumerate(document["nodes"]):
        valid = isinstance(node, dict) and isinstance(node.get("rule_ids"), list) and all(_is_str(r) for r in node["rule_ids"]) and (node.get("decide") is None or _is_str(node["decide"]))
        if not valid:
            errors.append(f"Node {i + 1} has an invalid format")
            lists.append([])
            continue
        ids = [*node["rule_ids"], node["decide"]] if node.get("decide") else list(node["rule_ids"])
        lists.append(ids)
        for unit_id in ids:
            if unit_id not in graph.units:
                errors.append(f"node {node.get('node_id')} contains unit {unit_id} which is not in the ruleset")
            elif unit_id in owner:
                errors.append(f"{unit_id} appears in several nodes")
            else:
                owner[unit_id] = i
    if errors:
        return errors, None
    used: set[int] = set()
    partition: list[list[list[str]]] = []
    for chain in graph.chains:
        groups: list[tuple[int, list[str]]] = []
        for unit_id in chain:
            index = owner.get(unit_id)
            if index is None:
                errors.append(f"{unit_id} is not in any node")
                continue
            if groups and groups[-1][0] == index:
                groups[-1][1].append(unit_id)
            else:
                groups.append((index, [unit_id]))
        for index, ids in groups:
            name = document["nodes"][index].get("node_id")
            if index in used:
                errors.append(f"The units of node {name} are not contiguous in the chain")
            used.add(index)
            if ids != lists[index]:
                errors.append(f"The unit range or order of node {name} does not match the chain")
        partition.append([ids for _, ids in groups])
    return errors, partition


def read_params(raw: Any) -> dict[str, float] | None:
    """params.json -> the slider values, or None when it is not usable."""

    if not isinstance(raw, dict):
        return None
    load = raw.get("load_degradation")
    values = {"aM": raw.get("a_M"), "c": raw.get("difficulty_scale"), "k": load.get("k") if isinstance(load, dict) else None, "tau": raw.get("tau"), "lam": raw.get("lambda"), "mu": raw.get("mu")}
    for value in values.values():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
            return None
    return values  # type: ignore[return-value]


def load_artifacts(dataset: dict[str, Any], flow: Flow, with_node_json: bool = True) -> Readiness:
    """Checks the result files in `dataset` (unit_graph, node_json, params) against the ruleset; never raises."""

    ready = Readiness()
    if dataset.get("params") is not None:
        ready.params = read_params(dataset["params"])
        if ready.params is None:
            ready.add("warn", "params.json has an invalid format; default parameters were used")
    document = dataset.get("unit_graph")
    if document is None:
        if dataset.get("node_json") is not None:
            ready.add("warn", 'node.json is present but unit_graph.json is missing: the unit fields cannot be checked; click "Confirm ruleset and compute"')
        return ready
    try:
        base = build_graph(flow, stub_fields(flow))
        bad = check_unit_graph(document, base)
        if not bad:
            fields = read_fields(document)
            graph = build_graph(flow, fields)
            bad = [e for e in graph.errors if e not in set(base.errors)]
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        bad = [f"could not be processed ({type(error).__name__}: {error})"]
    if bad:
        for text in bad[:6]:
            ready.add("error", f"unit_graph.json: {text}")
        if len(bad) > 6:
            ready.add("error", f"{len(bad) - 6} more problem(s)")
        ready.add("info", "unit_graph.json failed the checks and will not be used")
        return ready
    stale = stale_features(document, graph)
    if stale:
        ready.add(stale["level"], stale["text"])
    ready.level = 1
    ready.fields = fields

    if dataset.get("node_json") is None or not with_node_json:
        return ready
    errors, partition = partition_from_node_json(dataset["node_json"], graph)
    structural = errors
    done = None
    if not errors and partition is not None:
        done = run(dataset, fields, ready.params, None, partition)
        structural = done.valid
    if structural:
        ready.add("warn", f"node.json is not a valid node partition ({'; '.join(structural[:2])}); nodes were recomputed")
        return ready
    stored = {(n["rule_ids"][0] if n["rule_ids"] else n["decide"]): n for n in dataset["node_json"]["nodes"]}
    p_diff = id_diff = 0
    for node in done.nodes:
        entry = stored[node.units[0]["id"]]
        p_node = entry.get("p_node")
        if isinstance(p_node, bool) or not isinstance(p_node, (int, float)) or abs(p_node - round4(node.ev["p"])) > P_NODE_TOLERANCE:
            p_diff += 1
        if entry.get("node_id") != node.nid:
            id_diff += 1
    if p_diff:
        ready.add("warn", f"node.json has {p_diff} node(s) whose p_node differs from the current parameters; the page shows the recomputed values")
    if id_diff:
        ready.add("warn", "The node_id values in node.json differ from the renumbered ones; the page uses the renumbered ids")
    ready.level = 2
    ready.partition_ids = partition
    return ready


def prepare(
    dataset: dict[str, Any],
    params: dict[str, Any] | None = None,
    edits: dict[str, Any] | None = None,
    use_saved_partition: bool = True,
) -> tuple[int, list[dict[str, Any]], Run | None]:
    """Steps 1-5 from the ruleset and the unit_graph.json it carries (no LLM): (readiness level, findings, run).

    Level 0 (no usable unit_graph.json) has no run. With a valid node.json the partition is taken from it while `use_saved_partition`
    holds and nothing was edited, i.e. while the page still shows what was loaded.
    """

    validation = check_dataset(dataset)
    clean_params(params)
    flow = flow_data(dataset)
    ready = load_artifacts(dataset, flow, with_node_json=use_saved_partition)
    findings = [*validation, *ready.findings]
    if ready.level == 0 or ready.fields is None:
        return 0, findings, None
    use = params if params is not None else ready.params
    partition = ready.partition_ids if ready.level == 2 and use_saved_partition and not edits else None
    return ready.level, findings, run(dataset, ready.fields, use, edits, partition)


def compute_from_files(
    dataset: dict[str, Any],
    params: dict[str, Any] | None = None,
    edits: dict[str, Any] | None = None,
    use_saved_partition: bool = True,
) -> Outcome:
    level, findings, done = prepare(dataset, params, edits, use_saved_partition)
    document = dataset.get("unit_graph")
    features_extracted = bool(document.get("features_extracted", True)) if isinstance(document, dict) else True
    result = result_of(done) if done else None
    if result is not None:
        result["features_extracted"] = features_extracted
    return Outcome(level, findings, result, features_extracted)


def build_from_ruleset(dataset: dict[str, Any], params: dict[str, Any] | None = None) -> Run:
    """Steps 1-5 from the ruleset alone (no unit_graph.json, no LLM): stub step 2.1 fields, for the graph-only preview."""

    flow = flow_data(dataset)
    return run(dataset, stub_fields(flow), params, None, None)
