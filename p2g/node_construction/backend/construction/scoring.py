"""Steps 2.2, 3 and 4 of the node-construction flow: the φ features, the unit score b, node probability p, and the chain merge (dp/partition)."""

from __future__ import annotations

import math
from typing import Any

from construction.graph_builder import Flow, Graph, via_text

PHI = [
    "llm_required",
    "update_memory",
    "env_operand_count",
    "memory_operand_count",
    "condition_count",
    "branches",
    "nesting_depth",
    "speak_to_user",
    "tool_count",
]
# The φ features that apply to each unit kind; the others are written as 0.
RULE_PHI = ["llm_required", "update_memory", "speak_to_user", "tool_count"]
DECIDE_PHI = ["llm_required", "update_memory", "env_operand_count", "memory_operand_count", "condition_count", "branches", "nesting_depth"]
W = 1 / len(PHI)
LOAD_DIMENSIONS = 5  # characters, units, code units in the prompt, update_memory units, internal dependencies
U_W = 1 / LOAD_DIMENSIONS
DEFAULT_PARAMS = {"aM": 5, "c": 4, "k": 5, "tau": 0.8, "lam": 0.1, "mu": 0.3}
NO_LLM_TEXT = "(llm_required is false for every unit: no_llm, executed directly by a script, no prompt needed)"


def utf16_len(text: str) -> int:
    """String length as JavaScript counts it (UTF-16 code units), so prompt sizes match the earlier front-end numbers."""
    return len(text.encode("utf-16-le")) // 2


def sigmoid(x: float) -> float:
    try:
        return 1 / (1 + math.exp(-x))
    except OverflowError:
        return 0.0


def raw_features(unit: dict[str, Any]) -> dict[str, int]:
    """Step 2.2: the raw φ values of one unit (booleans as 0/1, counts as integers)."""

    decide = unit["kind"] == "decide"
    return {
        "llm_required": int(bool(unit["llm_required"])),
        "update_memory": int(bool(unit["update_memory"])),
        "env_operand_count": unit["env_operand_count"] if decide else 0,
        "memory_operand_count": unit["memory_operand_count"] if decide else 0,
        "condition_count": unit["condition_count"] if decide else 0,
        "branches": unit["nbranch"] if decide else 0,
        "nesting_depth": unit["nesting_depth"] if decide else 0,
        "speak_to_user": 0 if decide else int(bool(unit["speak_to_user"])),
        "tool_count": 0 if decide else unit["tool_count"],
    }


def maxima(features: dict[str, dict[str, int]], graph: Graph) -> dict[str, int]:
    """The ruleset maximum of each count feature (Decide units for the Decide counts, Rule units for tool_count)."""

    result = dict.fromkeys(("condition_count", "memory_operand_count", "env_operand_count", "branches", "nesting_depth", "tool_count"), 0)
    for unit in graph.units.values():
        row = features[unit["id"]]
        keys = DECIDE_PHI if unit["kind"] == "decide" else ("tool_count",)
        for key in keys:
            if key in result:
                result[key] = max(result[key], row[key])
    return result


def normalise(row: dict[str, int], mx: dict[str, int]) -> dict[str, float]:
    """Divide each count by the ruleset maximum (0 when the maximum is 0); the 0/1 flags stay as they are."""

    return {key: (row[key] / mx[key] if mx[key] else 0) if key in mx else row[key] for key in PHI}


def render_node(units: list[dict[str, Any]], graph: Graph, flow: Flow) -> str:
    lines = ["You are responsible for executing the following step of the policy.", ""]
    infos: list[str] = []
    for unit in units:
        for info_id in unit["info"]:
            if info_id not in infos:
                infos.append(info_id)
    if infos:
        lines.append("Background:")
        lines.extend(f"- {flow.info[i]}" for i in infos)
        lines.append("")
    rules = [u for u in units if u["kind"] == "rule"]
    if rules:
        lines.append("Execute in order:")
        lines.extend(f"{i + 1}. {u['text']}" for i, u in enumerate(rules))
        lines.append("")
    for decide in (u for u in units if u["kind"] == "decide"):
        lines.append(f"Then decide: {via_text(decide['cond'], graph.cm)}")
        for branch in decide["branches"]:
            target = graph.units.get(branch["to"])
            label = branch["label"] if branch["label"] is not None else ""
            lines.append(f"- {label} → {target['text'] if target and target['kind'] == 'rule' else branch['to']}")
    return "\n".join(lines)


class Scorer:
    """The ruleset-wide totals of step 3 and the node probability p (cached per run)."""

    def __init__(self, graph: Graph, flow: Flow, params: dict[str, float]) -> None:
        self.graph, self.flow, self.params = graph, flow, params
        units = list(graph.units.values())
        self.features = {u["id"]: raw_features(u) for u in units}
        self.mx = maxima(self.features, graph)
        self.phi = {uid: normalise(row, self.mx) for uid, row in self.features.items()}
        self.b = {}
        for uid, row in self.phi.items():
            total = 0.0
            for key in PHI:
                total = total + W * row[key]
            self.b[uid] = total
        info_ids = dict.fromkeys(i for u in units for i in u["info"])
        self.info_total = sum(utf16_len(flow.info[i]) for i in info_ids)
        self.total_chars = utf16_len(render_node(units, graph, flow))
        self.total_units = len(units)
        self.total_code = sum(1 for u in units if not u["llm_required"])
        self.total_mem = sum(1 for u in units if u["update_memory"])
        self.total_deps = sum(1 for u in units if u["kind"] == "decide" for src in u["mem_srcs"] if src in graph.units)
        self._cache: dict[str, dict[str, Any]] = {}

    @property
    def totals(self) -> dict[str, Any]:
        return {
            "infoTotal": self.info_total,
            "mx": self.mx,
            "totalChars": self.total_chars,
            "totalUnits": self.total_units,
            "totalCode": self.total_code,
            "totalMem": self.total_mem,
            "totalDeps": self.total_deps,
        }

    @staticmethod
    def split(units: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """A node = pre hook + LLM span + post hook; hooks are the leading / trailing runs of llm_required=false units (scripts, p = 1)."""

        lo = 0
        while lo < len(units) and not units[lo]["llm_required"]:
            lo += 1
        if lo == len(units):
            return units, [], []
        hi = len(units)
        while not units[hi - 1]["llm_required"]:
            hi -= 1
        return units[:lo], units[lo:hi], units[hi:]

    def evaluate(self, units: list[dict[str, Any]]) -> dict[str, Any]:
        p = self.params
        key = "|".join(u["id"] for u in units) + "#" + ",".join(str(p[k]) for k in ("aM", "c", "k"))
        if key in self._cache:
            return self._cache[key]
        pre, span, post = self.split(units)
        hooks = {"pre": len(pre), "post": len(post)}
        if not span:
            result = {
                "p": 1,
                "noLLM": True,
                "chars": 0,
                "infoIds": [],
                "infoChars": 0,
                "L": [0, 0, 0, 0, 0],
                "raw": [0, 0, 0, 0, 0],
                "g": 0,
                "ps": [1 for _ in units],
                "text": NO_LLM_TEXT,
                **hooks,
            }
        else:
            text = render_node(span, self.graph, self.flow)
            ids = {u["id"] for u in span}
            raw = [
                utf16_len(text),
                len(span),
                sum(1 for u in span if not u["llm_required"]),
                sum(1 for u in span if u["update_memory"]),
                sum(sum(1 for x in u["mem_srcs"] if x in ids) for u in span if u["kind"] == "decide"),
            ]
            totals = [self.total_chars, self.total_units, self.total_code, self.total_mem, self.total_deps]
            load = [v / totals[i] if totals[i] else 0 for i, v in enumerate(raw)]
            g_sum = 0.0
            for v in load:
                g_sum = g_sum + U_W * v
            g = p["k"] * g_sum
            ps = [sigmoid(p["aM"] - p["c"] * self.b[u["id"]] - g) if u["id"] in ids else 1 for u in units]
            product = 1.0
            for value in ps:
                product = product * value
            info_ids = list(dict.fromkeys(i for u in span for i in u["info"]))
            result = {
                "p": product,
                "noLLM": False,
                "chars": raw[0],
                "infoIds": info_ids,
                "infoChars": sum(utf16_len(self.flow.info[i]) for i in info_ids),
                "L": load,
                "raw": raw,
                "g": g,
                "ps": ps,
                "text": text,
                **hooks,
            }
        self._cache[key] = result
        return result


def dp(scorer: Scorer, chain: list[str], lam: float) -> list[list[dict[str, Any]]]:
    """Step 4 on one chain: the cheapest split into nodes."""

    units = [scorer.graph.units[i] for i in chain]
    n = len(units)
    best = [0.0] + [math.inf] * n
    origin = [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(j - 1, -1, -1):
            segment = units[i:j]
            # every unit except the last must be extendable
            if any(u["tool_count"] > 0 or u["kind"] == "decide" for u in segment[:-1]):
                continue
            result = scorer.evaluate(segment)
            if len(segment) > 1 and result["p"] < scorer.params["tau"]:
                continue
            cost = best[i] + (-math.log(max(result["p"], 1e-12))) + lam
            cost = cost + (scorer.params["mu"] * result["infoChars"] / scorer.info_total if scorer.info_total else 0)
            if cost < best[j]:
                best[j] = cost
                origin[j] = i
    segments: list[list[dict[str, Any]]] = []
    j = n
    while j > 0:
        segments.insert(0, units[origin[j] : j])
        j = origin[j]
    return segments


def partition(scorer: Scorer, lam: float) -> list[list[list[dict[str, Any]]]]:
    return [dp(scorer, chain, lam) for chain in scorer.graph.chains]
