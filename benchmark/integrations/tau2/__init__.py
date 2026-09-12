"""tau2 interface layer for the evaluator bridge.

Benchmark-specific code, outside `src/evaluator`. Depends on the core contracts
and the original tau2 domain source and data. Tau2 runtime orchestration is unused.
"""

from .dataset import Tau2Task, load_tasks
from .provider import Tau2Benchmark, Tau2Case, Tau2Config, Tau2PreparedCase
from .usersim import UserSimulator

__all__ = [
    "Tau2Benchmark",
    "Tau2Case",
    "Tau2Config",
    "Tau2PreparedCase",
    "Tau2Task",
    "UserSimulator",
    "load_tasks",
]
