**ApexAgent: Target and Requirements Draft**

Status: Requirements alignment in progress. Updated October 1, 2026 from the user's stated goals. This document replaces the previous implementation prescription. It does not represent implemented capabilities, completed experiments, or a final agreement on the open decisions below.

**1. Purpose**

Build ApexAgent specifically for AgentFlow's enterprise workflows, giving the project direct control over agent behavior, prompts, context, memory, skills, and available actions.

The user reports that the current DeepAgent setup includes unnecessary instructions and encourages repeated memory reads, introducing unwanted behavior and token overhead. These concerns motivate Apex. Their frequency and cost have not been measured in this review, and improved task performance remains a hypothesis to evaluate.

The immediate goal is a useful agent that runs real AgentFlow tasks with deliberate, inspectable behavior. The longer-term goal is for Apex to become the default node executor and support broader, configurable responsibilities through project-owned components.

For the first release, reuse the existing automatic file-based memory behavior. The user is developing custom memory separately; this initiative should not make that work a prerequisite.

**2. Confirmed direction**

| Area | Requirement |
| --- | --- |
| Identity | Build ApexAgent. Do not use or complete the unfinished ReAct agent as this initiative. |
| Deployment focus | Optimize for AgentFlow workflows and their enterprise task requirements. |
| Control | Own the prompts and decisions about what context and capabilities the model receives. |
| Prompt composition | Make prompts modular so unnecessary instructions can be omitted and task-specific behavior can be composed deliberately. |
| Skills | Support predefined Markdown skills describing a process or flow. Executable skill scripts are outside the first release. |
| Workflow calls | Deliver tools and skills first. Calling another workflow is a later capability. |
| Memory | Initially use the same automatic file-based memory behavior as DeepAgent, supplying the shared memory file through the memory argument. Keep defined values and free-form working information; defer custom memory processing. |
| Efficiency | Simplify unnecessary agent prompts and observe context and memory-access overhead. Custom memory optimization is separate work. |
| Capability composition | Provide a coherent way to equip the agent with instructions, skills, callable tools, and eventually callable workflows. |
| Capability boundary | Each node receives a predefined set of tools and skills. Apex can use only that supplied set and cannot discover or add capabilities during execution. |
| First demonstration | Start with SOP-Bench and the retail domain of tau2-bench. Select representative cases from both; broader benchmark coverage comes later. |
| Minimum success | Complete supported tasks through the real AgentFlow application. Running successfully is the minimum criterion. |
| Eventual destination | Become the default node executor once the agreed evidence supports that transition. The timing is open. |
| Extensibility | Allow project-owned behavior components, including custom middleware where useful. The concrete first-release components are not selected. |

**3. Desired behavior**

The requirements below translate that direction into observable behavior. They are a draft for agreement; unresolved policies remain explicit in Section 7.

**Prompts and context**

- AgentFlow developers can inspect the application-supplied instructions, context, and available capabilities presented to the model.
- Each included prompt component has a clear purpose in the active task. Features that are not enabled do not bring unrelated behavioral instructions.
- Developers can compose and change the prompts for an AgentFlow deployment without accepting an opaque bundle of unrelated agent behavior.
- The agent receives current memory through the existing automatic file-based process. A custom memory-selection or retrieval policy is not required for the first release.
- Task instructions, skill instructions, working memory, and retrieved content retain clear roles and authority.
- The system makes unnecessary context and repeated access visible enough to diagnose their effect on behavior and cost.

Modular prompts do not imply that every instruction must become an independently configurable option. The first release should expose the controls needed by the selected workflows.

**Memory**

- Supply the existing shared memory file through the memory argument and use the same automatic processing behavior as the current DeepAgent setup.
- Preserve support for defined values and free-form working information. Memory can be updated by the agent or by existing workflow hooks according to the task's current contract.
- Defined values retain their intended meaning and scope. Updates must not silently reinterpret a variable or confuse values belonging to different subjects or documents.
- Working information can include useful notes, intermediate conclusions, and unresolved questions, without automatically treating every note as an established fact.
- Updates preserve unrelated information and respect ownership of protected definitions and execution metadata.
- Later workflow steps receive the memory that is authoritative under the agreed update and failure policy.
- Do not add new Apex instructions requiring routine memory rereads. Observe inherited access behavior; redesigning it belongs to the separate memory effort.
- Avoiding redundant reads must not cause the agent to use stale information after a relevant change.
- Memory failures are visible; an unsuccessful update must not be reported as successful.

The initial representation and delivery are now agreed: the existing shared Markdown memory file, supplied through the memory argument for automatic processing. This specifies the desired memory integration without choosing the rest of the agent framework. Do not introduce a new memory store, retrieval policy, editing API, or freshness mechanism in this requirements pass. Further memory customization belongs to the user's separate memory work.

**Skills and callable capabilities**

- The first release supports skills written as Markdown instructions describing a process, procedure, or flow.
- Executable scripts bundled with skills and non-Markdown skill assets are outside the initial skill scope. A Markdown skill may direct the agent to use tools already supplied to its node.
- Selected skills are available to the agent and can influence its work; they must not be silently ignored.
- The application determines the complete set of tools and skills supplied to a node before execution. Any shared runtime tools are part of that predefined set.
- Apex may choose when and how to use supplied capabilities, but cannot discover, load, register, or invoke additional capabilities from a wider collection during execution.
- The agent sees only the tools and skills supplied to its node. A skill instruction or tool result cannot expand that set.
- Attempts to access an unassigned capability fail clearly without silently substituting or adding one.
- The agent can use the authorized document and business capabilities required by those workflows.
- Developers have a coherent way to select and compose the capabilities available to an agent, rather than managing unrelated configuration conventions for every capability category.
- The available instructions and actions are explicit enough to explain what the agent was equipped to do.
- Unavailable or unsuccessful capabilities produce a clear outcome rather than being presented as successful execution.

A shared composition model should preserve meaningful differences. In the first release, a skill supplies Markdown instructions; a callable tool executes behavior and may change external state. A skill's reference to a tool does not grant an additional capability. These differences remain understandable even when tools and skills are configured together.

Calling another workflow belongs to a later release. The first release focuses on predefined callable tools and Markdown skills. Broader skill packaging and executable skill scripts can be considered later.

**Execution and extension**

- Apex completes its assigned node work inside an actual AgentFlow execution and produces the result required for the workflow to continue.
- The first release supports the memory handoffs, skills, and actions needed by its selected pilot.
- Failures and incomplete work remain visible to the surrounding workflow.
- AgentFlow's control over node execution and workflow progression remains explicit. Broader Apex responsibilities require a deliberate agreement about that boundary.
- Project-owned components can shape relevant behavior without introducing unrelated features into every agent.
- Autonomous subagents and general-purpose agent behavior are not enabled merely because a framework offers them.

**4. First useful release and later direction**

| Required for the first useful release | Desired direction or open scope |
| --- | --- |
| Real AgentFlow execution on SOP-Bench and tau2 retail with usable node results | Broader benchmarks and transition to the default executor |
| Predefined Markdown skills describing procedures or flows | Broader skill packaging and executable skill scripts |
| Authorized tools used by the chosen pilot | Workflow-to-workflow calls in a later release |
| Existing automatic processing of shared file-based memory | Custom memory processing through the user's separate memory effort |
| Deliberate prompt composition and inspectable context | Additional project-owned behavior components |
| Simplified agent prompts and visibility into memory-access overhead | Further memory optimization and broader enterprise responsibilities |
| Evidence of task outcomes and observed usage | Quantified practical benefits and an agreed default-switch gate |

A coherent capability model is part of the target. A universal plugin platform, arbitrary automation system, or complete replacement for every DeepAgent feature is not currently a requirement.

**5. Deferred memory failure policy**

The existing memory contract says that changes made before a failed attempt remain available to the retry. The previous Apex plan adopted that behavior without making it a separate product decision.

For example:

1. An attempt records a value in memory.
2. A later operation fails, so the attempt does not complete successfully.
3. A retry starts and sees the recorded value, even if it was mistaken or provisional.

Keeping those updates can preserve useful completed work, but it can also carry an error into the retry. Making only successful-attempt updates authoritative avoids that particular problem, but can discard useful partial work.

This remains open for discussion, as previously agreed. Selecting the existing automatic memory-loading behavior does not independently resolve whether failed-attempt edits should remain authoritative. No new rollback or transactional memory mechanism is requested in this first batch; revisit the policy with the separate memory work.

Memory policy also does not determine whether an already executed external action can be undone. That is a separate behavioral concern for workflows whose tools change external state.

Reference for the current behavior: [Policy Workflow Memory](../schema/MEMORY.md), Direct editing and retries. This is existing behavior, not an Apex requirement.

**6. Acceptance evidence**

The initial evaluation targets are [SOP-Bench](../docs/benchmarks/sop_bench/README.md), using the repository's referral-abuse integration, and [tau2-bench retail](../docs/benchmarks/tau2/README.md). Telecom and other benchmark families are not part of the initial pilot.

Use representative cases from both targets to show that Apex:

- Completes the intended task through the normal AgentFlow application.
- Uses the predefined business tools required by the benchmark cases.
- Demonstrates that a supplied Markdown skill guides execution, using an additional focused case when the benchmark graphs do not bind skills.
- Uses only its predefined tools and skills; unassigned capabilities remain unavailable even when their names or locations are mentioned in task content.
- Receives the existing memory file through automatic processing and uses its defined values and working information where the task calls for them.
- Passes the required information to later workflow steps, including SOP-Bench's existing hook-driven memory handoff.
- Produces the expected result and exposes failures honestly.
- Makes its supplied prompts, context, capability selection, and observed usage inspectable.
- Preserves current automatic memory behavior and exposes observed memory access; custom memory improvements are not a release prerequisite.

The benchmark families are selected; exact cases and expected outcomes still need to be recorded before execution. Both current benchmark graphs have empty skill lists, so benchmark completion alone does not prove Markdown-skill support. Include a focused skill demonstration in the acceptance evidence. Full benchmark coverage is not required for the first demonstration.

Practical benefit should be assessed through task correctness, unnecessary prompt overhead, redundant memory access, model and tool calls, token usage, cost where available, and latency. A comparison with DeepAgent should use comparable tasks, inputs, models, and available business capabilities, with intentional behavioral differences documented.

Successful integration is the minimum gate. Cost reduction, improved reliability, and suitability as the default need evidence; this draft does not invent improvement targets or claim results.

**7. Open decisions for the next discussion**

| Decision | What needs to be agreed |
| --- | --- |
| Memory after failure | Deferred for discussion with the separate memory work; automatic loading does not settle which failed-attempt edits should remain authoritative. |
| Pilot cases | Which representative SOP-Bench and tau2 retail cases should be used, and what outcomes should they demonstrate? |
| Custom components | Which concrete behavior, if any, requires a custom component in the first release? |
| Compatibility | What first-release interoperability with existing agents, hooks, graph packages, and in-progress runs is actually needed? |
| Default transition | What correctness, reliability, control, and cost evidence would justify making Apex the default? |

**8. Boundary of this document**

This draft defines what Apex should accomplish and where agreement is still needed. The initial memory choice is deliberately limited to the user's requested file-based memory argument and existing automatic behavior. Broader framework selection, module layouts, other APIs, configuration syntax, editing algorithms, implementation milestones, and test-file layouts remain undecided.

The next step is to resolve the behavior and scope decisions that materially change the target. Implementation planning follows that agreement.
