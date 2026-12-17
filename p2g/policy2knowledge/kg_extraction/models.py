"""Compatibility re-exports; the contracts live in `schemas/`."""

from ..schemas.common.base import READABLE_SCHEMA_VERSIONS, SCHEMA_VERSION, SchemaVersion, Text
from ..schemas.kg_extraction.bundle import Bundle, Scope
from ..schemas.kg_extraction.condition import AllOf, AnyOf, Condition, ConditionTree, NotOf, condition_ids, rename_conditions
from ..schemas.kg_extraction.entity import AttributeRef, Entity, TypedValue
from ..schemas.kg_extraction.information import Calculation, Claim, Information
from ..schemas.kg_extraction.issue import Issue
from ..schemas.kg_extraction.manifest import Call, Discarded, Failure, RunManifest
from ..schemas.kg_extraction.relation import SOURCE_KINDS, InformationRelation, OrderedRelation, ParallelGroup, Relation
from ..schemas.kg_extraction.result import Result
from ..schemas.kg_extraction.rule import Action, Event, Rule, is_inferred

__all__ = [
    "READABLE_SCHEMA_VERSIONS", "SCHEMA_VERSION", "SOURCE_KINDS", "Action", "AllOf", "AnyOf", "AttributeRef",
    "Bundle", "Calculation", "Call", "Claim", "Condition", "ConditionTree", "Discarded", "Entity", "Event",
    "Failure", "Information", "InformationRelation", "Issue", "NotOf", "OrderedRelation", "ParallelGroup",
    "Relation", "Result", "Rule", "RunManifest", "SchemaVersion", "Scope", "Text", "TypedValue",
    "condition_ids", "is_inferred", "rename_conditions",
]
