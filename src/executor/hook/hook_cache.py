"""Load each hook class once per snapshot and reuse it."""

import importlib.util
import inspect
from pathlib import Path

from executor.hook.hook import Hook, HookError


def load_hook_class(
    snapshot_root: Path,
    class_reference: str,
    expected_base: type[Hook] = Hook,
) -> type[Hook]:
    """Load one concrete hook subclass from an audited source file."""

    path_text, _, symbol = class_reference.rpartition(":")
    path = snapshot_root / Path(*path_text.split("/"))
    if not path.is_file():
        raise HookError(
            "Hook source does not exist in the audit snapshot: "
            f"{path_text}"
        )

    module_name = f"_executor_hook_{symbol}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise HookError(f"Cannot load hook module: {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    candidate = getattr(module, symbol, None)
    if (
        not isinstance(candidate, type)
        or not issubclass(candidate, expected_base)
        or inspect.isabstract(candidate)
    ):
        raise HookError(
            f"Hook class reference must name a concrete "
            f"{expected_base.__name__} subclass: {class_reference}"
        )
    return candidate


class HookCache:
    """Cache hook classes by reference and expected base; instances stay per run."""

    def __init__(self, snapshot_root: Path) -> None:
        self._snapshot_root = snapshot_root
        self._cached_hook_classes: dict[tuple[str, type[Hook]], type[Hook]] = {}

    def get(self, class_reference: str, expected_base: type[Hook]) -> type[Hook]:
        """Return the hook class, loading it on first use; failed loads are not cached."""

        key = (class_reference, expected_base)
        if key not in self._cached_hook_classes:
            self._cached_hook_classes[key] = load_hook_class(
                self._snapshot_root, class_reference, expected_base=expected_base
            )
        return self._cached_hook_classes[key]
