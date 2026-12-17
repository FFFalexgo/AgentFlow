"""Element lookup shared by the update, changeset, validation and probe code (no stage logic, no I/O)."""

from typing import Any

from ..schemas.ontology.ontology import OntologyDraft
from ..schemas.ontology.release import ELEMENT_LISTS, OntologyRelease, ReleaseElementKind


def element_index(model: OntologyDraft | OntologyRelease) -> dict[str, tuple[ReleaseElementKind, Any]]:
    out: dict[str, tuple[ReleaseElementKind, Any]] = {}
    for kind, (name, field) in ELEMENT_LISTS.items():
        for element in getattr(model, name):
            out[getattr(element, field)] = (kind, element)
    return out


def references(kind: str, element: Any) -> set[str]:
    """IDs an element cannot be published without."""
    match kind:
        case "property":
            return set(element.domain)
        case "predicate":
            refs = {t.label for a in element.arguments for t in a.observed_types} | {a.abstraction for a in element.arguments if a.abstraction}
            return refs | {sl.endpoint.type_id for s in element.signatures for sl in s.slots if sl.endpoint.type_id}
        case "hierarchy_edge":
            return {element.child, element.parent}
        case "enumeration":
            return {element.property_id}
        case "constraint":
            return {element.about} | ({element.target} if element.target else set())
    return set()
