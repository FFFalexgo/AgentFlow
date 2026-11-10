"""Node-level lifecycle hooks for paystub_standard: no_llm calc-rule nodes.

Several decide nodes (e.g. current_gross_pay_decide) select `calculable` vs
`skip` purely by checking whether one document_fields value is blank — no
html_table reading or judgment involved — so a single pre_node hook can
answer all of them deterministically.

The calc-skip process nodes that those decide nodes route to (e.g.
current_gross_pay_skip) are equally deterministic: each one always emits
the same fixed verification shape, differing only in which rule text it
carries and whether `stated` is forced blank or copied verbatim from one
document_fields value. A second pre_node hook answers all of them too.
"""

from executor.hook.hook import HookResult, HookResultWithDecision, NodeHook, build_hook_result_model
from executor.utils import format_hook_id
from executor.workspace.workspace import ExecutionWorkspace

# Which document_fields key each no_llm decide node's branch depends on.
_BLANK_FIELD_BY_NODE = {
    "current_gross_pay_decide": "Current_Gross_Pay",
    "ytd_gross_pay_decide": "YTD_Gross_Pay",
    "current_net_pay_decide": "Current_Net_Pay",
    "ytd_net_pay_decide": "YTD_Net_Pay",
}

# Each no_llm calc-skip node's rule text, plus the document_fields key to
# copy verbatim into `stated` (None means `stated` is always "").
_SKIP_SPEC_BY_NODE = {
    "current_base_pay_skip_a": {
        "rule": "The current base pay should equal rate * hours.",
        "stated_field": None,
    },
    "current_base_pay_skip_b": {
        "rule": "The current base pay should equal rate * hours.",
        "stated_field": "Current_Regular_Pay",
    },
    "current_gross_pay_skip": {
        "rule": "The current gross pay should equal the sum of all current earnings items.",
        "stated_field": None,
    },
    "ytd_gross_pay_skip": {
        "rule": "The YTD gross pay should equal the sum of all YTD earnings items.",
        "stated_field": None,
    },
    "current_total_deductions_skip": {
        "rule": "The current total deductions should equal the sum of all current deduction items.",
        "stated_field": "Current_Total_Deductions",
    },
    "ytd_total_deductions_skip": {
        "rule": "The YTD total deductions should equal the sum of all YTD deduction items.",
        "stated_field": "YTD_Total_Deductions",
    },
    "current_net_pay_skip": {
        "rule": "The current net pay should equal current gross pay - all separately printed deduction category totals.",
        "stated_field": None,
    },
    "ytd_net_pay_skip": {
        "rule": "The YTD net pay should equal YTD gross pay - YTD total deductions.",
        "stated_field": None,
    },
}


class DecideCalcPatternHook(NodeHook):
    """Select `calculable`/`skip` from one document_fields value's blankness."""

    def attempt(self) -> HookResultWithDecision:
        field_name = _BLANK_FIELD_BY_NODE[self.node_id]
        value = str(_document_fields(self.workspace).get(field_name, "")).strip()
        decision = "calculable" if value else "skip"
        return HookResultWithDecision(
            summary=f"document_fields.{field_name} is {'present' if value else 'blank'}.",
            decision=decision,
        )


class ProcessCalcSkipHook(NodeHook):
    """Emit the fixed verification result for a no_llm calc-skip process node.

    Every calc-skip node always reports calculation: "", valid: null, and
    *sources: {} — the preceding decide node has already settled that the
    check cannot run. The only thing that varies is the rule text and
    whether `stated` stays blank or copies one document_fields value
    verbatim; `_SKIP_SPEC_BY_NODE` carries that per-node difference.
    """

    def attempt(self) -> HookResult:
        spec = _SKIP_SPEC_BY_NODE[self.node_id]
        stated_field = spec["stated_field"]
        stated = (
            str(_document_fields(self.workspace).get(stated_field, "")).strip()
            if stated_field
            else ""
        )
        structured_result = {
            "verification": {
                "calculation": "",
                "stated": stated,
                "valid": None,
                "*sources": {},
            },
            "rule": spec["rule"],
        }
        result_model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        return result_model(
            summary=f"Recorded the skip result for {self.node_id}.",
            structured_result=structured_result,
        )


def _document_fields(workspace: ExecutionWorkspace) -> dict:
    """Return the pre-run hook's document_fields value, or {} when absent."""

    document = workspace.memory_store.read()
    variable = document.predefined_variables.get("document_fields")
    value = variable.value if variable else None
    return value if isinstance(value, dict) else {}
