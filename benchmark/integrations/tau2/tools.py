"""Domain/role lookup and discovery of explicitly exposed business methods."""

import inspect
import os
import sys
from importlib import import_module
from pathlib import Path

from evaluator.tools import EvaluatorTool
from langchain_core.tools import create_schema_from_function


# Import the original source files directly; no copied modules or source rewriting.
SOURCE_ROOT = Path(os.environ.get(
    "TAU2_SOURCE_ROOT", Path(__file__).resolve().parents[2] / "dataset/tau2/src",
)).resolve()
if not (SOURCE_ROOT / "tau2/__init__.py").is_file():
    raise ValueError(f"Tau2 source package not found in {SOURCE_ROOT}")
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

TOOL_CLASSES = {
    "retail": {"agent": "tau2.domains.retail.tools:RetailTools"},
    "telecom": {
        "agent": "tau2.domains.telecom.tools:TelecomTools",
        "simulator": "tau2.domains.telecom.user_tools:TelecomUserTools",
    },
}


def get_tool_class(domain: str, role: str) -> type | None:
    """Return the concrete tool class for a supported domain and role."""
    if role not in {"agent", "simulator"}:
        raise ValueError(f"Unknown tool role: {role}")
    if domain not in TOOL_CLASSES:
        raise ValueError(f"Unsupported native domain: {domain}")
    target = TOOL_CLASSES[domain].get(role)
    if target is None:
        return None
    module, name = target.split(":")
    return getattr(import_module(module), name)


def discover_tools(instance: object) -> list[EvaluatorTool]:
    """Bind marked class methods without evaluating instance properties."""
    from tau2.environment.toolkit import TOOL_ATTR

    result = []
    for name, method in inspect.getmembers(type(instance), inspect.isfunction):
        if not getattr(method, TOOL_ATTR, False):
            continue
        bound = method.__get__(instance)
        schema = create_schema_from_function(name, bound, parse_docstring=True)
        result.append(EvaluatorTool(
            name=name,
            description=inspect.getdoc(method) or name,
            func=bound,
            args_schema=schema,
        ))
    return result
