"""Skip executor-dependent tests when the service runtime is not importable.

p2g/.venv is intentionally light. `compile`/`validate` import the executor from
../service/agentflow-agentcore-runtime, whose deps live in the service venv, so
run the full suite with `../service/.venv/bin/python -m pytest tests`.
"""

import importlib
import sys
from pathlib import Path

import pytest

_EXECUTOR_SRC = Path(__file__).resolve().parents[2] / "service" / "agentflow-agentcore-runtime"


def _executor_importable() -> bool:
    if str(_EXECUTOR_SRC) not in sys.path:
        sys.path.insert(0, str(_EXECUTOR_SRC))
    try:
        for module in ("executor.validation", "executor.graph", "executor.middleware.memory"):
            importlib.import_module(module)
    except ImportError:
        return False
    return True


EXECUTOR_AVAILABLE = _executor_importable()
_SKIP_REASON = "executor runtime deps not installed; run with ../service/.venv/bin/python"

# test_compile.py imports the executor at module level, so it cannot be collected without it.
collect_ignore = [] if EXECUTOR_AVAILABLE else ["test_compile.py"]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "requires_executor: needs the service executor runtime importable")
    if not EXECUTOR_AVAILABLE:
        print(f"p2g: skipping test_compile.py and requires_executor tests ({_SKIP_REASON})")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if EXECUTOR_AVAILABLE:
        return
    skip = pytest.mark.skip(reason=_SKIP_REASON)
    for item in items:
        if "requires_executor" in item.keywords:
            item.add_marker(skip)
