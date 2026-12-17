"""Explicit aliases from legacy import paths to their policy2knowledge modules.

An alias returns the very module object of the new path (no second implementation), so classes keep one identity.
Used only by the legacy `p2g.rule_extraction` and `p2g.ontology` packages.
"""

from collections.abc import Mapping
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import sys
from types import ModuleType


class _Alias(importlib.abc.Loader):
    def __init__(self, target: str):
        self.target = target
        self.original: importlib.machinery.ModuleSpec | None = None

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType:
        module = importlib.import_module(self.target)
        self.original = module.__spec__
        return module

    def exec_module(self, module: ModuleType) -> None:
        """The target is already executed; the import system overwrote its spec with the alias spec, so put it back."""
        module.__spec__ = self.original


class _Finder(importlib.abc.MetaPathFinder):
    def __init__(self, exact: Mapping[str, str], prefixes: Mapping[str, str]):
        self.exact = dict(exact)
        # Longest prefix first, so a specific package wins over its parent.
        self.prefixes = sorted(prefixes.items(), key=lambda item: len(item[0]), reverse=True)

    def target(self, name: str) -> str | None:
        if name in self.exact:
            return self.exact[name]
        for old, new in self.prefixes:
            if name == old or name.startswith(old + "."):
                return new + name[len(old):]
        return None

    def find_spec(self, name, path=None, target=None):
        if name.endswith(".__main__"):
            return None  # legacy entry points stay real files so `python -m` keeps working
        new = self.target(name)
        if new is None:
            return None
        is_package = hasattr(importlib.import_module(new), "__path__")
        return importlib.util.spec_from_loader(name, _Alias(new), is_package=is_package)


def install(exact: Mapping[str, str], prefixes: Mapping[str, str]) -> None:
    """Register aliases once: EXACT maps single module names, PREFIXES map a package and everything below it."""
    if not any(isinstance(f, _Finder) and f.exact == dict(exact) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder(exact, prefixes))
