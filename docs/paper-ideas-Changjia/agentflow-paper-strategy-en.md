# Executable Policy Graph Paper Strategy

Updated: 2026-08-15

## 1. Locked Paper Direction

The paper will not present “Graph Engineering” as a settled research field or as its central innovation. That term remains useful for the internal deck and the broader research vision. The paper should first define a precise formal object using one of the following terms:

- typed execution graph;
- graph-structured execution;
- executable policy graph.

Graph construction is an enabling step, not the central contribution. The paper studies how policies are executed on the graph and whether that execution structure is more reliable than a monolithic agent loop under increasing policy complexity.

### 1.1 Central Idea

> We represent policy execution as a typed execution graph: nodes contain bounded, compliance-carrying semantic decisions, while edges encode reviewed control transitions. The LLM reasons within a node; a deterministic coordinator controls routing, retries, capability exposure, and result admission.

The shortest formulation is:

> **The model owns local meaning; code owns global control.**

The fuller execution boundary is:

> **The model reasons within nodes; the graph governs between nodes; the node contract bounds context, capability, evidence, and compliance.**

### 1.2 Central Research Claim

> As policy-context and operational complexity increase, graph-structured execution should degrade more gracefully than monolithic agent loops because each local decision receives only relevant policy, state, skills, and tools, while control flow and compliance constraints are enforced outside the model.

This is an empirical hypothesis, not a property guaranteed by using a graph. The central result should be a degradation curve under increasing complexity rather than an average success rate at one fixed difficulty.

### 1.3 Production Gap

Public benchmarks provide necessary and reproducible comparisons, but they generally cover comparatively bounded workflows. Production policy execution may combine:

- longer policy contexts;
- denser exceptions and cross-references;
- deeper decision and state dependencies;
- longer interaction histories;
- skills, tools, and business capabilities bound to real policy steps;
- policy justification, case evidence, and operational compliance conditions that must all be satisfied.

The paper should not merely state that banking policies are “more complex.” It must define complexity explicitly and characterize the internal dataset relative to public benchmarks using auditable aggregate statistics.

## 2. Problem to Solve

### 2.1 The Monolithic Execution Problem

A monolithic agent repeatedly reconstructs the current objective, relevant policy, available tools, next route, and completion conditions during every round. As the policy and tool context grows, irrelevant information competes with the current judgment and can cause:

- omitted policy requirements;
- loss of task focus;
- incorrect or illegal routes;
- irrelevant or unauthorized capability use;
- conclusions supported by insufficient or incorrect evidence;
- propagation of unvalidated intermediate judgments.

### 2.2 Research Problem

Given a policy, case state, and a set of executable capabilities, we need to construct and execute a typed policy graph in which each model call solves one bounded semantic problem, while a deterministic system enforces legal routes, capability scope, compliance admission, and termination.

The central question is not whether a policy can be drawn as a graph. It is:

> **As policy complexity increases, can typed, node-scoped execution preserve policy adherence and task success more consistently than a monolithic loop?**

## 3. Three Paper Contributions

All three contributions must support the same research claim rather than read as unrelated system features.

### 3.1 Typed Executable Policy Graph

We formalize policy execution through typed nodes, permitted transitions, bounded outcomes, evidence requirements, and node-scoped capability bindings. The graph is not a workflow visualization; it is a runtime-verifiable execution contract.

### 3.2 Compliance-Carrying Execution Runtime

Each node exposes only its relevant policy context, state, skills, tools, and compliance obligations. The model returns a typed semantic result rather than a next-node identifier. The coordinator exclusively controls routing, retry, result admission, and termination.

Every material result should carry at least:

- a local semantic judgment;
- the policy basis authorizing it;
- the case evidence supporting it;
- a typed outcome;
- the compliance assertions required for the next transition.

### 3.3 Complexity-Scaling Evaluation

We evaluate how policy length, exception density, cross-references, decision depth, context horizon, and tool complexity affect policy adherence. Controlled ablations isolate the contributions of deterministic routing, context scoping, capability scoping, and compliance admission.

## 4. Starting Point for the Formal Object

### 4.1 Typed Execution Graph

An initial definition of the execution graph is:

\[
G = (V, E, \mathcal{S}, \mathcal{C}, \Pi, \Delta)
\]

where:

- \(V\) is the set of execution nodes;
- \(E\) is the set of reviewed control transitions;
- \(\mathcal{S}\) is the typed state schema;
- \(\mathcal{C}\) is the set of skills, tools, and other business capabilities;
- \(\Pi\) contains policy provenance, evidence requirements, and compliance constraints;
- \(\Delta\) defines coordinator-owned transition, retry, and termination semantics.

The execution contract of node \(v\) can be written as:

\[
N_v = (P_v, X_v, O_v, C_v, Q_v, B_v)
\]

where:

- \(P_v\) is the node-relevant policy context;
- \(X_v\) is the node-visible state projection and typed input;
- \(O_v\) is the permitted semantic outcome set;
- \(C_v \subseteq \mathcal{C}\) is the node-visible skill and tool set;
- \(Q_v\) contains evidence and compliance admission conditions;
- \(B_v\) defines attempt budgets, escalation, and termination rules.

The model produces a local result \(r_v\). The coordinator validates that result and applies the transition function. The model cannot return a next-node identifier directly.

### 4.2 Result Admission

A minimum condition for admitting a result into finalized execution history can be represented as:

\[
\operatorname{Accept}(v, r_v, s) =
\operatorname{Schema}_v(r_v)
\land \operatorname{Evidence}_v(r_v, s)
\land \operatorname{Compliance}_v(r_v, s)
\land \operatorname{Capabilities}(r_v) \subseteq C_v
\]

This condition defines control-layer admission. It does not automatically establish the semantic correctness of the model judgment, nor does it imply that external business side effects are transactionally committed.

### 4.3 Three Sources of Authority

The authority model supports the node contract rather than forming a separate paper thesis:

1. **Policy authority:** nodes, transitions, conditions, and state requirements should remain traceable to policy sources.
2. **Human authority:** skills, tools, and operational guidance absent from policy may enter only through reviewed and version-bound runtime configuration.
3. **Runtime authority:** the model produces only local semantic results; the coordinator owns routing, retry, history admission, and recovery.

Policy basis and case evidence must remain distinct. The former answers why a decision is authorized; the latter answers why the current case satisfies the policy condition.

## 5. Correctness Boundary

### 5.1 Control Correctness

Control correctness can be checked using schema validation, graph validation, property tests, and fault injection:

- finalized traces contain only graph-declared legal transitions;
- outcomes belong to node-declared outcome spaces;
- the model cannot select an out-of-graph route;
- attempts do not exceed node budgets;
- nodes access only contract-permitted capabilities;
- finalized history agrees with graph identity, execution order, and routing;
- recovery proceeds only from a consistent finalized trace.

### 5.2 Semantic Correctness

Semantic correctness requires empirical evaluation and expert annotation:

- whether the model interpreted policy conditions correctly;
- whether the policy basis actually authorizes the decision;
- whether case evidence exists and supports the result;
- whether tool execution produced the claimed business effect;
- whether the final decision satisfies policy and case facts;
- whether repeated runs remain reliable.

The paper must maintain the following boundary:

> **Deterministic control is conditional on an accepted semantic result; the model itself is not deterministic.**

## 6. Hypotheses and Research Questions

### 6.1 Complexity Variables

Represent policy-execution complexity as a vector:

\[
\kappa = (L, X, D, H, T)
\]

where \(L\) is policy length, \(X\) is exception and cross-reference density, \(D\) is decision depth, \(H\) is interaction and state horizon, and \(T\) is tool and capability complexity.

For execution method \(m\), let \(A_m(\kappa)\) denote policy adherence. The paper should test degradation rather than only performance at a fixed difficulty:

\[
D_m(\kappa) = A_m(\kappa_0) - A_m(\kappa)
\]

The central hypothesis is that graph-structured execution has lower degradation than monolithic execution above the baseline complexity level.

### 6.2 Research Questions

- **RQ1 — Complexity robustness:** As \(\kappa\) increases, does graph-structured execution preserve policy adherence and task success more consistently than a monolithic loop?
- **RQ2 — Mechanism attribution:** How much does deterministic routing, context scoping, capability scoping, and compliance admission each contribute?
- **RQ3 — Production external validity:** Does the trend observed in controlled public experiments hold for structurally more complex banking policy procedures?

Compilation fidelity, recovery, and efficiency remain important secondary questions, but a four-page paper should not allow them to dilute the main hypothesis.

## 7. Experimental Design

### 7.1 Four Core Conditions

Compare the following under the same model, base tools, tasks, and inference budget:

1. **Monolithic execution:** one agent loop receives the full policy, full history, and all tools.
2. **Control graph only:** deterministic routing is used, but every node still receives the full policy and all tools.
3. **Control graph plus local context:** deterministic routing and node-local policy and state context are used.
4. **Full execution structure:** node-scoped skills and tools, evidence requirements, and compliance admission are added.

This design separates gains from graph control, context reduction, capability restriction, and compliance checks.

### 7.2 Data Strategy

- Use public benchmarks to establish a reproducible base result.
- Construct semantics-preserving complexity extensions of public tasks using irrelevant but realistic policy clauses, exceptions, cross-references, decision chains, and distractor tools.
- Validate every transformation through rules or human review so that task answers and authorization boundaries do not change unintentionally.
- Use internal banking data only for industrial external-validity evidence rather than as the sole source of causal evidence.
- Disclose aggregate structural statistics, task construction, expert roles, annotation protocols, and evaluation procedures without disclosing policy content.

Do not make policy portfolios or policy conflicts the center of the first paper because the currently available evidence would be difficult to validate publicly.

### 7.3 Primary Metrics

- policy adherence;
- task success and repeated-run reliability;
- policy-step omission rate;
- illegal-route and incorrect-route rates;
- unauthorized capability invocation rate;
- policy-basis and case-evidence support rates;
- performance-degradation slope as complexity increases.

Report efficiency as secondary evidence, including input and output tokens, model calls, tool calls, latency, and cost. Do not conflate gains from parallelism, context reduction, and skill packaging.

### 7.4 Secondary Experiments

- allow the model to select the next node directly;
- remove typed outcomes;
- remove capability scoping;
- remove evidence or compliance admission;
- compare bounded retry with an autonomous loop;
- inject interruptions, invalid outcomes, tool timeouts, and graph-identity mismatches;
- attribute cost across full context, local context, and skill packaging.

## 8. Current Implementation and Claim Boundaries

| Capability | Current status | Permitted wording |
| --- | --- | --- |
| Semantic-result and routing separation | Implemented | The model does not select the next node; the coordinator applies declared routing |
| Typed node results | Implemented | Result shape and bounded outcomes are validated; semantic correctness is not guaranteed |
| Node-level attempt budgets and terminal states | Implemented | Bounded control execution may be claimed |
| Fresh node attempts and node-level skill attachment | Implemented | Attempt isolation and skill scoping may be claimed; full context isolation may not |
| Graph-identity-bound history and recovery | Implemented | Finalized-history validation, atomic file replacement, and graph-consistent recovery may be claimed |
| Source-item coverage ledger | Implemented only during authoring | End-to-end exact provenance may not be claimed |
| Minimal node-level context projection | Not implemented | Shared memory and broad resource access remain; this is a target mechanism only |
| Typed transactional state | Not implemented | Failed attempts may contaminate shared memory; state-commit isolation may not be claimed |
| Enforced human approval and capability-version binding | Incomplete | A descriptive review process may not be presented as a runtime guarantee |
| Transactional external side-effect commit | Not implemented | “Commit” must mean finalized-history admission, not exactly-once business effects |
| Parallel branches, joins, and cycles | Not implemented | These are not current contributions |
| Accuracy, cost, and latency improvements | Not demonstrated | Controlled experiments are required |

Unimplemented mechanisms may remain part of the target system, but they become paper contributions only if implemented and evaluated before submission.

## 9. Difference from the Closest Work

### 9.1 COVENANT

[COVENANT](https://arxiv.org/abs/2607.25400) already places local interpretation in the model, graph traversal in a controller, and bounded context and property checks around nodes. Therefore, “the model owns meaning; code owns control” is not independently novel.

This paper should focus on the empirical question COVENANT does not adequately establish: whether graph-structured execution remains more robust as policy text, exceptions, cross-references, and node-bound real capabilities increase, and how much routing, context, capability, and compliance mechanisms each contribute.

### 9.2 Other Directly Related Work

- [Compile, Then Page](https://arxiv.org/abs/2607.11346) already studies compilation, local context, and capability gating, so local context alone is not novel.
- [MASFactory](https://aclanthology.org/2026.acl-demo.35/) already supports natural-language generation of editable execution graphs, so graph generation is not the center of this paper.
- [Towards Enforcing Company Policy Adherence in Agentic Workflows](https://aclanthology.org/2025.emnlp-industry.41/) already compiles policy into tool-call guards, so policy grounding and tool compliance alone are insufficient novelty.
- [Natural-Language Policies to Executable Decisions](https://aclanthology.org/2026.acl-industry.114/) already separates semantic judgment from deterministic computation, so this paper must emphasize node-scoped execution environments across complete policy procedures and the complexity-scaling experiment.
- Another paper is already named [AgentFlow](https://arxiv.org/abs/2607.01640). The submission system should be renamed or should at least avoid using that name on its own.

See the full background review in [Graph-Structured Agent Literature](../../graph_engineering_agentflow_literature.md).

## 10. Claims to Avoid

- Do not present “Graph Engineering” as an established field with a shared definition.
- Do not present graph generation, additional agents, or graph orchestration itself as novel.
- Do not present the basic “model owns meaning; code owns control” split as unique.
- Do not claim unimplemented context projection, transactional state, human approval, or parallel execution.
- Do not equate typed output with factual correctness, fewer hallucinations, or policy correctness.
- Do not describe finalized-history admission as transactional external side-effect commit.
- Do not use a successful trace or engineering tests to establish greater speed, accuracy, or efficiency.
- Do not broadly claim that banking policies are more complex; quantify complexity.

## 11. Venue Scope and Writing Discipline

### 11.1 Four-Page Short Paper

The four-page version should retain one central proposition: graph-structured execution degrades more gracefully under complex policies. The formal object, runtime, and complexity experiment must all serve that proposition. Compilation provenance, durable recovery, and cost should remain supporting evidence or limitations.

### 11.2 Industry-Track Version

An Industry Track version can expand production scale, policy change, expert review, operational recovery, capability governance, and deployment lessons, but it must provide disclosable aggregate evidence. Industry Track papers are not generally four-page papers, so the current call must be checked before submission.

### 11.3 Working Titles

> **Keeping Agents on Policy: Typed Graph-Structured Execution for Complex Operational Procedures**

Alternative:

> **Models Own Local Meaning, Code Owns Global Control: Node-Scoped Execution for Complex Policies**

## 12. One-Sentence Positioning

> We introduce a typed, compliance-carrying policy execution graph in which the model solves only node-local semantic problems and a coordinator controls inter-node routing and capability boundaries, then test whether this structure preserves policy adherence more consistently under long policies, deep decisions, and real tool execution.

## 13. Next Writing Tasks

1. Reduce the formal object in Section 4 to the smallest testable definition.
2. Draft the problem definition from Section 2 before drafting a full introduction.
3. Freeze the complexity variables, transformation rules, and four core conditions.
4. Confirm whether the production system implements node-level context projection, approved capability binding, and end-to-end evidence recording.
5. Choose the short-paper or Industry Track abstract and title only after experimental results are available.

## 14. Publication Feasibility Assessment

The ranges below are subjective judgments based on the current positioning, implementation status, and evidence gaps. They are not historical venue acceptance rates and do not imply an acceptance guarantee. “Current” means submission with the existing implementation and evidence. “After core evidence” assumes that the central mechanisms are implemented, the four core conditions are evaluated, and the results support the main hypothesis.

| Submission direction | Current possibility | After core evidence | Decisive condition |
| --- | ---: | ---: | --- |
| ACL/EMNLP Findings short paper | 10%–20% | 30%–45% | The paper must maintain one claim and show through a public, reproducible complexity experiment that graph-structured execution degrades more gracefully |
| ACL/EMNLP Industry Track | 15%–25% | 35%–55% | The paper must disclose credible production scale, expert evaluation, tool execution, and deployment lessons while retaining a public benchmark anchor |
| ICSE/ASE/FSE systems or tools direction | 10%–20% | 25%–40% | The paper must strengthen formal semantics, validators, state and recovery guarantees, and systematic fault injection |
| Relevant workshop or system demonstration | 45%–65% | 70%–85% | A complete engineering system, clear demonstration, and preliminary experiments could support a strong submission |

### 14.1 Positive Factors

- The problem comes from a real, highly constrained production environment rather than an artificial multi-agent task.
- The central hypothesis is specific: study degradation as complexity increases rather than broadly claiming that graphs outperform monolithic agents.
- The four core conditions can attribute gains separately to routing, context, capability, and compliance mechanisms.
- The current system already provides important foundations, including typed results, coordinator-owned routing, bounded retry, and graph-bound history.
- Combining node-level skills, tools, policy basis, and case evidence has clear industrial value.

### 14.2 Primary Acceptance Risks

- COVENANT already covers local semantic judgment, controller traversal, and node checks, so the basic architectural separation is not independently novel.
- Node-level context projection and complete capability boundaries, which are central to the claim, are not yet fully implemented.
- There are no four-condition ablations, complexity curves, confidence intervals, or repeated-run results on public benchmarks yet.
- Internal banking data cannot be released; without a controlled public experiment, reviewers cannot independently validate the claimed improvement.
- If task success improves without corresponding policy-adherence gains, or if gains come only from additional tokens and prompt engineering, the central argument fails.
- If graph and monolithic methods degrade at similar rates, the paper should be reframed as a systems or deployment-experience paper.

### 14.3 Minimum Submission Evidence

1. Release a reproducible complexity-extension method and transformations for public tasks.
2. Complete the four core conditions with comparable models, tool environments, and inference budgets.
3. Report policy adherence, task success, and performance-degradation curves with confidence intervals or appropriate significance analysis.
4. Implement and validate node-level context and capability scoping, or narrow the claim to the deterministic-control mechanisms already implemented.
5. Use aggregate statistics to demonstrate how internal procedures differ from public benchmarks in policy length, exceptions, decision depth, and tool complexity.
6. Evaluate dual support from policy basis and case evidence rather than reporting final task success alone.

### 14.4 Overall Judgment

> **The current direction has genuine Findings or Industry Track potential, but it remains a competitive research plan rather than a paper with acceptance-level evidence. If the complexity-scaling experiment shows a significant and stable degradation gap, and ablations attribute that gap to node-level context, capability, and compliance mechanisms, the paper will have a moderate and credible publication possibility. Without those results, a workshop or system demonstration is the safer outcome.**
