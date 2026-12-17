"""Term algebra: canonical keys, substitution and first difference. Pure functions over the pattern terms."""

import json
from typing import Any

from ...schemas.ontology.patterns import Attr, Con, Ent, Lit, Sym, Term, Var


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k != "label"}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def key(term: Term) -> str:
    """Canonical text of a term. Display labels are not part of identity; nothing else is normalized."""
    return json.dumps(_strip(term.model_dump(mode="json", exclude_none=True)), sort_keys=True, ensure_ascii=False)


def substitute(term: Term, bindings: dict[str, Term]) -> Term:
    """Replace every variable by its binding. An unbound variable is an error, never a silent wildcard."""
    if isinstance(term, Var):
        if term.name not in bindings:
            raise KeyError(f"variable {term.name} has no binding")
        return bindings[term.name]
    if isinstance(term, Con):
        return Con(head=term.head, args=[substitute(a, bindings) for a in term.args], label=term.label)
    if isinstance(term, Attr):
        return Attr(owner=substitute(term.owner, bindings), attribute=term.attribute)
    return term


def variables(term: Term) -> list[str]:
    """Variable names in pre-order, with repeats."""
    if isinstance(term, Var):
        return [term.name]
    if isinstance(term, Con):
        return [n for a in term.args for n in variables(a)]
    if isinstance(term, Attr):
        return variables(term.owner)
    return []


def describe(term: Term) -> str:
    if isinstance(term, Con):
        return term.head
    if isinstance(term, Attr):
        return f"attribute {term.attribute}"
    if isinstance(term, Ent):
        return f"entity {term.ident}"
    if isinstance(term, Lit):
        return f"literal {json.dumps(term.value.model_dump(mode='json', exclude_none=True), sort_keys=True)}"
    if isinstance(term, Sym):
        return f"{term.role}={term.value}"
    return f"variable {term.name}"


def first_diff(a: Term, b: Term, path: str = "") -> tuple[str, str] | None:
    """(path, message) of the first place two terms differ, in argument order; None when equal."""
    if key(a) == key(b):
        return None
    here = f"{path}/{describe(a).split()[0]}" if isinstance(a, Con) else path or "/"
    if type(a) is not type(b):
        return here, f"{describe(a)} versus {describe(b)}"
    if isinstance(a, Con) and isinstance(b, Con):
        if a.head != b.head or len(a.args) != len(b.args):
            return here, f"{describe(a)}/{len(a.args)} args versus {describe(b)}/{len(b.args)} args"
        for position, (left, right) in enumerate(zip(a.args, b.args)):
            if found := first_diff(left, right, f"{here}[{position}]"):
                return found
    if isinstance(a, Attr) and isinstance(b, Attr):
        if a.attribute != b.attribute:
            return path or "/", f"attribute {a.attribute} versus {b.attribute}"
        return first_diff(a.owner, b.owner, f"{path}/{a.attribute}")
    return path or "/", f"{describe(a)} versus {describe(b)}"
