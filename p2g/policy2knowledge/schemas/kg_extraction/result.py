"""The complete extraction result and the envelope of each persisted artifact file.

Each `*File` model is the exact top-level shape of one JSON file a run writes; its JSON Schema validates
the whole file, not only a record.
"""

from pydantic import Field

from ..common.base import Contract, SchemaVersion
from .bundle import Bundle, Scope
from .condition import Condition
from .entity import Entity
from .information import Information
from .issue import Issue
from .relation import Relation
from .rule import Rule


class Result(Contract):
    rules: list[Rule]
    conditions: list[Condition]
    information: list[Information]
    issues: list[Issue]
    relations: list[Relation]
    entities: list[Entity] = Field(default_factory=list)
    scopes: list[Scope] = Field(default_factory=list)
    bundles: list[Bundle] = Field(default_factory=list)


class RulesFile(Contract):
    schema_version: SchemaVersion
    rules: list[Rule]


class ConditionsFile(Contract):
    schema_version: SchemaVersion
    conditions: list[Condition]


class InformationFile(Contract):
    schema_version: SchemaVersion
    information: list[Information]


class IssuesFile(Contract):
    schema_version: SchemaVersion
    issues: list[Issue]


class RelationsFile(Contract):
    schema_version: SchemaVersion
    relations: list[Relation]


class EntitiesFile(Contract):
    schema_version: SchemaVersion
    entities: list[Entity]


class BundlesFile(Contract):
    schema_version: SchemaVersion
    scopes: list[Scope]
    bundles: list[Bundle]
