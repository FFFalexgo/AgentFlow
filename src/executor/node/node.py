"""Node execution contracts and structured semantic results."""

from dataclasses import InitVar, dataclass, field
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    create_model,
    model_validator,
)

from executor.middleware.memory import MemoryUpdate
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


class NodeExecutionSpecError(ValueError):
    """Raised when a node execution specification cannot be prepared."""


class NodeResult(BaseModel):
    """Fields common to every node category's structured result."""

    model_config = ConfigDict(extra="forbid")

    summary: SummaryText = Field(
        description=(
            "Prose account of what this node found and concluded. "
            "Narrative only — do not embed evidence, reason codes, "
            "or output tags here; use the dedicated fields below."
        )
    )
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
    memory: MemoryUpdate | None = Field(
        default=None,
        description=(
            "Execution-memory changes this node wants persisted, or null to "
            "leave memory unchanged. Record values here when the node "
            "instruction asks you to put something in memory; this is the "
            "only way to change it."
        ),
    )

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


class ProcessResult(NodeResult):
    """Result for a process-category node: computes or checks, never routes."""


class DecideResult(NodeResult):
    """Result for a decide-category node: selects the next branch via `outcome`."""

    outcome: OutcomeText | None = Field(
        default=None,
        description="The exact branch name from this node's allowed outcomes.",
    )


_RESULT_MODEL_BY_CATEGORY: dict[str, type[NodeResult]] = {
    "observe": ObserveResult,
    "process": ProcessResult,
    "decide": DecideResult,
}


_SCALAR_TYPES: dict[str, type] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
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
    agent_type: str | None = field(init=False)
    model_profile: str | None = field(init=False)
    tool_references: tuple[str, ...] = field(init=False)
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
        object.__setattr__(self, "model_profile", workspace.graph.node_model_profile(self.node_id))
        object.__setattr__(
            self, "tool_references", tuple(workspace.graph.node_tools(self.node_id))
        )

        base_model = _RESULT_MODEL_BY_CATEGORY[node["category"]]

        try:
            result_model = build_node_result_model(
                self.node_id, output_schema, base_model=base_model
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
) -> type[NodeResult]:
    """Return a node-specific result model with an optional structured payload.

    Inputs: node_id (str), output_schema (JSON Schema object), base_model --
    the category-specific NodeResult subclass to extend (defaults to the
    bare NodeResult for callers that do not track category).
    Output: a uniquely named base_model subclass, requiring a schema-typed
    structured_result when output_schema is provided.
    Example: build_node_result_model("check_ei_annual_limit", {...}) ->
    class Submit_Result_check_ei_annual_limit(NodeResult).
    """

    model_name = f"Submit_Result_{node_id}"
    if output_schema is None:
        return create_model(
            model_name,
            __base__=base_model,
            __doc__=(
                "Submit the final result for this graph node. Call this tool "
                "exactly once when the node's work is complete. A successful "
                "call terminates the node."
            ),
        )

    structured_type = _python_type_for(
        output_schema, f"{node_id}_structured", output_schema
    )
    return create_model(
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
                    "argument alongside summary; never encode it inside summary."
                )
            ),
        ),
    )


def _resolve_ref(ref: str, root: dict[str, Any]) -> dict[str, Any]:
    """Resolve one local JSON Schema reference against the root schema."""

    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported non-local schema reference: {ref}")
    target: Any = root
    for token in ref[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        target = target[token]
    return target


def _python_type_for(schema: Any, name_hint: str, root: dict[str, Any]) -> Any:
    """Map one JSON Schema fragment to a Python/Pydantic type."""

    if not isinstance(schema, dict):
        return Any
    if "$ref" in schema:
        return _python_type_for(
            _resolve_ref(schema["$ref"], root), name_hint, root
        )
    json_type = schema.get("type")
    if isinstance(json_type, list):
        members = [item for item in json_type if item != "null"]
        resolved: Any = None
        for member in members:
            mapped = _python_type_for(
                {**schema, "type": member}, name_hint, root
            )
            resolved = mapped if resolved is None else resolved | mapped
        if resolved is None:
            resolved = Any
        return resolved | None if "null" in json_type else resolved
    if json_type == "object" or (json_type is None and "properties" in schema):
        return _object_model(schema, name_hint, root)
    if json_type == "array":
        item_type = _python_type_for(
            schema.get("items", {}), f"{name_hint}_item", root
        )
        return list[item_type]
    if "enum" in schema and json_type in (None, "string"):
        return str
    return _SCALAR_TYPES.get(json_type, Any)


def _object_model(
    schema: dict[str, Any], name_hint: str, root: dict[str, Any]
) -> type[BaseModel]:
    """Build a Pydantic model for one JSON Schema object fragment.

    Property keys are used directly as field names; overlay schemas must use
    valid identifier keys. A property `description` is carried into the field
    so it reaches the structured-output schema and prompt.
    """

    properties: dict[str, Any] = schema.get("properties", {})
    required = set(schema.get("required", []))
    definitions: dict[str, Any] = {}
    for key, subschema in properties.items():
        field_type = _python_type_for(subschema, f"{name_hint}_{key}", root)
        description = (
            subschema.get("description") if isinstance(subschema, dict) else None
        )
        if key in required:
            definitions[key] = (field_type, Field(description=description))
        else:
            definitions[key] = (
                field_type | None,
                Field(default=None, description=description),
            )
    extra = "forbid" if schema.get("additionalProperties") is False else "allow"
    return create_model(
        name_hint, __config__=ConfigDict(extra=extra), **definitions
    )
