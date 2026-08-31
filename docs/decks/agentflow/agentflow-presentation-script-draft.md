**AgentFlow presentation script draft**

Audience: Team manager

Purpose: Introduce AgentFlow, summarize the prototype and results, and explain the path toward production.

**Slide 1 — AgentFlow current status**

Today I will introduce AgentFlow and share our current research and implementation status.

We recently submitted a paper to the AABA4ET workshop at NeurIPS 2026. We also published it on arXiv, so the work is available online. Internally, we call the project AgentFlow. The paper is called STAGE because the AgentFlow name is already used by other groups.

I will explain the problem, how AgentFlow works, what we learned from the prototype, and what would be needed for production.

Transition: Let me start with the problem we are trying to solve.

**Slide 2 — The production problem**

Banking policies can be tens of pages long, with required checks, exceptions, evidence, and escalation rules. A single agent must hold that policy together with the case, conversation, and tool results.

As the execution grows, the agent may skip, repeat, or misorder steps. It may still produce a plausible answer, but we cannot easily confirm that it followed the required procedure.

That creates both a capability problem and a compliance problem. The agent is less reliable on long workflows, and its internal trajectory is difficult to control, audit, and diagnose. Manual review can reduce the risk, but it is slow and difficult to scale.

Transition: AgentFlow addresses this by separating reasoning from procedural control.

**Slide 3 — How AgentFlow works**

Our central idea is simple: the LLM owns local meaning, while code owns deterministic procedures.

The policy already defines required steps and valid routes. We represent those procedures as a graph that can be reviewed before execution. Inside each node, an LLM performs one bounded task, such as interpreting a request, inspecting evidence, or making a local judgment. Code validates the result and chooses the next approved transition.

This lets the model focus on what it does well without asking it to remember and control the whole policy. In our experiments, the largest gains appeared on the deepest banking workflow: up to 58.1 percentage points in accuracy and 65.7 points in repeated success.

Transition: The next slide shows how a policy becomes an executable graph.

**Slide 4 — From policy to governed execution**

AgentFlow has an offline construction phase and an online execution phase.

Offline, we divide the policy into meaningful units and link each unit to its source text. We assemble those units into action and decision nodes, validate the structure, and review the proposed graph before approval.

Online, the approved graph runs one node at a time. Each node receives only the policy context, state, evidence, and tools it needs. The model returns a typed result, and code records it and advances through an approved transition.

The responsibility boundary is important. Our team builds the platform for graph generation, testing, validation, versioning, and execution. Business and policy owners continue to own the policy, test cases, approval, and production authorization. We provide the controlled platform; we do not own the business procedure.

Transition: Here is what that execution looks like for one case.

**Slide 5 — Inside one AgentFlow execution**

This example shows a four-node paystub-verification flow.

The first agent finds and reads the paystub. The next two nodes check whether the required fields are present and whether the identity and employer information are valid. The final node records an evidence-backed result. If a check fails, the graph follows the defined review path.

Each node uses a fresh, isolated agent with one bounded responsibility. When the node finishes, its typed result is validated and saved before the next node begins.

The right side shows the execution state. Cross-node memory stores only values needed later. The append-only node history records outcomes and evidence. Checkpoints allow the case to stop and resume safely. The key message is that every step remains recoverable and reviewable without carrying one long agent conversation through the entire policy.

Transition: We evaluated this design across workflows with different levels of complexity.

**Slide 6 — Benchmark portfolio**

We tested four workflows. Three are public benchmarks: Referral Abuse, Retail, and Telecom. The fourth is Smart Dispute, derived from a production banking policy.

The public workflows range from six sequential stages to thirteen nodes with two decisions. Smart Dispute is much deeper, with twenty-six nodes, nine decisions, and paths of up to fifteen steps.

This difference matters. Public benchmarks give us external reference points, while Smart Dispute shows the complexity we face in banking. It is both the largest production challenge and the largest opportunity for improvement.

Transition: The performance results follow that complexity pattern.

**Slide 7 — Overall performance**

We compare AgentFlow with a monolithic baseline in which one agent receives the full policy and controls the entire execution.

Pass one measures average success across individual runs. Pass three is stricter: the same case must succeed in all three runs. That repeated-success measure is especially important for production reliability.

The gains are small on Referral Abuse, where several models are already close to the ceiling. They become larger on Retail and Telecom. On Telecom, AgentFlow improves accuracy by up to 46.7 percentage points and repeated success by up to 55 points.

The largest gain appears on Smart Dispute. Accuracy improves by up to 58.1 points, and repeated success improves by up to 65.7 points. These are early prototype results, so there is still room to improve prompts, tools, retries, and model selection.

Transition: We also examined how performance changes as the execution path gets longer.

**Slide 8 — Performance as complexity grows**

The main finding is that AgentFlow becomes more valuable as policies become longer and more conditional.

It improves both tested models at every chain length. The accuracy gains reach 73.3 points for Haiku and 66.7 points for Sonnet on medium chains. They remain large on long chains at 43.3 and 46.7 points.

AgentFlow also keeps skipped or misordered steps low. Long workflows are still difficult, but most remaining failures come from execution or terminal judgments rather than losing the required procedure.

Transition: Reliability is promising, but production also requires acceptable economics.

**Slide 9 — Token and dollar cost**

We need to balance model capability, reliability, and cost. The goal is not to use the strongest model everywhere, but to use the right model for each task.

In some cases, AgentFlow improves accuracy while also reducing estimated cost. On Telecom with Luna, cost falls from about 5.35 cents to 4.86 cents while accuracy rises from 45.8 percent to 92.5 percent. On Smart Dispute with Sonnet, cost also falls while accuracy more than doubles.

However, AgentFlow is not always cheaper. Multiple nodes, structured results, evidence, and retries can increase token use. Telecom with Haiku is the clearest example.

These values use public list prices and exclude enterprise discounts, caching, tools, and infrastructure. They are directional estimates, not final production costs. The metric we ultimately need is cost per successful case. Optimization should focus on fewer retries, better structured outputs, cached context, and model selection by node.

Transition: Those findings define the main work required for production.

**Slide 10 — Current limitations and next improvements**

The next phase has three priorities.

First is graph assurance: did we translate the policy correctly? We need stronger source coverage, graph tests, policy-owner review, approval, and version control.

Second is node evaluation: did each local judgment succeed? We need benchmark cases, expected routes, confidence thresholds, regression tests, and human escalation.

Third is operational efficiency: can we run and maintain the system economically? We need to measure cost per successful case, latency, retries, human review, graph-authoring effort, and policy-change effort.

Together, these answer the three production questions: did we encode the right procedure, did the agents execute it correctly, and can we operate it efficiently?

Transition: If we can answer those questions, the opportunity extends beyond this prototype.

**Slide 11 — Vision**

Our research suggests that a policy can become more than a document. It can become an executable, versioned, and governable enterprise asset.

The future platform would have two parts. The construction layer would help teams convert policies into source-linked graphs, test them, review them, and approve versions. The execution layer would host approved graphs, run bounded agents, manage state and checkpoints, and provide audit and operational records.

We can describe this direction as Agent as a Service: a shared platform that allows business teams to build and operate policy-governed agents. Policy owners retain ownership and approval. The platform team provides the tools, runtime, and technical assurance.

This is still a future vision, not a production commitment. The prototype shows that the core idea is feasible and most valuable on deeper workflows. The next step is to strengthen graph assurance, build the evaluation platform, and measure the operating model.

The closing idea is simple: AgentFlow places probabilistic reasoning inside deterministic, policy-approved boundaries.

**Notes to confirm before presenting**

- Confirm the exact workshop date.
- Add presenter or team names to the opening.
- Confirm the prototype timeline and team size if they will be mentioned verbally.
- Decide whether Agent as a Service is the preferred internal name.
