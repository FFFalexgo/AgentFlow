"""Schema tests for the policy2graph authoring-plan contract.

These tests confirm the closed JSON Schema accepts a well-formed authoring plan
and rejects missing source coverage, bad candidate-to-node mappings, unsupported
fields, and violations of the baked-in executor topology guardrails.
"""

import copy
import json
from pathlib import Path
from typing import Any, Callable

import pytest
from jsonschema import Draft202012Validator

_HERE = Path(__file__).resolve().parent
_SCHEMA_PATH = _HERE.parent / "policy2graph" / "references" / "authoring-plan.schema.json"
_VALID_PATH = _HERE / "fixtures" / "authoring_plan" / "valid.json"


def _load_json(path: Path) -> dict[str, Any]:
    """Load one JSON object from disk.

    Purpose: read a UTF-8 JSON file into a dictionary.
    Inputs:
    - path (Path): file to read.
    Outputs:
    - dict[str, Any]: the parsed JSON object.
    Typical response: {"plan_metadata": {...}, "target_nodes": [...], ...}.
    """

    return json.loads(path.read_text(encoding="utf-8"))


def _validator() -> Draft202012Validator:
    """Build a validator bound to the authoring-plan schema.

    Purpose: construct a Draft 2020-12 validator for the authoring-plan schema.
    Inputs: none.
    Outputs:
    - Draft202012Validator: validator for authoring plans.
    Typical response: a validator whose iter_errors yields schema violations.
    """

    return Draft202012Validator(_load_json(_SCHEMA_PATH))


def _valid_plan() -> dict[str, Any]:
    """Return a fresh deep copy of the valid authoring-plan fixture.

    Purpose: provide an isolated valid plan for mutation in negative tests.
    Inputs: none.
    Outputs:
    - dict[str, Any]: a deep-copied valid plan.
    Typical response: the full valid plan object with review_status "generated".
    """

    return copy.deepcopy(_load_json(_VALID_PATH))


def _target_node(plan: dict[str, Any], node_id: str) -> dict[str, Any]:
    """Return the target node with the given id.

    Purpose: locate one target node inside a plan for mutation.
    Inputs:
    - plan (dict): an authoring plan.
    - node_id (str): the target node id to find.
    Outputs:
    - dict[str, Any]: the matching target-node object.
    Typical response: the "decide_eligibility" node dictionary.
    """

    return next(node for node in plan["target_nodes"] if node["node_id"] == node_id)


def _mutate_unsupported_field(plan: dict[str, Any]) -> dict[str, Any]:
    """Add an unsupported top-level field."""

    plan["unexpected"] = True
    return plan


def _mutate_missing_disposition(plan: dict[str, Any]) -> dict[str, Any]:
    """Remove a required source-item disposition."""

    del plan["source_items"][0]["disposition"]
    return plan


def _mutate_excluded_without_reason(plan: dict[str, Any]) -> dict[str, Any]:
    """Mark a source item excluded without a reason."""

    plan["source_items"][0]["disposition"] = "excluded"
    return plan


def _mutate_target_without_source_item(plan: dict[str, Any]) -> dict[str, Any]:
    """Empty a target node's source-item mapping."""

    _target_node(plan, "check_document")["source_item_ids"] = []
    return plan


def _mutate_decide_with_next(plan: dict[str, Any]) -> dict[str, Any]:
    """Give a Decide node a top-level next in addition to branches."""

    _target_node(plan, "decide_eligibility")["next"] = []
    return plan


def _mutate_decide_single_branch(plan: dict[str, Any]) -> dict[str, Any]:
    """Reduce a Decide node to a single outcome key."""

    node = _target_node(plan, "decide_eligibility")
    node["branches"] = {"pass": node["branches"]["pass"]}
    return plan


def _mutate_fan_out_next(plan: dict[str, Any]) -> dict[str, Any]:
    """Give an Observe node two successors."""

    _target_node(plan, "check_document")["next"] = ["decide_eligibility", "check_document"]
    return plan


def _mutate_static_without_value(plan: dict[str, Any]) -> dict[str, Any]:
    """Remove the value from a static memory variable."""

    del plan["memory_variables"][0]["value"]
    return plan


def _mutate_variable_without_type(plan: dict[str, Any]) -> dict[str, Any]:
    """Remove the declared type from a memory variable."""

    del plan["memory_variables"][0]["type"]
    return plan


def _mutate_static_with_non_string_type(plan: dict[str, Any]) -> dict[str, Any]:
    """Declare a static memory variable, whose value is a string, as an int."""

    plan["memory_variables"][0]["type"] = "int"
    return plan


_INVALID_CASES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "unsupported_field": _mutate_unsupported_field,
    "missing_disposition": _mutate_missing_disposition,
    "excluded_without_reason": _mutate_excluded_without_reason,
    "target_without_source_item": _mutate_target_without_source_item,
    "decide_with_next": _mutate_decide_with_next,
    "decide_single_branch": _mutate_decide_single_branch,
    "fan_out_next": _mutate_fan_out_next,
    "static_without_value": _mutate_static_without_value,
    "variable_without_type": _mutate_variable_without_type,
    "static_with_non_string_type": _mutate_static_with_non_string_type,
}


def test_valid_plan_passes() -> None:
    """The valid fixture produces no schema errors.

    Purpose: confirm a well-formed authoring plan validates cleanly.
    Inputs: none.
    Outputs: none; asserts there are no validation errors.
    Typical response: passes with an empty error list.
    """

    errors = list(_validator().iter_errors(_load_json(_VALID_PATH)))
    assert errors == []


@pytest.mark.parametrize("case", sorted(_INVALID_CASES))
def test_invalid_plan_rejected(case: str) -> None:
    """Each mutated plan produces at least one schema error.

    Purpose: confirm the schema rejects each known violation.
    Inputs:
    - case (str): the name of the invalid mutation to apply.
    Outputs: none; asserts at least one validation error.
    Typical response: passes because the mutated plan is invalid.
    """

    plan = _INVALID_CASES[case](_valid_plan())
    errors = list(_validator().iter_errors(plan))
    assert errors, f"expected schema errors for case {case!r}"
