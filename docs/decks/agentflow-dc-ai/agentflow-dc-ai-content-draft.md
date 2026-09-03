**AgentFlow DC-AI content draft**

Audience: A broad cross-functional audience that may include business, policy, risk, operations, product, engineering, and AI practitioners.

Purpose: Explain the production problem, show how AgentFlow separates deterministic procedure from probabilistic reasoning, and introduce the offline-to-online operating model.

Scope: This draft covers the main revised story for the broader audience, including the problem, operating model, performance evidence, and the scientific and product vision.

**Slide 1 — AgentFlow current status**

Visible message: AgentFlow provides controlled execution for banking policies.

Today I will introduce AgentFlow and share our current research and implementation status.

We recently submitted a paper to the AABA4ET workshop at NeurIPS 2026. We also published it on arXiv, so the work is available online. Internally, we call the project AgentFlow. The paper is called STAGE because the AgentFlow name is already used by other groups.

I will explain the production problem, how the separation between deterministic control and probabilistic reasoning addresses it, and how a policy can become a governed agent that users can access as a service.

Transition: Let me start with the problem we are trying to solve.

**Slide 2 — The production problem**

Visible message: Long banking policies make reliable agent execution difficult.

Banking policies can be tens of pages long, with required checks, exceptions, evidence, and escalation rules. A single agent must hold that policy together with the case, conversation, and tool results.

This creates four related problems. First, the full policy competes with the case and tool results for the model's attention. Second, the agent may skip, repeat, or misorder steps. Third, a plausible final answer can hide a path that did not comply with the required procedure. Fourth, when reasoning and control share one long trajectory, failures are difficult to locate and correct.

Manual review can reduce the risk, but it is slow and difficult to scale.

Transition: AgentFlow addresses these problems by giving code and the LLM different responsibilities.

**Slide 3 — How the separation solves the production problems**

Visible message: Deterministic control and probabilistic reasoning solve different parts of the problem.

AgentFlow begins with code because the policy already defines the required sequence, allowed branches, and evidence that must be recorded. Code executes every required step, permits only approved transitions, and records the outcome of each node. This directly reduces path drift, makes compliance visible, and lets us diagnose the exact step where an execution failed.

The LLM then works inside those boundaries. It receives only the policy text, case state, evidence, and tools needed for the current node. It interprets meaning and makes one local semantic judgment rather than carrying the full policy and entire case trajectory in one conversation. This localized reasoning reduces context pressure.

The separation is the core design principle: the LLM owns local meaning; code owns deterministic procedures.

The early evidence is encouraging. The largest gains appeared on the deepest banking workflow, with improvements of up to 58.1 percentage points in accuracy and 65.7 points in repeated success across the evaluated configurations.

Transition: The next slide shows where the governed graph comes from and how users access it.

**Slide 4 — Offline construction and online execution**

Visible message: Policies are built into agents offline, then delivered as governed online services.

The first three steps happen offline in an Agent Factory tool.

First, we start from the authoritative policy. Second, we segment it into meaningful, source-linked units. Third, we assemble those units into a graph of actions and decisions. The graph can then be visualized, tested, validated, reviewed, versioned, and approved before it is released.

The fourth step happens online. The approved graph runs one node at a time for a live case. Each node receives only the context and tools it needs, the LLM returns a typed result, and code records the evidence and advances through an approved transition.

The online agent can be offered through a catalog as a service endpoint. Users access a governed agent without needing to understand how the policy graph was constructed.

The responsibility boundary remains important. The platform team provides Agent Factory, graph assurance, versioning, the runtime, and the service catalog. Policy and business owners retain ownership of the authoritative policy, approve the graph, and authorize production use.

Transition: With that construction and delivery model established, the next slide can show what happens inside one live execution.

**Slide 7 — Controlled performance comparison**

Visible message: AgentFlow improves both average success and repeatable success.

The baseline is one agent that receives the full policy and owns both reasoning and routing. AgentFlow keeps the same model, cases, tools, and evaluator, but code controls the approved graph and each node reasons only over local context.

That controlled comparison isolates the effect of execution design.

Pass one is mean task success across three runs. It shows average effectiveness.

Pass three counts a case only when it succeeds in all three trials. It shows whether success is repeatable rather than lucky.

The bars plot AgentFlow minus baseline directly in percentage points. Cyan is Pass one and violet is Pass three. The rightmost values show the achieved AgentFlow result, so the audience can read both the improvement and the resulting success level. The values are unweighted means across four models for each public workflow and two models for Smart Dispute.

The chart supports two conclusions. Better workflow design raises both average and repeatable success, and the benefit becomes larger as tasks become deeper and more conditional. The uplift grows from +2.4 and +4.6 points on Referral Abuse to +53.8 and +61.4 points on Smart Dispute.

These are prototype results across three runs per condition. They are directional evidence, not a claim of universal performance or formal statistical separation.

Transition: The next slide examines the token and dollar cost of that additional orchestration.

**Slide 10 — What AgentFlow teaches us**

Visible message: The next stage of AI development might be graph engineering.

AgentFlow points to a broader progression in AI engineering. Each layer widens the part of the system that we deliberately design.

Model and prompt engineering improve the capability and instruction of one inference. Context engineering controls what information the model sees at that moment. Harness engineering gives the agent tools, an environment, and boundaries for action. Loop engineering controls how one agent repeatedly reasons, acts, observes, retries, and stops.

Graph engineering expands the unit of design again. It defines how the entire workflow is organized: which roles or nodes exist, what dependencies connect them, what typed state moves between them, what must be validated, and who has authority to act. Earlier layers improve an agent. Graph engineering programs the organization around it.

We need this layer when a task is too consequential to leave its organization inside one model's reasoning loop. Branching procedures, shared state, approvals, evidence requirements, and side effects all need explicit control. Graph engineering is not the act of drawing a graph, and it is not the act of adding more agents. It is the engineering discipline for making an AI workflow executable, testable, and controllable.

AgentFlow is one application of that discipline. It turns a policy into the organizing contract for execution. Code owns procedure, while the model owns each local semantic judgment. That is how policy can become an executable enterprise asset rather than remaining only a document in the context window.

Transition: The next slide shows how policy owners could apply this engineering model without building the infrastructure from scratch.

**Slide 11 — Agentic Workflow Generator**

Visible message: Policy owners can turn policy updates into tested agent workflows.

This concept separates business ownership from platform engineering. The policy team supplies the authoritative policy, representative test cases, and the acceptance checks that define correct behavior. Those checks may be implemented as testing code or connected through an API, but the business meaning remains owned by the policy team.

The Agentic Workflow Generator supplies reusable APIs for the common engineering work. It loads and source-links the policy, generates the typed execution graph, runs the graph against the test dataset and business checks, and publishes only an approved package. A team can therefore develop a new policy workflow by connecting its own inputs to stable platform contracts instead of building a new orchestration stack.

The regression pipeline is part of the product, not a one-time project activity. When the policy changes, the generator rebuilds the workflow, compares the new behavior against the existing test suite, requires review where needed, and publishes a new catalog version only after the checks pass.

The concept interface illustrates this lifecycle. On the first click, connect the policy source. On the second, add the test dataset and business checks. On the third, generate and verify the workflow through the generator APIs. On the fourth, run regression and publish the approved workflow to the agent catalog. On the fifth, simulate a policy update and show regeneration, regression, and release of the new version.

The result is a maintained enterprise asset: business teams own its meaning and evidence, while the platform provides repeatable generation, testing, and release controls.

Transition: Once approved, the same executable policy can be delivered through a simple interface for end users.

**Slide 12 — Online execution product vision**

Visible message: Executable policies become products people can invoke.

The most common shape of an AI product may be an agentic workflow designed for a specific task. AgentFlow goes one step further: it is a factory that creates the workflow together with the executor that can run it safely.

To a user, the implementation does not need to look like a graph package. It can appear as a product in a catalog, a skill in an assistant, a tool in an application, or a service endpoint. The user chooses an approved policy, provides the case information, and receives a result with the execution path and supporting evidence recorded.

The concept interface on this slide illustrates that experience. On the first click, select Smart Dispute from the catalog. On the second, invoke it with `/smart-dispute`. On the third, attach the case documents. On the fourth, start the governed graph and watch the policy nodes execute. On the fifth, reveal the outcome, evidence references, and recorded path.

The interface is only one possible product shape. The important idea is that the same executable policy can support multiple delivery channels while retaining the same controlled behavior underneath.

Closing thought: Better models improve local reasoning. Graph engineering turns that reasoning into a reliable product.

**Items to confirm before expanding the deck**

- Confirm whether “Agent as a Service” is the preferred name for the online offering.

- Confirm whether the broader audience should see the publication and workshop details on slide one or whether those should move to speaker notes.
