"""Node execution contracts and structured semantic results."""

import re
from copy import deepcopy
from dataclasses import InitVar, dataclass, field
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from executor.workspace import ExecutionWorkspace

SummaryText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=10_000,
    ),
]
OutcomeText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
ReferenceText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=2_048,
    ),
]
ReasonCodeText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
StateKey = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    ),
]


@dataclass(frozen=True, slots=True)
class NodeExecutionSpec:
    """Resolved graph and workspace inputs for executing one node."""

    workspace: InitVar[ExecutionWorkspace]
    node_id: str

    node: dict[str, Any] = field(init=False)
    graph_guidance: str = field(init=False)
    node_guidance: str = field(init=False)
    output_schema: dict[str, Any] | None = field(init=False)
    knowledge_refs: tuple[dict[str, Any], ...] = field(init=False)
    skill_names: tuple[str, ...] = field(init=False)

    def __post_init__(
        self,
        workspace: ExecutionWorkspace,
    ) -> None:
        try:
            node = workspace.graph.node(self.node_id)
        except KeyError as error:
            raise NodeExecutionSpecError(
                f"Graph node does not exist: {self.node_id}"
            ) from error
        skill_names = workspace.graph.skill_names(self.node_id)
        missing = [name for name in skill_names if name not in workspace.skills]
        if missing:
            raise NodeExecutionSpecError("Workspace skills are unavailable: " + ", ".join(missing))
        object.__setattr__(self, "node", node)
        object.__setattr__(self, "graph_guidance", workspace.graph.graph_guidance)
        object.__setattr__(self, "node_guidance", workspace.graph.node_guidance(self.node_id))
        object.__setattr__(self, "output_schema", workspace.graph.output_schema(self.node_id))
        object.__setattr__(self, "knowledge_refs", tuple(workspace.graph.knowledge_refs(self.node_id)))
        object.__setattr__(self, "skill_names", tuple(skill_names))


class NodeExecutionSpecError(ValueError):
    """Raised when a node execution specification cannot be prepared."""


class NodeResult(BaseModel):
    """Bounded semantic result returned by one node attempt."""

    model_config = ConfigDict(extra="forbid")

    summary: SummaryText
    outcome: OutcomeText | None = None
    evidence_refs: list[ReferenceText] = Field(
        default_factory=list,
        max_length=50,
    )
    reason_codes: list[ReasonCodeText] = Field(
        default_factory=list,
        max_length=50,
    )
    state_updates: dict[str, JsonValue] = Field(
        default_factory=dict,
        max_length=100,
    )

    @model_validator(mode="after")
    def require_unique_lists(self) -> "NodeResult":
        """Reject duplicate evidence references and reason codes."""

        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence_refs must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("reason_codes must be unique")
        invalid_state_keys = [
            key
            for key in self.state_updates
            if len(key) > 128
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", key) is None
        ]
        if invalid_state_keys:
            raise ValueError("state_updates contains an invalid state key")
        return self


def node_result_output_schema(
    node: Mapping[str, Any],
    state_updates_schema: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Compose the fixed NodeResult envelope with additive state fields."""

    state_schema = deepcopy(dict(state_updates_schema or {}))
    if not state_schema:
        state_schema = {"type": "object", "additionalProperties": True}
    properties: dict[str, Any] = {
        "summary": {"type": "string", "minLength": 1},
        "evidence_refs": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "uniqueItems": True,
        },
        "reason_codes": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "uniqueItems": True,
        },
        "state_updates": state_schema,
    }
    required = ["summary", "evidence_refs", "reason_codes", "state_updates"]
    if node["category"] == "decide":
        properties["outcome"] = {
            "type": "string",
            "enum": list(node["branches"]),
        }
        required.append("outcome")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }
