"""Node execution contracts and structured semantic results."""

from collections.abc import Mapping
from dataclasses import InitVar, dataclass, field
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from executor.workspace import ExecutionWorkspace, WorkspaceError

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
    skill_bindings: tuple[dict[str, Any], ...] = field(init=False)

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
        skill_bindings = workspace.graph.skill_bindings(self.node_id)
        try:
            workspace.validate_skill_bindings(skill_bindings)
        except WorkspaceError as error:
            raise NodeExecutionSpecError(str(error)) from error
        object.__setattr__(self, "node", node)
        object.__setattr__(
            self,
            "graph_guidance",
            workspace.graph.graph_guidance,
        )
        object.__setattr__(
            self,
            "node_guidance",
            workspace.graph.node_guidance(self.node_id),
        )
        object.__setattr__(
            self,
            "knowledge_refs",
            tuple(workspace.graph.knowledge_refs(self.node_id)),
        )
        object.__setattr__(self, "skill_bindings", tuple(skill_bindings))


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

    @model_validator(mode="after")
    def require_unique_lists(self) -> "NodeResult":
        """Reject duplicate evidence references and reason codes."""

        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence_refs must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("reason_codes must be unique")
        return self


class NodeResultCategoryError(ValueError):
    """Raised when a result violates its graph node category."""


def validate_node_result(
    result: NodeResult,
    node: Mapping[str, Any],
) -> NodeResult:
    """Validate a bounded result against one validated graph node."""

    category = node.get("category")
    if category == "observe":
        if result.outcome is not None:
            raise NodeResultCategoryError(
                "Observe results must not include an outcome."
            )
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Observe results require at least one evidence reference."
            )
    elif category == "process":
        if result.outcome is not None:
            raise NodeResultCategoryError(
                "Process results must not include an outcome."
            )
    elif category == "decide":
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Decide results require at least one evidence reference."
            )
        allowed_outcomes = node.get("branches", {})
        if result.outcome not in allowed_outcomes:
            declared = ", ".join(allowed_outcomes) or "<none>"
            raise NodeResultCategoryError(
                f"Decide outcome must be one of: {declared}."
            )
    else:
        raise NodeResultCategoryError(f"Unsupported node category: {category!r}.")
    return result
