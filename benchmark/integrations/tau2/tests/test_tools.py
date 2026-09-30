"""Offline checks of real domain functions, state isolation, and discovery."""

import ast
import inspect
import os
import subprocess
import sys
from pathlib import Path

import pytest
from evaluator.tools import build_base_tool
from pydantic import BaseModel, JsonValue, ValidationError

from ..dataset import _DEFAULT_DATASET_ROOT, load_tasks
from ..provider import initialize_state
from ..tools import SOURCE_ROOT, discover_tools, get_tool_class
from tau2.domains.telecom.sync import sync_telecom
from tau2.environment.toolkit import ToolType, is_tool
from tau2.utils.pydantic_utils import update_pydantic_model_with_dict


@pytest.mark.parametrize("domain,role", [("retail", "agent"), ("telecom", "agent"), ("telecom", "simulator")])
def test_discovery_preserves_roles_and_source_markers(domain, role):
    task = load_tasks(domain)[0]
    instance = initialize_state(task, _DEFAULT_DATASET_ROOT)[role]
    found = discover_tools(instance)
    assert all(not t.name.startswith("assert_") and not t.name.startswith("set_user_") for t in found)
    assert all(t.args_schema and t.description for t in found)
    assert get_tool_class("retail", "simulator") is None
    source = SOURCE_ROOT / "tau2/domains" / domain / ("user_tools.py" if role == "simulator" else "tools.py")
    assert Path(inspect.getfile(type(instance))).resolve() == source
    assert all(Path(t.func.__code__.co_filename).resolve() == source for t in found)
    nodes = ast.walk(ast.parse(source.read_text(encoding="utf-8")))
    names = {node.name for node in nodes if isinstance(node, ast.FunctionDef) and any(isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id == "is_tool" for d in node.decorator_list)}
    assert names == {t.name for t in found}


def test_new_marked_method_is_automatically_bound():
    class Example:
        def __init__(self):
            self.value = 0

        @property
        def unrelated(self):
            raise AssertionError("Do not evaluate properties")

        @is_tool(ToolType.WRITE)
        def add(self, value: int = 2) -> int:
            """Add a value.

            Args:
                value: Number to add.
            """
            self.value += value
            return self.value

        def helper(self):
            pass

    instance = Example()
    found = discover_tools(instance)
    assert [t.name for t in found] == ["add"]
    assert build_base_tool(found[0]).invoke({}) == 2
    assert instance.value == 2


@pytest.mark.parametrize("remaining,expected", [(1, False), (0, True), (-1, True)])
def test_telecom_sync_preserves_allowance_boundary_and_device_settings(remaining, expected):
    from tau2.domains.telecom.data_model import LineStatus

    objects = initialize_state(load_tasks("telecom")[8], _DEFAULT_DATASET_ROOT)
    account, customer = objects["agent"], objects["simulator"]
    line = account._get_line_by_phone(customer.surroundings.phone_number)
    plan = account._get_plan_by_id(line.plan_id)
    line.status = LineStatus.SUSPENDED
    line.roaming_enabled = True
    line.data_refueling_gb = 5
    line.data_used_gb = plan.data_limit_gb + 5 - remaining
    device = customer.device.model_dump()

    sync_telecom(account, customer)

    assert customer.surroundings.line_active is False
    assert customer.surroundings.roaming_allowed is True
    assert customer.surroundings.mobile_data_usage_exceeded is expected
    assert customer.device.model_dump() == device


def test_telecom_sync_without_scenario_phone_is_noop():
    objects = initialize_state(load_tasks("telecom")[8], _DEFAULT_DATASET_ROOT)
    account, customer = objects["agent"], objects["simulator"]
    customer.surroundings.phone_number = None
    before = account.db.model_dump(), customer.db.model_dump()
    sync_telecom(account, customer)
    assert (account.db.model_dump(), customer.db.model_dump()) == before


@pytest.mark.parametrize("patch_key,patch", [
    ("agent_data", {"invalid_database_field": 1}),
    ("user_data", {"device": {"network_mode_preference": "invalid"}}),
])
def test_domain_setup_rejects_invalid_patches(patch_key, patch):
    from dataclasses import replace
    task = load_tasks("telecom")[8]
    initial = dict(task.raw["initial_state"])
    initial["initialization_data"] = {patch_key: patch}
    task = replace(task, raw={**task.raw, "initial_state": initial})
    with pytest.raises(ValidationError):
        initialize_state(task, _DEFAULT_DATASET_ROOT)


def test_direct_domain_imports_exclude_tau2_runtime():
    root = Path(__file__).resolve().parents[4]
    # Importing domain data/tools must not pull in the tau2 runtime layer (runner,
    # orchestrator, agent, environments, evaluator, ...). We do not guard third-party
    # deps here: tau2.utils and tau2.environment eagerly import toml/yaml/addict/
    # deepdiff/loguru/docstring_parser, so any domain import legitimately loads them.
    script = """
import sys
from benchmark.integrations.tau2.dataset import _DEFAULT_DATASET_ROOT, load_tasks
from benchmark.integrations.tau2.provider import initialize_state
from benchmark.integrations.tau2.tools import discover_tools
from tau2.domains.telecom.sync import sync_telecom
assert sync_telecom.__module__ == 'tau2.domains.telecom.sync'
for domain in ('retail', 'telecom'):
    objects = initialize_state(load_tasks(domain)[0], _DEFAULT_DATASET_ROOT)
    for role, instance in objects.items():
        assert discover_tools(instance)
        filename = 'user_db.toml' if role == 'simulator' else 'db.toml' if domain == 'telecom' else 'db.json'
        type(instance.db).load(_DEFAULT_DATASET_ROOT / 'domains' / domain / filename)
    if domain == 'telecom':
        objects['simulator'].db.update_device({'data_saver_mode': True})
        assert objects['simulator'].device.data_saver_mode is True
excluded = ('tau2.runner', 'tau2.orchestrator', 'tau2.agent', 'tau2.user',
            'tau2.registry', 'tau2.environment.environment', 'tau2.utils.llm_utils',
            'tau2.domains.telecom.environment', 'tau2.domains.retail.environment',
            'tau2.voice', 'tau2.evaluator')
unexpected = [name for name in sys.modules if any(name == p or name.startswith(p + '.') for p in excluded)]
assert not unexpected, unexpected
"""
    completed = subprocess.run(
        [sys.executable, "-c", script], cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        capture_output=True, text=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stderr


def test_nested_patch_preserves_merge_and_input_ownership():
    class Fixture(BaseModel):
        data: dict[str, JsonValue]

    original = Fixture(data={
        "nested": {"keep": 1, "change": 2},
        "items": [{"old": True}], "nullable": "old",
    })
    patch = {"data": {
        "nested": {"change": 3}, "items": [{"new": True}], "nullable": None,
    }}
    updated = update_pydantic_model_with_dict(original, patch)
    assert updated.data == {
        "nested": {"keep": 1, "change": 3},
        "items": [{"new": True}], "nullable": None,
    }
    updated.data["nested"]["keep"] = 9
    updated.data["items"][0]["new"] = False
    assert original.data == {
        "nested": {"keep": 1, "change": 2},
        "items": [{"old": True}], "nullable": "old",
    }
    assert patch["data"]["items"] == [{"new": True}]


def test_source_vpn_connect_uses_shared_class_default():
    """Document tau2's real behavior: ``_connect_vpn`` aliases the shared class default.

    The vendored source stores ``default_vpn_details`` as a single class-level
    ``VpnDetails`` and assigns it by reference in ``_connect_vpn`` without copying,
    so a freshly connected phone points at that shared object. We assert the source
    contract as-is rather than modifying the tau2 package.
    """
    task = load_tasks("telecom")[8]
    left = initialize_state(task, _DEFAULT_DATASET_ROOT)["simulator"]
    right = initialize_state(task, _DEFAULT_DATASET_ROOT)["simulator"]
    left._connect_vpn()
    right._connect_vpn()
    # Connecting assigns the shared class default by reference on every instance.
    assert left.device.vpn_details is type(left).default_vpn_details
    assert right.device.vpn_details is type(right).default_vpn_details
    assert left.device.vpn_details is right.device.vpn_details


def test_telecom_nested_model_and_date_results_are_serialized():
    import json
    from evaluator.tools import serialize_tool_result
    objects = initialize_state(load_tasks("telecom")[8], _DEFAULT_DATASET_ROOT)
    account, customer = objects["agent"], objects["simulator"]
    person = account.get_customer_by_phone(customer.surroundings.phone_number)
    line = account._get_line_by_phone(customer.surroundings.phone_number)
    result = serialize_tool_result(account.suspend_line(person.customer_id, line.line_id, "Customer request"))
    data = json.loads(result)
    assert data["line"]["suspension_start_date"] == "2025-02-25"
    account.resume_line(person.customer_id, line.line_id)
    assert json.loads(result)["line"]["status"] == "Suspended"
    usage = json.loads(serialize_tool_result(account.get_data_usage(person.customer_id, line.line_id)))
    assert usage["cycle_end_date"] == "2025-02-28"
