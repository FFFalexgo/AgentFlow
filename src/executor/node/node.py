"""Node execution contracts and structured semantic results."""

import json
from collections.abc import Sequence
from dataclasses import InitVar, dataclass, field
from typing import Annotated, Any, Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    create_model,
    model_validator,
)

from executor.middleware.memory import MemoryDocumentUpdate
from executor.settings import NOT_APPLICABLE
from executor.tool.tool_utils import ToolConfig
from executor.types import ErrorCode, ExecutorType
from executor.utils import json_schema_to_pydantic_type
from executor.workspace import ExecutionWorkspace

DecisionText = Annotated[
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


class NodeExecutionSpecError(ValueError):
    """Raised when a node execution specification cannot be prepared."""


class NodeResult(BaseModel):
    """Fields common to every node category's structured result."""

    model_config = ConfigDict(extra="forbid")

    evidence_refs: list[ReferenceText] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "Concrete locations backing this result, e.g. a request "
            "document path, an agent_memory variable name, or a "
            "/resources file. Cite only what this node itself read. "
            "Empty when there is nothing to cite."
        ),
    )
    reason_codes: list[ReasonCodeText] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "Short snake_case machine-readable codes explaining the "
            "outcome, such as 'missing_input'. Empty when there is "
            "nothing to signal."
        ),
    )
    memory: Optional[MemoryDocumentUpdate] = Field(
        default=None,
        description=(
            "Execution-memory changes this node wants persisted, or null to "
            "leave memory unchanged. Record values here when the node "
            "instruction asks you to put something in memory; this is the "
            "only way to change it."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def decode_object_text(cls, data: Any) -> Any:
        """Decode structured_result/memory sent as JSON object text (Haiku 5.5 does, often with a stray trailing '}')."""

        if not isinstance(data, dict):
            return data
        decoded = dict(data)
        for key in ("structured_result", "memory"):
            value = decoded.get(key)
            if not isinstance(value, str):
                continue
            text = value.strip()
            try:
                obj, end = json.JSONDecoder().raw_decode(text)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and text[end:].strip() in ("", "}"):
                decoded[key] = obj
        return decoded

    @model_validator(mode="after")
    def require_unique_lists(self) -> "NodeResult":
        """Reject duplicate evidence references and reason codes."""

        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence_refs must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("reason_codes must be unique")
        return self


class ObserveResult(NodeResult):
    """Result for an observe-category node: records evidence, never routes."""

    evidence_refs: list[ReferenceText] = Field(
        min_length=1,
        max_length=50,
        description=(
            "Concrete locations backing this result, e.g. a request "
            "document path, an agent_memory variable name, or a "
            "/resources file. Cite only what this node itself read. "
            "An observe result always requires at least one citation."
        ),
    )


class ProcessResult(NodeResult):
    """Result for a process-category node: computes or checks, never routes."""


class DecideResult(NodeResult):
    """Result for a decide-category node: selects the next branch via `decision`."""

    evidence_refs: list[ReferenceText] = Field(
        min_length=1,
        max_length=50,
        description=(
            "Concrete locations backing this result, e.g. a request "
            "document path, an agent_memory variable name, or a "
            "/resources file. Cite only what this node itself read. "
            "A decide result always requires at least one citation."
        ),
    )

    # decision field will be overridden into a literal of nodes in the graph at runtime.
    decision: DecisionText = Field(
        description="The exact branch name from this node's allowed outcomes.",
    )

    @model_validator(mode="after")
    def require_missing_input_for_not_applicable(self) -> "DecideResult":
        """Allow decision `not_applicable` only when the node reports missing input."""

        if self.decision == NOT_APPLICABLE and ErrorCode.missing_input not in self.reason_codes:
            raise ValueError(
                f"decision {NOT_APPLICABLE!r} requires reason_codes to contain 'missing_input'"
            )
        return self


_RESULT_MODEL_BY_CATEGORY: dict[str, type[NodeResult]] = {
    "observe": ObserveResult,
    "process": ProcessResult,
    "decide": DecideResult,
}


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
    agent_type: ExecutorType | None = field(init=False)
    model_config: dict[str, str] | None = field(init=False)
    local_tool_references: tuple[str, ...] = field(init=False)
    mcp_tool_references: tuple[str, ...] = field(init=False)
    local_tool_configs: dict[str, ToolConfig] = field(init=False)
    mcp_tool_configs: dict[str, ToolConfig] = field(init=False)
    result_model: type[NodeResult] = field(init=False)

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
        object.__setattr__(self, "agent_type", workspace.graph.agent_type(self.node_id))
        object.__setattr__(self, "model_config", workspace.graph.node_model_config(self.node_id))
        object.__setattr__(
            self,
            "local_tool_references",
            tuple(workspace.graph.node_local_tools(self.node_id)),
        )
        object.__setattr__(
            self,
            "mcp_tool_references",
            tuple(workspace.graph.node_mcp_tools(self.node_id)),
        )
        object.__setattr__(
            self,
            "local_tool_configs",
            workspace.graph.node_local_tool_configs(self.node_id),
        )
        object.__setattr__(
            self,
            "mcp_tool_configs",
            workspace.graph.node_mcp_tool_configs(self.node_id),
        )

        base_model = _RESULT_MODEL_BY_CATEGORY[node["category"]]
        decision_choices = (
            tuple(node.get("branches", {})) if node["category"] == "decide" else None
        )

        try:
            result_model = build_node_result_model(
                self.node_id, output_schema, base_model=base_model,
                decision_choices=decision_choices,
            )
        except Exception as error:
            raise NodeExecutionSpecError(
                f"Invalid output_schema for node {self.node_id}: {error}"
            ) from error
        object.__setattr__(self, "result_model", result_model)


def build_node_result_model(
    node_id: str,
    output_schema: dict[str, Any] | None = None,
    base_model: type[NodeResult] = NodeResult,
    decision_choices: Sequence[str] | None = None,
) -> type[NodeResult]:
    """Return a node-specific result model with an optional structured payload.

    Inputs: node_id (str), output_schema (JSON Schema object), base_model --
    the category-specific NodeResult subclass to extend (defaults to the
    bare NodeResult for callers that do not track category); decision_choices --
    for decide-category nodes, the graph's declared branch names. When given,
    `decision` is constrained to exactly those values (plus `not_applicable`
    for missing input) via a `Literal` type, so
    an undeclared decision fails structured-output validation instead of
    reaching `validate_node_result`.
    Output: a uniquely named base_model subclass, requiring a schema-typed
    structured_result when output_schema is provided.
    Example: build_node_result_model("check_ei_annual_limit", {...}) ->
    class Submit_Result_check_ei_annual_limit(NodeResult).
    """

    model_name = f"Submit_Result_{node_id}"
    overrides: dict[str, Any] = {}
    if decision_choices:
        overrides["decision"] = (
            Literal[(*decision_choices, NOT_APPLICABLE)],
            Field(
                description=(
                    "The exact branch name from this node's allowed outcomes: "
                    + ", ".join(decision_choices) + ". Use not_applicable only "
                    "when reason_codes contains 'missing_input'."
                ),
            ),
        )
    if output_schema is None:
        return create_model(
            model_name,
            __base__=base_model,
            __doc__=(
                "Submit the final result for this graph node. Call this tool "
                "exactly once when the node's work is complete. A successful "
                "call terminates the node."
            ),
            **overrides,
        )

    structured_type = json_schema_to_pydantic_type(
        output_schema,
        f"{node_id}_structured",
    )
    model = create_model(
        model_name,
        __base__=base_model,
        __doc__=(
            "Submit the final result for this graph node. Call this tool "
            "exactly once when the node's work is complete. A successful "
            "call terminates the node."
        ),
        structured_result=(
            structured_type,
            Field(
                description=(
                    "Required domain payload matching the node's output schema. "
                    "Pass this object as the top-level structured_result tool "
                    "argument; never encode it inside other fields."
                )
            ),
        ),
        **overrides,
    )

    return model
