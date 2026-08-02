# Subplan 2: Deep Agent Runtime and Node Instruction

## Scope

This subplan defines system-prompt construction, native Deep Agents configuration, filesystem permissions, structured output, attempt isolation, and the current-node execution request.

## Placement rules

Each kind of information has one home:

| Information | Location |
| --- | --- |
| Default Deep Agents tool behavior | Deep Agents built-in system prompt |
| Stable executor rules | Runtime `/.agents/executor.md`, copied into `system_prompt=` |
| Current memory contents | `/memory.md`, loaded through `memory=` |
| Current node ID, category, attempt, prompt, applicable overlay guidance, result requirement, and allowed outcomes | Node instruction appended to `system_prompt=` |
| User message | Fixed request to execute the current node and return its structured result |
| Workspace file availability and enforcement | `FilesystemBackend` and `permissions=` |
| Result shape | `response_format=NodeResult` |
| Workflow persistence | `checkpointer=` |
| Node-bound skills merged from graph and overlay | Native `skills=` argument |

The executor supplies a custom `system_prompt` containing the runtime executor prompt followed by the assembled node instruction. Deep Agents places this custom content before its default deep-agent prompt, so the SDK's built-in tool guidance remains available.

## Runtime executor system prompt

The packaged runtime guidance lives at:

```text
src/executor/guidance/executor.md
```

The executor copies it to `/.agents/executor.md` in each execution workspace. The `.agents/` directory can contain additional named prompt files when more agent roles are introduced. For each executor attempt, the executor reads this file and combines it with the current node instruction before calling Deep Agents.

The file defines:

### Node scope

- Execute only the current node.
- Treat the supplied node prompt and result requirement as authoritative.
- Do not continue to another graph node.
- Do not select or return a next-node ID.
- Do not retry autonomously.

### Source authority

- Do not inspect the original policy.
- Do not reconstruct policy requirements from outside sources.
- Use the supplied node prompt, result requirement, category, and allowed outcomes.
- Apply supplied graph-wide and node-specific human guidance additively.
- Treat graph policy references as provenance.

### Evidence

- Do not invent missing evidence.
- Distinguish observation, calculation, and conclusion.
- Preserve material uncertainty.
- Cite concrete input, memory, knowledge, or finalized-history locations.
- Report missing or ambiguous information instead of guessing.

### Working memory

- Read variable definitions and scopes before assigning values.
- Match variables by meaning and scope.
- Update an existing matching variable instead of creating a duplicate.
- Create a structured working-memory variable only when no existing variable matches.
- Do not copy node history into `memory.md`.
- Do not repeat memory edits in the structured response.

### Workspace boundaries

- Primary inputs and optional knowledge are under `/inputs`.
- Shared writable memory is `/memory.md`.
- Finalized prior results are in `/node-history.json`.
- Do not read files under `/audit`.
- Do not write files under `/audit`, `/.agents`, `/node-history.json`, or `/inputs`.
- Do not access paths outside the execution workspace.

### Response

- Return only the structured semantic result.
- For Decide nodes, return exactly one allowed outcome.
- Never return a next-node ID.
- Include evidence required by the node category and result requirement.

## System-prompt construction and memory loading

The executor constructs the custom system prompt deterministically:

```python
system_prompt = executor_prompt.rstrip() + "\n\n" + node_instruction.lstrip()
```

The combined string is passed through `system_prompt=`. Only working memory is passed through the native memory middleware:

```python
memory=["/memory.md"]
```

Each attempt uses a new thread ID, so a retry loads the current `memory.md` after edits from the previous attempt. The agent may use `read_file` when it needs to reread memory during the same attempt.

## Native workspace access

Use:

```python
FilesystemBackend(
    root_dir=execution_workspace,
    virtual_mode=True,
)
```

Deep Agents provides `ls`, `read_file`, `write_file`, `edit_file`, `glob`, and `grep`. There is no separate `files` argument and no need to implement wrappers for workspace files.

The fixed execution request does not explain how to use these tools. Deep Agents documents its built-in tools in its default prompt, while the custom system prompt identifies the executor's stable restrictions and current node contract.

## Filesystem permissions

Permissions enforce:

- read access to `/inputs`, `/memory.md`, and `/node-history.json`;
- write access only to `/memory.md`; and
- denial of every other model-initiated filesystem read or write.

The explicit virtual path mode makes the backend root the virtual `/` and prevents host paths outside the execution workspace from resolving. `root_dir` alone does not provide this boundary in the supported Deep Agents version.

Permission tests verify both allowed and denied operations. Instruction text in `/.agents/executor.md` is not treated as the security boundary.

## Shell and subagent removal

Deep Agents includes `execute` and a general-purpose `task` subagent by default. Passing `tools=[]` or `subagents=[]` does not remove those built-ins.

The executor registers a Deep Agents `HarnessProfile` for the configured model that:

- excludes the `execute` tool; and
- sets `GeneralPurposeSubagentProfile(enabled=False)`.

No custom subagents are supplied. This removes `task` rather than merely instructing the model not to use it.

## Skills

For the current node, the executor reads skill bindings from both the graph node and its overlay node entry. It merges them by `ref`, preserves graph order followed by overlay additions, and collapses duplicates.

The merged references are mapped to supplied skill directories under the execution workspace's `/inputs` tree, where the permission contract allows the agent to read them. The executor rejects an unresolved binding, missing directory, or directory outside `/inputs` before agent creation, then passes the resolved virtual directories through Deep Agents' native `skills=` argument. Deep Agents validates discovered `SKILL.md` metadata, but missing or invalid skills are recoverable load warnings rather than a fail-closed binding check. No plugin framework or remote registry is introduced.

Skill resolution tests use local fixture directories. No remote skill registry is introduced.

## Structured semantic response

Use one Pydantic response model:

```python
from pydantic import BaseModel, Field


class NodeResult(BaseModel):
    summary: str
    outcome: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
```

The implementation trims result strings and requires non-empty values. Summaries are limited to 10,000 characters, outcomes and reason codes to 128 characters, evidence references to 2,048 characters, and the evidence-reference and reason-code arrays to 50 items each. Outcomes and reason codes use the lowercase identifier format `^[a-z][a-z0-9_]*$`.

The coordinator validates:

- Observe requires a summary and at least one evidence reference and prohibits `outcome`;
- Process requires a summary and prohibits `outcome`;
- Decide requires a summary, at least one evidence reference, and exactly one declared branch outcome;
- evidence references are unique;
- reason codes are unique; and
- result fields are bounded.

## Node instruction assembly

The node-specific portion of the custom system prompt contains only information that changes by node or attempt:

1. node ID;
2. category;
3. attempt number;
4. graph-owned node prompt;
5. overlay graph guidance when non-empty;
6. overlay node guidance when non-empty;
7. graph-owned result requirement; and
8. branch names and descriptions for a Decide node.

The assembler does not repeat stable rules, filesystem instructions, memory instructions, history instructions, retry controls, downstream node IDs, or the Pydantic field list. The executor appends this result to the role-specific prompt from `/.agents/executor.md`.

```python
def assemble_node_instruction(
    *,
    node_id: str,
    attempt: int,
    node: GraphNode,
    graph_guidance: str | None,
    node_guidance: str | None,
) -> str:
    ...
```

Example:

```text
# Graph Node Execution

## Node identity

Node ID: check_4_11_ei_annual_limit
Category: decide
Attempt: 1

## Node instruction

<node.prompt>

## Human graph guidance

<overlay.graph_guidance>

## Human node guidance

<overlay.nodes[node_id].guidance>

## Result requirement

<node.result_requirement>

## Allowed outcomes

- passed: <branch description>
- failed: <branch description>
```

The assembler preserves graph-owned text verbatim, labels overlay guidance visibly, omits empty guidance sections, uses deterministic section order, omits outcomes for Observe and Process nodes, and never includes downstream node IDs.

Overlay guidance is additive. It cannot replace the graph prompt, result requirement, category, controls, branches, or routing.

## Deep Agent construction

Conceptual construction:

```python
agent = create_deep_agent(
    model=configured_model,
    system_prompt=executor_prompt + "\n\n" + node_instruction,
    memory=["/memory.md"],
    backend=FilesystemBackend(
        root_dir=execution_workspace,
        virtual_mode=True,
    ),
    permissions=filesystem_permissions,
    skills=resolved_node_skill_directories or None,
    response_format=NodeResult,
    checkpointer=checkpointer,
)
```

The invocation contains one fixed user message: `Execute the current graph node and return the required structured result.` The executor uses no custom input, memory, knowledge, history, checkpoint, shell, or subagent tools.

## Attempt isolation

Each attempt uses a distinct LangGraph thread ID:

```text
<execution_id>:<node_id>:<attempt>
```

Cross-attempt information is communicated through the current `memory.md` and finalized `node-history.json`, not hidden conversation state.

## Acceptance criteria

- `system_prompt=` contains `/.agents/executor.md` followed by the assembled node instruction.
- Only `/memory.md` is loaded through `memory=`.
- The default Deep Agents prompt remains appended by the SDK.
- The user message is a fixed execution request and does not duplicate the node instruction.
- Graph and node overlay guidance appear in deterministic labeled sections.
- Node skills are merged from graph and overlay bindings.
- Native filesystem tools can read allowed workspace files.
- Only `memory.md` is writable by the agent.
- `execute` and `task` are absent.
- `NodeResult` is returned and category-validated.
- A retry reloads the current `memory.md`.
