"""tau2 interface layer for the evaluator bridge.

Benchmark-specific code, outside `src/evaluator`. Depends on the core contracts
and the local tau2 dataset only — not on the tau2 Python package.
"""

from .dataset import Tau2Task, load_tasks
from .provider import Tau2Benchmark, Tau2Case, Tau2Config, Tau2PreparedCase
from .usersim import ChatModel, UserSimulator

__all__ = [
    "ChatModel",
    "Tau2Benchmark",
    "Tau2Case",
    "Tau2Config",
    "Tau2PreparedCase",
    "Tau2Task",
    "UserSimulator",
    "load_tasks",
]
