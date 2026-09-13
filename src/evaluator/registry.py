"""Load a user-registered Evaluator subclass without scanning benchmark packages."""

import importlib
import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

from evaluator.evaluator import Evaluator

DEFAULT_REGISTRY = Path(__file__).resolve().parents[2] / "benchmark/configs/benchmarks.toml"
RegistrationName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class BenchmarkRegistration(BaseModel):
    """A trusted module:class reference; only load() imports its Python code."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    evaluator: str = Field(pattern=r"^[a-zA-Z_]\w*(\.[a-zA-Z_]\w*)*:[a-zA-Z_]\w*$")

    def load(self) -> type[Evaluator]:
        """Import the selected class and require the shared Evaluator contract."""
        module_name, class_name = self.evaluator.split(":")
        cls = getattr(importlib.import_module(module_name), class_name, None)
        if not isinstance(cls, type) or not issubclass(cls, Evaluator) or cls is Evaluator:
            raise ValueError(f"{self.evaluator} must name an Evaluator subclass.")
        return cls


def load_registry(path: str | Path = DEFAULT_REGISTRY) -> dict[str, BenchmarkRegistration]:
    """Validate TOML registrations without importing any benchmark integration."""
    entries = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return TypeAdapter(dict[RegistrationName, BenchmarkRegistration]).validate_python(entries)
