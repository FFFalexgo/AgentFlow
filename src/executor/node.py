"""Node execution contracts and structured semantic results."""

from dataclasses import InitVar, dataclass, field
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from executor.validation import validate_json_schema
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


@dataclass(frozen=True, slots=True)
class NodeExecutionSpec:
    """Resolved graph and workspace inputs for executing one node."""

    workspace: InitVar[ExecutionWorkspace]
    node_id: str

    node: dict[str, Any] = field(init=False)
    graph_guidance: str = field(init=False)
    node_guidance: str = field(init=False)
    knowledge_refs: tuple[dict[str, Any], ...] = field(init=False)
    skill_names: tuple[str, ...] = field(init=False)
    output_schema: dict[str, Any] | None = field(init=False)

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
        object.__setattr__(self, "knowledge_refs", tuple(workspace.graph.knowledge_refs(self.node_id)))
        object.__setattr__(self, "skill_names", tuple(skill_names))
        output_schema = workspace.graph.output_schema(self.node_id)
        object.__setattr__(self, "output_schema", output_schema)
        if output_schema is not None:
            try:
                validate_json_schema(output_schema, self.node_id)
            except ValueError as error:
                raise NodeExecutionSpecError(str(error)) from error


class NodeExecutionSpecError(ValueError):
    """Raised when a node execution specification cannot be prepared."""


class NodeResult(BaseModel):
    """Bounded semantic result returned by one node attempt."""

    model_config = ConfigDict(extra="forbid")

    summary: SummaryText
    outcome: OutcomeText | None = None
    structured_result: dict[str, Any] | None = None
    evidence_refs: list[ReferenceText] = Field(
        default_factory=list,
        max_length=50,
    )
    reason_codes: list[ReasonCodeText] = Field(
        default_factory=list,
        max_length=50,
    )

    @model_validator(mode="after")
    def require_unique_lists(self) -> "NodeResult":
        """Reject duplicate evidence references and reason codes."""

        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence_refs must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("reason_codes must be unique")
        return self


def build_node_result_schema(
    output_schema: dict[str, Any],
) -> dict[str, Any]:
    """Add an overlay's structured result to the standard result schema."""

    result_schema = NodeResult.model_json_schema()
    structured_schema = dict(output_schema)
    definitions = structured_schema.pop("$defs", None)
    if definitions:
        result_schema.setdefault("$defs", {}).update(definitions)
    result_schema["properties"]["structured_result"] = structured_schema
    result_schema["required"].append("structured_result")
    return result_schema
