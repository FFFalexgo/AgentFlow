"""Development probes and the release gate report.

A probe is a small question asked in ontology IDs about one fixed document: which alternative paths of a predicate are
eligible under given facts. The evaluator reads the document's rules, conditions and bundles, but resolves events,
participants and guard properties only through a candidate's (or a release's) mappings, hierarchy, redirects and
axioms, so a probe cannot pass by reading the same raw rule twice. Each probe varies one material property over
paired cases (a true-, a false- and an unknown-making value) with reviewed expected answers. Probes are development
data; a finite probe set never proves general equivalence.
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, Text
from ..kg_extraction.condition import Operator
from ..kg_extraction.entity import TypedValue

from .build import Check
from .common import GATE_FORMAT, PROBES_FORMAT, InputId, OccurrenceRef

Truth = Literal["true", "false", "unknown"]


class ProbeFact(Contract):
    property_id: Text
    value: TypedValue | None = Field(default=None, description="Null: unknown. Unknown is never read as false.")


class Question(Contract):
    predicate: Text = Field(description="The ontology predicate (event type) whose alternatives are asked for.")
    argument: Text = Field(default="object", description="The argument whose concept each requirement reports.")
    role_argument: Text | None = Field(default=None, description="An argument whose role concept is reported with it, e.g. document_role.")
    scope: Text | None = Field(default=None, description="Only paths in the KG scope with this label (case-insensitive).")
    within: Text | None = Field(default=None, description="Only paths whose concepts are this concept or published subclasses of it.")


class Requirement(Contract):
    concept: Text | None = Field(default=None, description="Ontology ID the argument maps to; null when unmapped (the case is then unresolved).")
    role: Text | None = None
    qualifiers: list[Text] = Field(default_factory=list)
    negated: bool = Field(default=False, description="A prohibition (must_not, should_not or a negated event).")


class GuardReading(Contract):
    property: Text | None = Field(default=None, description="The ontology property the guard reads; null when unmapped.")
    operator: Operator
    value: Text | None = None
    outcome: Truth


class PathAnswer(Contract):
    scope: Text | None = None
    status: Literal["eligible", "ineligible", "unknown"]
    requires: list[Requirement] = Field(min_length=1)
    guards: list[GuardReading] = Field(default_factory=list)
    violations: list[Text] = Field(default_factory=list, description="Published endpoint axioms a requirement breaks.")


class Answer(Contract):
    paths: list[PathAnswer]
    inconsistent: list[Text] = Field(default_factory=list, description="Published axioms the facts contradict.")


class ProbeCase(Contract):
    case_id: Text
    value: TypedValue | None = Field(default=None, description="The varied property's value in this case; null: unknown.")
    expected: Answer | None = Field(default=None, description="The reviewed answer; null compares with the base release only.")


class Vary(Contract):
    property_id: Text
    cases: list[ProbeCase] = Field(min_length=3)

    @model_validator(mode="after")
    def _paired(self) -> Self:
        if len({c.case_id for c in self.cases}) != len(self.cases):
            raise ValueError("case IDs must be unique")
        known = [c.value.model_dump_json() for c in self.cases if c.value is not None]
        if len(known) == len(self.cases) or len(set(known)) < 2:
            raise ValueError("paired cases need an unknown case and at least two distinct known values")
        return self


class Probe(Contract):
    probe_id: Text
    description: Text
    input_id: InputId = Field(description="The one document asked about; its policy version is held fixed for equivalence.")
    question: Question
    facts: list[ProbeFact] = Field(default_factory=list, description="Facts shared by every case.")
    vary: Vary
    required: bool = Field(default=True, description="A required probe that is not passed blocks publication.")

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        names = [f.property_id for f in self.facts]
        if len(set(names)) != len(names) or self.vary.property_id in names:
            raise ValueError("a property is fixed once, and never both fixed and varied")
        return self


class ProbesFile(Contract):
    artifact: Literal["ontology-probes"] = "ontology-probes"
    format_version: Literal["ontology-probes/1.0"] = PROBES_FORMAT
    probe_set_id: Text
    probe_set_version: Text
    development_only: Literal[True] = Field(default=True, description="Probes are development cases; never a held-out benchmark.")
    probes: list[Probe] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len({p.probe_id for p in self.probes}) != len(self.probes):
            raise ValueError("probe IDs must be unique")
        return self


CaseStatus = Literal["pass", "fail", "unresolved", "untested"]
Classification = Literal[
    "matches_expected", "corrects_baseline", "equivalent", "approved_drift",
    "regression", "known_defect", "invalid_change", "drift",
    "unresolved", "unsupported", "no_expectation", "input_inactive",
]


class CaseResult(Contract):
    case_id: Text
    status: CaseStatus
    classification: Classification
    actual: Answer | None = None
    base: Answer | None = Field(default=None, description="The same case under the base release, when the input is unchanged.")
    notes: list[Text] = Field(default_factory=list)


class Counterexample(Contract):
    """The smallest failing case, the first differing path and the changes involved."""

    probe_id: Text
    case_id: Text
    facts: list[ProbeFact]
    classification: Classification
    expected: list[PathAnswer] = Field(default_factory=list, description="Paths expected (or in the base) but not produced.")
    actual: list[PathAnswer] = Field(default_factory=list, description="Paths produced but not expected.")
    message: Text
    sources: list[OccurrenceRef] = Field(default_factory=list)
    changes: list[Text] = Field(default_factory=list, description="Change and decision IDs that touch what the case reads.")


class ProbeResult(Contract):
    probe_id: Text
    input_id: InputId
    required: bool
    status: Literal["pass", "fail", "unresolved", "untested"]
    mode: Literal["evaluated", "carried_forward"]
    compared_with_base: bool
    cases: list[CaseResult]
    reads: list[Text] = Field(default_factory=list, description="Ontology IDs the evaluation consulted; the dependency record.")
    counterexample: Counterexample | None = None
    notes: list[Text] = Field(default_factory=list)


class GateReport(Contract):
    """Independent checks of one candidate. Publishable exactly when no check fails."""

    artifact: Literal["ontology-release-validation"] = "ontology-release-validation"
    format_version: Literal["ontology-release-validation/1.0"] = GATE_FORMAT
    revision: Text
    base_release: Text | None = None
    probe_set: Text | None = None
    status: Literal["publishable", "blocked"]
    checks: list[Check]
    behavior_scope: Literal["full", "affected"]
    behavior_reason: Text
    probes: list[ProbeResult] = Field(default_factory=list)
    reconsider: list[Text] = Field(default_factory=list, description="Elements, changes and decisions to reconsider locally.")

    @model_validator(mode="after")
    def _status(self) -> Self:
        if (self.status == "blocked") != any(c.status == "fail" for c in self.checks):
            raise ValueError("a candidate is blocked exactly when a check fails")
        return self
