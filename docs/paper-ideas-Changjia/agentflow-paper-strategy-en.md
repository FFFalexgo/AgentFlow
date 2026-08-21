# Executable Policy Graph Paper Strategy

Updated: 2026-08-18

## 1. Locked Paper Direction

The paper will not present “Graph Engineering” as a settled research field or as its central innovation. That term remains useful for the internal deck and the broader research vision. The paper should first define a precise formal object using one of the following terms:

- typed execution graph;
- graph-structured execution;
- executable policy graph.

Graph construction is an enabling step, not the central contribution. The paper studies whether allocating policy information to bounded graph nodes reduces large-context dilution without losing task-relevant information, and whether deterministic coordination improves control conformance.

Throughout the paper, “policy” is an umbrella term for authoritative governing instructions, including policies, SOPs, manuals, and guidance. These document labels do not define separate research objects.

### 1.1 Central Idea

> We represent policy execution as a typed execution graph: nodes contain bounded, compliance-carrying semantic decisions, while edges encode reviewed control transitions. The LLM reasons within a node; a deterministic coordinator controls routing, retries, capability exposure, and result admission.

The shortest formulation is:

> **The model owns local meaning; code owns global control.**

The fuller execution boundary is:

> **The model reasons within nodes; the graph governs between nodes; the node contract bounds context, capability, evidence, and compliance.**

### 1.2 Central Research Claim

> Graph-structured execution can improve semantic accuracy by replacing a large, weakly focused policy context with source-grounded node-local instructions, but only when the gain from localization exceeds the information lost or distorted during policy-to-graph compilation.

This is an empirical hypothesis, not a property guaranteed by using a graph. A shorter node prompt establishes lower payload, not semantic sufficiency. The paper must therefore measure both sides of the transformation: whether localization reduces large-context dilution and whether compilation preserves enough policy information to maintain correct task behavior.

### 1.3 Production Gap

Public benchmarks provide necessary and reproducible comparisons, but they generally cover comparatively bounded workflows. Production policy execution may combine:

- more independently testable governing requirements;
- more exceptions and operative requirements imported through cross-references;
- deeper chains of policy-dependent decisions and actions;
- longer interaction histories;
- skills, tools, and business capabilities bound to real policy steps;
- policy justification, case evidence, and operational compliance conditions that must all be satisfied.

Interaction history and capability integration are deployment characteristics and treatment mechanisms, not additional difficulty dimensions in the central experiment. Cross-references increase operational load when they import additional governing units.

The paper should not merely state that banking policies are “more complex” or treat document tokens as semantic information. Governing-unit count characterizes the policy under a declared segmentation standard; token count measures only the textual payload presented to the model.

## 2. Problem to Solve

### 2.1 The Monolithic Execution Problem

A monolithic agent repeatedly reconstructs the current objective, relevant policy, available tools, next route, and completion conditions during every round. As the number of governing requirements and dependent steps grows, irrelevant or not-yet-applicable information competes with the current judgment and can cause:

- omitted policy requirements;
- loss of task focus;
- incorrect or illegal routes;
- irrelevant or unauthorized capability use;
- conclusions supported by insufficient or incorrect evidence;
- propagation of unvalidated intermediate judgments.

### 2.2 Research Problem

Given a policy, case state, and a set of executable capabilities, we need to construct and execute a typed policy graph in which each model call solves one bounded semantic problem, while a deterministic system enforces legal routes, capability scope, compliance admission, and termination.

The central question is not whether a policy can be drawn as a graph. It is:

> **Can graph nodes concentrate the policy information needed for the current judgment strongly enough to reduce large-context dilution, without losing information needed for correct task execution?**

## 3. Three Paper Contributions

All three contributions must support the same research claim rather than read as unrelated system features.

### 3.1 Typed Executable Policy Graph

We formalize policy execution through typed nodes, permitted transitions, bounded outcomes, evidence requirements, node-scoped capability bindings, and reviewed mappings from source governing units to graph contracts. The graph is not a workflow visualization; it is a runtime-verifiable execution contract.

Source policies may contain ambiguity, omissions, or operational details that cannot be executed directly. The contract is therefore reviewable: a human auditor can inspect and amend its nodes, transitions, evidence obligations, and capability bindings before execution. The objective is to resolve ambiguity at the contract boundary, not to preserve it during runtime. Human audit supports the execution structure but is not a separate central contribution.

### 3.2 Compliance-Carrying Execution Runtime

Each node exposes only its relevant policy context, state, skills, tools, and compliance obligations. The model returns a typed semantic result rather than a next-node identifier. The coordinator exclusively controls routing, retry, result admission, and termination.

Every material result should carry at least:

- a local semantic judgment;
- the source-grounded policy units authorizing it;
- the case evidence supporting it;
- a typed outcome;
- the compliance assertions required for the next transition.

### 3.3 Localization and Compilation-Loss Evaluation

We compare the same graph task under three policy representations: the complete source policy, the exact mapped source passages, and the compiled node instruction. This treatment ladder separates the observed effect of localization from the effect of rephrasing and compilation. A monolithic raw-policy condition provides the overall execution baseline, while graph control is evaluated separately from semantic correctness.

## 4. Starting Point for the Formal Object

### 4.1 Typed Execution Graph

An initial definition of the execution graph is:

$$
G = (V, E, \mathcal{S}, \mathcal{C}, \Pi, \Delta)
$$

where:

- $V$ is the set of execution nodes;
- $E$ is the set of reviewed control transitions;
- $\mathcal{S}$ is the typed state schema;
- $\mathcal{C}$ is the set of skills, tools, and other business capabilities;
- $\Pi$ contains policy provenance, evidence requirements, and compliance constraints;
- $\Delta$ defines coordinator-owned transition, retry, and termination semantics.

The execution contract of node $v$ can be written as:

$$
N_v = (P_v, X_v, O_v, C_v, Q_v, B_v)
$$

where:

- $P_v$ is the node-relevant subset of mapped governing units and their source context;
- $X_v$ is the node-visible state projection and typed input;
- $O_v$ is the permitted semantic outcome set;
- $C_v \subseteq \mathcal{C}$ is the node-visible skill and tool set;
- $Q_v$ contains evidence and compliance admission conditions;
- $B_v$ defines attempt budgets, escalation, and termination rules.

The model produces a local result $r_v$. The coordinator validates that result and applies the transition function. The model cannot return a next-node identifier directly.

### 4.2 Result Admission

A minimum condition for admitting a result into finalized execution history can be represented as:

$$
\mathrm{Accept}(v, r_v, s) =
\mathrm{Schema}_v(r_v)
\land \mathrm{Evidence}_v(r_v, s)
\land \mathrm{Compliance}_v(r_v, s)
\land \mathrm{Capabilities}(r_v) \subseteq C_v
$$

This condition defines control-layer admission. It does not establish source-unit retention, policy adherence, or the semantic correctness of the model judgment, nor does it imply that external business side effects are transactionally committed.

### 4.3 Three Sources of Authority

The authority model supports the node contract rather than forming a separate paper thesis:

1. **Policy authority:** nodes, transitions, conditions, and state requirements should remain traceable to audited governing units and source locators.
2. **Human authority:** auditors may review and amend the policy-derived contract, and skills, tools, or operational guidance absent from policy may enter through reviewed runtime configuration.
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

## 6. Measurement, Hypotheses, and Research Questions

### 6.1 Policy Representation as a Bottleneck

Let $P$ be the complete authoritative policy text presented to the monolithic baseline. Policy-to-graph compilation does more than segment $P$: it selects, combines, and rephrases source material into a node-local representation $z_v=C_v(P)$. This transformation may remove irrelevant context, but it may also omit or distort information needed at node $v$.

Token count measures textual payload under a tokenizer; it does not measure semantic information. The task-relative ideal is sufficiency. If $x_v$ is the case evidence and state available at node $v$, and $y_v$ is the correct semantic result, an ideal node representation would satisfy:

$$
p(y_v\mid P,x_v)=p(y_v\mid z_v,x_v).
$$

The paper does not claim to prove or estimate this equality from one policy. It evaluates sufficiency behaviorally by comparing task accuracy under controlled policy representations.

### 6.2 Operational Governing-Unit Standard

The current policy-to-graph authoring protocol already creates semantic segments, segment locators, a source-item ledger, and one of four dispositions for each item: `node`, `memory`, `descriptive`, or `excluded`. The study uses this implemented ledger as its operational starting point rather than claiming a unique natural decomposition of policy meaning.

For measurement, a governing unit is a source-grounded proposition whose removal or alteration could change runtime behavior. The protocol must freeze these rules before the experiment:

- keep a condition with the action or outcome it governs;
- split obligations only when they can be satisfied or violated independently;
- record an operative exception separately from the rule it overrides;
- keep a threshold, definition, or reference value within its rule unless it independently governs several rules;
- merge semantic duplicates while retaining all source locators;
- exclude headings, rationale, formatting, and non-operative examples;
- extract operative cross-referenced content while treating the pointer itself as provenance rather than a second unit.

Let $\mathcal{U}(P)$ contain the operative units assigned to runtime nodes or reusable policy memory. The operational policy load is:

$$
L(P)=|\mathcal{U}(P)|.
$$

$L(P)$ is a count produced by the declared authoring standard. It is not a Shannon-information measure or graph-independent semantic ground truth. The detailed split and merge rules above are proposed measurement refinements; they are not all mechanically enforced by the current compiler and must be implemented or applied through a frozen review protocol before evaluation.

### 6.3 Full-Policy and Node Payload

Let $T$ be the tokenizer used by the experimental model. Within one experiment, the same tokenizer is used for all conditions. Define:

$$
B=T(P),
$$

where $B$ is the complete policy payload presented to the monolithic or full-policy condition. For node $v$, let $S_v$ be the concatenation of its unique mapped source passages and let $z_v$ contain all policy-bearing instructions actually shown at the node. Define:

$$
s_v=T(S_v),
\qquad
b_v=T(z_v).
$$

The primary node-level payload ratio is:

$$
r_v=\frac{b_v}{B}.
$$

For an execution trace $\tau$, report the worst-case per-call policy-payload reduction and cumulative node policy payload:

$$
R(\tau)=1-\frac{\max_{v\in\tau}b_v}{B},
\qquad
C(\tau)=\sum_{v\in\tau}b_v.
$$

$R(\tau)$ measures localization at the largest node call; $C(\tau)$ captures the fact that finer decomposition may reduce per-call payload while increasing cumulative work. Neither quantity establishes semantic preservation.

### 6.4 Localization Gain and Compilation Loss

Use the same graph, coordinator, node objective, model, tools, case evidence, and budgets while varying only the policy representation available at each node:

1. **Full policy ($F$):** every node receives the complete source policy $P$.
2. **Exact local source ($S$):** every node receives only its unique mapped source passages, without policy rephrasing.
3. **Compiled node instruction ($C$):** every node receives the self-contained instruction produced by the policy-to-graph process.

Let $Q_F$, $Q_S$, and $Q_C$ denote externally scored task accuracy or task success under these conditions. Define the observed localization effect and compilation loss as:

$$
G_{\mathrm{loc}}=Q_S-Q_F,
\qquad
L_{\mathrm{comp}}=Q_S-Q_C.
$$

Their relationship is:

$$
Q_C-Q_F=G_{\mathrm{loc}}-L_{\mathrm{comp}}.
$$

A positive $G_{\mathrm{loc}}$ is evidence consistent with reduced large-context dilution. A positive $L_{\mathrm{comp}}$ indicates that rephrasing or compilation harmed performance; a negative value indicates that compilation clarified the source. The graph's net semantic benefit occurs only when localization gain exceeds compilation loss.

### 6.5 Diagnosing the Source of Failure

The three representations distinguish failure sources without pretending that token reduction measures retained meaning:

| Observed pattern | Most direct interpretation |
| --- | --- |
| Full policy succeeds but exact local source fails | The source-to-node selection omitted needed material |
| Exact local source succeeds but compiled instruction fails | Rephrasing or compilation lost or distorted needed information |
| Exact local source or compiled instruction outperforms the full policy | Evidence consistent with reduced context dilution or improved clarification |
| All three representations perform poorly | The source may be ambiguous or incomplete, or the model, evidence, task, or evaluator may be inadequate; targeted review is required |

A poorly written policy and a lossy compilation are different problems. If $P$ itself does not support a determinate answer, the graph cannot recover that authority safely; the authoring process should stop with `needs_review` rather than inventing a rule. Existing schema, topology, and source-item coverage validation establish structural consistency only. They do not prove that a node prompt is semantically sufficient.

Control conformance remains separate. The coordinator can enforce declared outcomes, routes, attempt limits, and termination even when the model's semantic result is wrong. Semantic accuracy must be measured using externally scorable cases or a limited targeted review, not inferred from a valid graph trace.

### 6.6 Hypotheses and Research Questions

The central hypothesis is:

> Source-grounded localization improves or preserves task accuracy when it removes irrelevant policy context, while compiled node instructions retain that benefit only when their task-relevant information loss is small enough.

- **RQ1 — Localization:** How does exact source localization change task accuracy relative to presenting the complete policy?
- **RQ2 — Compilation sufficiency:** How much accuracy is gained or lost when exact source passages are converted into self-contained node instructions?
- **RQ3 — Payload and granularity:** How do per-call payload, cumulative payload, task accuracy, and control conformance change with node granularity and policy load?

Graph retention, recovery, detailed cost attribution, and general policy-adherence scoring remain important secondary or future questions, but they should not dilute this localization-versus-loss hypothesis in the four-page paper.

## 7. Experimental Design

### 7.1 Four Core Conditions

Compare the following under the same model, base tools, cases, and declared budgets:

1. **Monolithic full policy:** one agent loop receives the complete source policy $P$ and jointly owns semantic reasoning and procedural control.
2. **Graph with full policy:** the coordinator owns graph control, but every node receives the complete source policy $P$.
3. **Graph with exact local source:** the same graph is used, but each node receives only the unique exact source passages mapped to that node.
4. **Graph with compiled node instructions:** the same graph is used, but each node receives the self-contained policy instruction produced by policy-to-graph compilation.

Conditions 2 through 4 must share graph topology, node objectives, coordinator behavior, case evidence, tools, and budgets. The evaluation harness must separate an invariant node task and result interface from the variable policy block so that only the full, exact-source, or compiled policy representation changes. Condition 2 versus condition 1 estimates the overall control-structure effect. Condition 3 versus condition 2 measures the observed effect of source selection and localization. Condition 4 versus condition 3 measures the effect of rephrasing and compilation. Capability, evidence-admission, recovery, and detailed cost ablations are deferred unless the central comparison is complete.

### 7.2 Data Strategy

- Use public tasks with externally checkable semantic outcomes or task success; do not create a general policy-adherence label set solely for this study.
- Freeze the policy-to-graph authoring procedure, source-item ledger, source-to-node mappings, graph, and node objectives before executing any of the four conditions.
- To test large-context dilution, create policy-load levels by adding genuine, case-inapplicable governing units while holding the node-relevant source passages, case evidence, and correct outcome fixed. Added verbosity, paraphrases, headings, and duplicates do not change $L(P)$.
- If a coherent controlled load transformation is unavailable, treat $L(P)$ and $B$ as observational strata rather than making a causal scaling claim.
- Run repeated trials because semantic results are stochastic, and compare $Q_F$, $Q_S$, and $Q_C$ on the same cases.
- Record policies that trigger `needs_review`, mapping failures, and human corrections instead of hiding construction failures inside execution results.
- Use internal banking data only for industrial external-validity evidence rather than as the sole source of causal evidence.
- Disclose the segmentation rules, aggregate $L(P)$, $B$, $s_v$, $b_v$, graph and node counts, task construction, source-to-node coverage, and evaluation procedure without disclosing protected policy content.

Do not make policy portfolios or policy conflicts the center of the first paper because the currently available evidence would be difficult to validate publicly.

### 7.3 Primary and Supporting Metrics

The short paper prioritizes:

- externally scored task accuracy or task success for $Q_F$, $Q_S$, and $Q_C$;
- localization effect $G_{\mathrm{loc}}$ and compilation loss $L_{\mathrm{comp}}$ with uncertainty intervals;
- control-conformance rate for graph-declared outcomes, transitions, attempt limits, and termination;
- full-policy payload $B$, node payloads $b_v$, worst-case per-call reduction $R(\tau)$, cumulative policy payload $C(\tau)$, and repeated-run reliability.

Source-item coverage, graph-generation pass rate, `needs_review` rate, and human correction are construction statistics. General source-policy adherence, unit-level conformance, capability isolation, latency, detailed financial cost, recovery, and fault injection are deferred unless independently scorable data already exist.

### 7.4 Short-Paper Ablations and Deferred Studies

The four-condition ladder is the primary mechanism analysis. Add at most one granularity comparison if the same source-to-node mappings can be merged or split without changing their operative content. More atomic nodes are not presumed better: they may reduce maximum per-call payload while increasing cumulative payload, calls, and handoff errors. Routing ablations, capability and admission decomposition, retry-policy comparisons, interruption and timeout injection, recovery tests, and detailed cost attribution belong in an appendix or later systems paper.

## 8. Current Implementation and Claim Boundaries

| Capability | Current status | Permitted wording |
| --- | --- | --- |
| Semantic-result and routing separation | Implemented | The model does not select the next node; the coordinator applies declared routing |
| Typed node results | Implemented | Result shape and bounded outcomes are validated; semantic correctness is not guaranteed |
| Node-level attempt budgets and terminal states | Implemented | Bounded control execution may be claimed |
| Fresh node attempts and node-level skill attachment | Implemented | Attempt isolation and skill scoping may be claimed; full context isolation may not |
| Graph-identity-bound history and recovery | Implemented | Finalized-history validation, atomic file replacement, and graph-consistent recovery may be claimed |
| Source-item dispositions and node citations | Partially implemented during authoring | The authoring schema requires `node`, `memory`, `descriptive`, or `excluded`, and `node` items are checked for node citations; the refined split/merge standard, memory-item source linkage, and semantic sufficiency are not mechanically validated |
| Compiled node-local instruction | Implemented | The executor presents the current node prompt, result requirement, and allowed outcomes; this is policy-payload localization, not complete context isolation because memory and other resources remain shared or broadly visible |
| Full-policy and exact-source graph conditions | Not implemented | The experimental harness must separate the invariant node task from the variable policy block and add controlled policy-representation variants before localization gain or compilation loss can be claimed |
| Payload measurement | Not implemented | A tokenizer-based measurement script must compute $B$, $s_v$, $b_v$, $R(\tau)$, and $C(\tau)$ before payload claims are reported |
| Typed transactional state | Not implemented | Failed attempts may contaminate shared memory; state-commit isolation may not be claimed |
| Enforced human approval and capability-version binding | Incomplete | A descriptive review process may not be presented as a runtime guarantee |
| Transactional external side-effect commit | Not implemented | “Commit” must mean finalized-history admission, not exactly-once business effects |
| Parallel branches, joins, and cycles | Not implemented | These are not current contributions |
| Accuracy, cost, and latency improvements | Not demonstrated | Controlled experiments are required |

Unimplemented mechanisms may remain part of the target system, but they become paper contributions only if implemented and evaluated before submission.

## 9. Difference from the Closest Work

### 9.1 COVENANT

[COVENANT](https://arxiv.org/abs/2607.25400) already places local interpretation in the model, graph traversal in a controller, and bounded context and property checks around nodes. Therefore, “the model owns meaning; code owns control” is not independently novel.

This paper should focus on the empirical question COVENANT does not adequately establish: whether source-grounded localization reduces large-context dilution enough to offset information lost during policy-to-node compilation, and how deterministic graph control changes execution behavior.

### 9.2 Other Directly Related Work

- [Compile, Then Page](https://arxiv.org/abs/2607.11346) already studies compilation, local context, and capability gating, so local context alone is not novel.
- [MASFactory](https://aclanthology.org/2026.acl-demo.35/) already supports natural-language generation of editable execution graphs, so graph generation is not the center of this paper.
- [Towards Enforcing Company Policy Adherence in Agentic Workflows](https://aclanthology.org/2025.emnlp-industry.41/) already compiles policy into tool-call guards, so policy grounding and tool compliance alone are insufficient novelty.
- [Natural-Language Policies to Executable Decisions](https://aclanthology.org/2026.acl-industry.114/) already separates semantic judgment from deterministic computation, so this paper must emphasize the measured localization-versus-compilation-loss trade-off across complete policy procedures.
- Another paper is already named [AgentFlow](https://arxiv.org/abs/2607.01640). The submission system should be renamed or should at least avoid using that name on its own.

See the full background review in [Graph-Structured Agent Literature](../../graph_engineering_agentflow_literature.md).

## 10. Claims to Avoid

- Do not present “Graph Engineering” as an established field with a shared definition.
- Do not present graph generation, additional agents, or graph orchestration itself as novel.
- Do not present the basic “model owns meaning; code owns control” split as unique.
- Do not present ambiguity preservation as an objective; human review resolves ambiguous source text into an explicit executable contract.
- Do not claim unimplemented context projection, transactional state, human approval, or parallel execution.
- Do not equate typed output with factual correctness, fewer hallucinations, or policy correctness.
- Do not describe finalized-history admission as transactional external side-effect commit.
- Do not use a successful trace or engineering tests to establish greater speed, accuracy, or efficiency.
- Do not call token count, compressed byte length, graph node count, or language-model surprisal a measure of semantic policy information.
- Do not report Shannon entropy or mutual information for a single fixed policy-graph pair; the information-theoretic role is task-relative sufficiency, not a semantic bit count.
- Do not treat source-unit traceability alone as proof that the graph preserves operative meaning.
- Do not infer semantic preservation from a shorter compiled prompt or from source-item coverage.
- Do not broadly claim that banking policies are more complex; report governing-unit load and textual payload under the same operational protocol used for public data.

## 11. Venue Scope and Writing Discipline

### 11.1 Four-Page Short Paper

The four-page version should retain one central proposition: node-local policy representations can reduce large-context dilution, but their net semantic benefit equals the localization gain minus the loss introduced by source selection and compilation. The formal object, runtime, and four-condition experiment must all serve that proposition. Problem Formulation should exclude detailed recovery, version management, transactional side effects, and general policy-adherence machinery. These topics should remain limitations or future extensions.

### 11.2 Industry-Track Version

An Industry Track version can expand production scale, policy change, expert review, operational recovery, capability governance, and deployment lessons, but it must provide disclosable aggregate evidence. Industry Track papers are not generally four-page papers, so the current call must be checked before submission.

### 11.3 Working Titles

> **Keeping Agents on Policy: Graph-Structured Execution Under Growing Policy Load**

Alternative:

> **Models Own Local Meaning, Code Owns Global Control: Node-Scoped Execution for Policy-Governed Agents**

## 12. One-Sentence Positioning

> We study whether compiling a complete policy into source-grounded node-local instructions reduces large-context dilution without losing task-relevant information, while a deterministic coordinator governs declared execution control.

## 13. Next Writing Tasks

1. Implement and freeze the governing-unit split/merge rules, including how operative exceptions, repeated statements, thresholds, and cross-references are handled.
2. Add source-item linkage for reusable memory values and retain exact source spans for every node in the authoring artifacts.
3. Build the three graph policy-representation conditions: full policy, exact mapped source, and compiled node instruction.
4. Implement the tokenizer-based payload measurement for $B$, $s_v$, $b_v$, $R(\tau)$, and $C(\tau)$.
5. Select public tasks with externally scorable outcomes, freeze the four conditions, and pilot $Q_F$, $Q_S$, and $Q_C$ before drafting Problem Formulation.

## 14. Publication Feasibility Assessment

The ranges below are subjective judgments based on the current positioning, implementation status, and evidence gaps. They are not historical venue acceptance rates and do not imply an acceptance guarantee. “Current” means submission with the existing implementation and evidence. “After core evidence” assumes that the central mechanisms are implemented, the four core conditions are evaluated, and the results support the main hypothesis.

| Submission direction | Current possibility | After core evidence | Decisive condition |
| --- | ---: | ---: | --- |
| ACL/EMNLP Findings short paper | 10%–20% | 30%–45% | The paper must show through a reproducible four-condition experiment that localization gains exceed compilation losses while task accuracy remains credible |
| ACL/EMNLP Industry Track | 15%–25% | 35%–55% | The paper must disclose credible production scale, expert evaluation, tool execution, and deployment lessons while retaining a public benchmark anchor |
| ICSE/ASE/FSE systems or tools direction | 10%–20% | 25%–40% | The paper must strengthen formal semantics, validators, state and recovery guarantees, and systematic fault injection |
| Relevant workshop or system demonstration | 45%–65% | 70%–85% | A complete engineering system, clear demonstration, and preliminary experiments could support a strong submission |

### 14.1 Positive Factors

- The problem comes from a real, highly constrained production environment rather than an artificial multi-agent task.
- The central hypothesis is specific: measure whether localization gain exceeds source-selection and compilation loss rather than broadly claiming that graphs outperform monolithic agents.
- The four core conditions can separate overall graph control, exact-source localization, and compiled rephrasing effects.
- The current system already provides important foundations, including typed results, coordinator-owned routing, bounded retry, and graph-bound history.
- Combining node-level skills, tools, policy basis, and case evidence has clear industrial value.

### 14.2 Primary Acceptance Risks

- COVENANT already covers local semantic judgment, controller traversal, and node checks, so the basic architectural separation is not independently novel.
- The full-policy and exact-local-source graph conditions, tokenizer measurement, and complete capability boundaries are not yet implemented.
- The current split/merge rules are not fully formalized or mechanically enforced, memory source-item linkage is incomplete, and there is no four-condition repeated-run result on a public benchmark.
- Internal banking data cannot be released; without a controlled public experiment, reviewers cannot independently validate the claimed improvement.
- If compiled nodes reduce payload but lose more accuracy than localization recovers, the central argument fails.
- If exact localization does not improve or preserve accuracy relative to full-policy exposure, the dilution hypothesis is unsupported and the paper should be reframed as a systems or deployment-experience paper.

### 14.3 Minimum Submission Evidence

1. Release the operational governing-unit segmentation rules and source-to-node mapping protocol, with at least one worked public example.
2. Complete the monolithic full-policy, graph full-policy, graph exact-source, and graph compiled-instruction conditions with comparable models, tools, cases, and budgets.
3. Report $Q_F$, $Q_S$, $Q_C$, localization gain, compilation loss, control conformance, and repeated-run uncertainty.
4. Report $L(P)$, $B$, $s_v$, $b_v$, $R(\tau)$, and $C(\tau)$ using the evaluated model's tokenizer.
5. Report graph-generation failures, `needs_review` cases, mapping omissions, and human corrections rather than treating every generated graph as semantically sufficient.
6. Use public externally scorable tasks as the primary evidence and internal policies only for external-validity evidence.

### 14.4 Overall Judgment

> **The current direction has genuine Findings or Industry Track potential, but it remains a competitive research plan rather than a paper with acceptance-level evidence. If exact localization improves or preserves accuracy relative to full-policy exposure, compiled node instructions retain that gain at substantially lower per-call payload, and deterministic coordination improves control conformance, the paper will have a moderate and credible publication possibility. Without those results, a workshop or system demonstration is the safer outcome.**
