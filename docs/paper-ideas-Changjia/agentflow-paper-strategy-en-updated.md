# Executable Policy Graph Paper Strategy — Revised

Updated: 2026-08-18 (notation simplified)  
Status: agreed research strategy; no changes made to `acl_latex.tex`

## 1. Locked Paper Direction

The paper will not present “Graph Engineering” as a settled research field or claim graph generation by itself as the central innovation. The formal object should be called a **typed execution graph**, **graph-structured execution**, or **executable policy graph**.

The paper is nevertheless architecture-centered. Its contribution is not reduced to a localization study. It studies whether policy-governed agents execute complete multistage procedures better when semantic reasoning is scoped to typed nodes and procedural authority is assigned to deterministic code.

Throughout the paper, “policy” is an umbrella term for authoritative governing instructions, including policies, SOPs, manuals, and guidance.

### 1.1 Central Idea

> We represent policy execution as a reviewable typed execution graph: nodes bind bounded semantic tasks to governing source, evidence obligations, permitted outcomes, scoped capabilities, and execution budgets, while edges encode reviewed control transitions. The model reasons within a node; a deterministic coordinator governs routing, retries, result admission, and termination.

The shortest execution boundary remains:

> **The model owns local meaning; code owns global control.**

The fuller paper positioning is:

> **Scoped-to-Comply turns a long policy from global prompt context into a reviewable execution contract: models resolve bounded policy decisions, while deterministic code preserves the authorized procedure.**

### 1.2 Central Research Claim

> **Graph-structured, node-scoped execution can improve policy-governed task execution by concentrating the governing context, evidence, and capabilities needed for the current decision, while a deterministic coordinator enforces the authorized procedure across decisions.**

The positive mechanism is that a monolithic agent repeatedly reconstructs the current stage, applicable policy, required evidence, available capabilities, valid next steps, and completion conditions. As governing context and interaction history grow, operative requirements compete with irrelevant, premature, or already-resolved material. A graph can expose those obligations when they become operative, and the coordinator can prevent semantic uncertainty from becoming procedural freedom.

Policy-to-graph construction remains a risk: selection and authoring can omit or distort a needed requirement. This risk is evaluated through exact-source and compiled-instruction ablations, but it is not the headline contribution.

### 1.3 Claim Hierarchy

The strategy distinguishes:

1. **System-level claim:** Scoped-to-Comply improves complete policy-governed execution in the evaluated settings.
2. **Mechanism-level interpretation:** improvement is associated with typed decomposition, coordinator-owned control, and concentrated node policy views.
3. **Construction-risk analysis:** source selection and node authoring may preserve, clarify, or weaken policy meaning.
4. **Universal guarantee:** not claimed.

### 1.4 Production Gap

Public benchmarks provide necessary and reproducible evidence but generally cover bounded workflows. Production policy execution may combine:

- more independently testable governing requirements;
- more exceptions and operative cross-references;
- deeper chains of policy-dependent decisions and actions;
- longer interaction histories;
- policy-bound skills, tools, and business capabilities;
- policy justification, case evidence, and operational compliance conditions.

The paper should report these properties directly rather than broadly asserting that banking policies are “more complex.” Governing-unit count characterizes policy under a declared segmentation protocol; tokenizer length measures textual payload, not semantic information.

## 2. Problem to Solve

### 2.1 Monolithic Policy Execution

A monolithic agent jointly owns semantic judgment and procedural progression. During every turn it must recover:

- the current objective and stage;
- the governing requirements applicable now;
- required evidence;
- available and authorized tools;
- valid next steps;
- completion and escalation conditions.

As policy and history grow, this can lead to omitted requirements, loss of task focus, illegal routes, unauthorized capability use, unsupported conclusions, and propagation of unvalidated judgments.

### 2.2 Research Problem

Given a policy, case state, and executable capabilities, construct and execute a typed policy graph in which each model call solves one bounded semantic problem, while a deterministic coordinator enforces graph-declared routes, bounded retries, result admission, and termination.

The central question is:

> **Can policy-governed agents comply better by reasoning within scoped semantic nodes while deterministic code governs the complete execution procedure?**

The mechanism question is subordinate but necessary:

> **Does concentrating currently operative policy at a node make semantic judgments more accurate than presenting the complete policy, and does policy-to-node authoring retain that advantage?**

## 3. Three Paper Contributions

### 3.1 Typed Executable Policy Graph

We formalize policy execution through typed nodes, permitted transitions, bounded results, evidence obligations, capability bindings, budgets, and reviewed mappings from governing source to graph contracts. The graph is not merely a workflow visualization. It is a reviewable execution contract through which policy obligations become inspectable runtime structure.

Source policies may be ambiguous, incomplete, or operationally underspecified. Human review can amend nodes, transitions, evidence obligations, and capability bindings before execution. The objective is to resolve ambiguity at the contract boundary rather than asking the runtime model to reconstruct the procedure freely.

### 3.2 Compliance-Carrying Execution Runtime

The model returns a typed semantic result rather than a next-node identifier. The coordinator exclusively applies declared routing, retry, admission, and termination rules. A material node contract can carry:

- the bounded semantic task;
- policy provenance;
- case-evidence obligations;
- a typed result or outcome space;
- permitted capabilities;
- downstream control conditions;
- attempt and escalation budgets.

“Compliance-carrying” does not mean that structural validation proves semantic correctness. It means that policy basis, evidence obligations, and procedural constraints are explicit parts of the execution contract rather than implicit global prompt instructions.

### 3.3 System and Mechanism Evaluation

The evaluation has two levels:

1. **Whole-system comparison:** monolithic full-policy execution versus the complete graph-compiled architecture.
2. **Fixed-graph mechanism analysis:** full policy, exact mapped source, and authored node instruction under the same graph.

This design evaluates complete policy execution while also explaining whether node scoping helps and whether policy-to-node authoring preserves or strengthens that benefit.

### 3.4 Candidate Contribution Paragraph

> We introduce **Scoped-to-Comply**, a source-grounded graph architecture for policy-governed LLM agents. First, we define typed executable policy contracts that bind bounded semantic tasks to governing source, evidence obligations, permitted outcomes, capabilities, and admissible transitions. Second, we implement a compliance-carrying runtime in which models produce local typed judgments while a deterministic coordinator controls result admission, routing, retries, and termination. Third, we evaluate complete policy execution against a monolithic full-policy baseline and use fixed-graph policy-view ablations to identify how node scoping and policy-to-node authoring affect task success, control conformance, reliability, and governing payload.

## 4. Minimal Formal Object and Execution Boundary

### 4.1 Paper-level notation

Let $P$ be an authoritative policy and let $G=(V,E)$ be its fixed, reviewed execution graph. Each node already specifies its bounded task, visible inputs, result schema, downstream handoff, permitted capabilities, outcomes, routing, and attempt limits. These fields are important to the implementation, but a separate symbol for each one is unnecessary in a four-page paper.

At node $v$, the model receives case state and evidence $x_v$ and one policy view $\phi_v^a$:

$$
\hat y_v^a=f_\theta(x_v,\phi_v^a),
\qquad a\in\{F,S,C\}.
$$

After structural validation, the coordinator applies the declared graph transition:

$$
v'=\delta_G(v,\hat y_v^a).
$$

The model produces a local semantic result; it does not emit a next-node identifier. State transfer, retries, admission, and termination are fixed by the node and coordinator contract and can be described in prose.

### 4.2 Authority and correctness boundary

The graph contract combines three authorities:

1. **Policy authority:** nodes and transitions remain traceable to authoritative source.
2. **Human authority:** reviewers resolve ambiguity and approve operational bindings not supplied by the source.
3. **Runtime authority:** the model returns local results; the coordinator owns routing, retries, finalized-history admission, and termination.

Structural admission checks result shape, allowed outcomes, legal routes, and attempt limits. These checks establish control conformance, not semantic correctness. Policy basis explains why a result is authorized; case evidence explains why the current case satisfies the policy condition.

## 5. Policy Views and Prompt Factoring

### 5.1 Three policy views

Policy2graph first maps exact source passages to nodes and then authors a self-contained node instruction. The paper does not need separate mathematical functions for these authoring stages. For node $v$, define only the resulting policy views:

$$
\phi_v^F=P,
\qquad
\phi_v^S=S_v,
\qquad
\phi_v^C=C_v.
$$

- $P$ is the complete canonical policy.
- $S_v$ is the exact source text mapped to node $v$, copied from `policy.md` in source order without rewriting.
- $C_v$ is the policy2graph-authored policy instruction for the node.

The repository command named `compile` performs deterministic package lowering and validation. In the paper, “policy-to-node authoring” is clearer than introducing another compiler symbol.

### 5.2 Exact local source

Exact local source is node-relative, not necessarily contiguous. A node may depend on passages from several policy sections. The experimental builder should preserve exact wording, order, and locators; deduplicate repeated passages; retain operative exceptions and cross-referenced content; and include source supporting policy-defined memory values consumed by the node.

The current authoring plan already records source-item text and node `source_item_ids`. Source linkage for reusable policy memory remains an implementation gap that must be fixed or frozen manually before the exact-source condition is treated as complete.

### 5.3 Factoring the existing prompt

The existing node prompt is **factored, not deleted**:

```text
Stable task and input interface
+
Variable governing-policy block
+
Stable result, outcome, and downstream-state interface
```

The stable parts tell the model what operation it is performing, what evidence it may use, what output it must return, which values later nodes consume, and which outcomes are permitted. Only governing conditions, thresholds, exceptions, and decision rules vary between $P$, $S_v$, and $C_v$.

Condition F therefore means the stable node contract plus the complete policy. It does not mean retaining the full compiled rule prompt and appending `policy.md`, which would duplicate the answer-bearing instruction. The graph remains policy-derived and fixed; the ablation isolates only the policy-bearing text shown at the current node.

The experimental harness must audit `prompt`, `result_requirement`, outcome descriptions, guidance, memory definitions, skills, and tool documentation for leaked policy criteria. A frozen sidecar is sufficient; the production graph schema need not change for the first experiment.

### 5.4 Optional governing-load description

The authoring ledger may still provide an operational governing-unit count $L(P)$, and tokenizer length may describe textual payload. Neither is required in the core formalism, and neither should be presented as semantic information. Use them as descriptive or observational moderators unless a benchmark supports a controlled load manipulation.

## 6. Measurement and Research Questions

### 6.1 Four observable conditions

Use short labels throughout the paper:

| Label | Condition |
| --- | --- |
| $M$ | Monolithic agent with the complete policy |
| $F$ | Fixed graph; every node receives the complete policy |
| $S$ | Same graph; every node receives exact mapped source |
| $C$ | Same graph; every node receives the authored instruction |

The main system comparison is $C$ versus $M$. The ladder $M\rightarrow F\rightarrow S\rightarrow C$ provides the explanatory ablations.

### 6.2 Task success

Use $Q_a$ only as shorthand for benchmark-native task success under condition $a$:

$$
Q_a=\frac{1}{N}\sum_{i=1}^{N}\operatorname{Eval}(\tau_i^a),
\qquad a\in\{M,F,S,C\}.
$$

$\operatorname{Eval}$ is the benchmark's external evaluator, normally returning 0 or 1. If tasks are repeated, $N$ counts all evaluated task-run pairs. Report results per policy or domain and as a macro-average; policy and repetition indices are not needed in the main equation.

Interpret the differences as follows:

| Comparison | Interpretation |
| --- | --- |
| $Q_C-Q_M$ | End-to-end system effect |
| $Q_F-Q_M$ | Graph decomposition and coordinator-control effect |
| $Q_S-Q_F$ | Net exact-source selection and scoping effect |
| $Q_C-Q_S$ | Incremental node-authoring effect |

The $S-F$ comparison is not a pure causal measure of context competition because source selection and scoping occur together.

### 6.3 Other reported outcomes

Do not collapse complete execution into one weighted score. Report separately:

- **control conformance:** valid result shape, declared outcome, legal route, attempt budget, and declared termination;
- **repeated-run reliability:** benchmark-native `pass^k`, all-runs-success, or another predeclared measure;
- **policy payload:** full-policy tokens, maximum policy tokens at a node call, and cumulative policy tokens across a trace;
- **node accuracy:** only where an independent node-level checker exists.

Tokenizer counts measure textual payload, not semantic preservation. Detailed payload equations can be placed in the evaluation section or appendix if space permits.

### 6.4 Research Questions

- **RQ1 — End-to-end policy execution:** Does Scoped-to-Comply improve task success, control conformance, and repeated-run reliability relative to monolithic full-policy execution as governing load increases?
- **RQ2 — Policy scoping:** Holding the graph fixed, how does exact node-relevant source rather than the complete policy affect task success?
- **RQ3 — Executable node contracts:** Do policy2graph-authored node instructions preserve or improve exact-source behavior while reducing policy payload per call?

## 7. Experimental Design

### 7.1 Four Core Conditions

1. **M: Monolithic full policy.** One agent receives the complete policy and jointly owns semantic reasoning and procedural progression.
2. **F: Graph with full policy.** The fixed node contract and coordinator remain unchanged; the policy block contains the complete canonical policy.
3. **S: Graph with exact local source.** The same node contract receives exact copied passages mapped to that node.
4. **C: Graph with authored node instruction.** The same node contract receives the policy-bearing portion of the policy2graph-authored instruction.

The primary system comparison is M versus C. F/S/C form the mechanism ladder.

### 7.2 Stable Node Contract and Variable Policy Block

Across F, S, and C, hold constant:

- graph topology and node sequence;
- node task identity, inputs, and evidence access;
- typed result schema and allowed outcomes;
- required downstream state writes and consumers;
- tools, skills, and capability permissions;
- coordinator routing, retries, and budgets;
- model, decoding settings, and trial count.

Vary only the governing-policy block. The existing prompt must be factored into the stable contract and policy-bearing text; it is not removed wholesale.

A frozen sidecar should minimally record:

```json
{
  "node_id": "check_current_base_pay",
  "task_shell": "Evaluate the current-base-pay check using the available paystub evidence.",
  "result_schema": {
    "finding": ["valid", "invalid", "insufficient_evidence"]
  },
  "state_writes": {
    "base_pay_finding": "structured_result.finding"
  },
  "allowed_outcomes": [],
  "source_item_ids": ["item_base_rule", "item_base_formula"],
  "compiled_policy_block": "Normally calculate base pay as rate multiplied by hours ..."
}
```

For Decide nodes, `allowed_outcomes` is fixed and the coordinator maps the returned outcome to the next node. For Observe and Process nodes, the successor is fixed. If downstream values are currently passed through prompt-directed memory writes, keep those obligations identical across treatments and report that deterministic typed state commit remains unimplemented.

### 7.3 Multi-Policy Data Strategy

The study should use multiple public benchmark policies or domains, including adapted $\tau^2/\tau^3$ tasks where the policy, tools, and external evaluator can be aligned with the graph runtime. Internal banking policies should provide external-validity evidence rather than the sole basis of the paper.

For every policy $P$:

1. run policy2graph once;
2. review and freeze the graph, authoring plan, source mappings, node objectives, result interfaces, capabilities, and budgets;
3. derive all four conditions from those frozen materials;
4. execute the same cases and repeated trials;
5. report per-policy results and macro-averages.

Policies that trigger `needs_review`, mapping failures, or human corrections must be recorded as construction outcomes rather than silently removed.

### 7.4 Exact-Source Construction

Condition S uses exact source-item text from the authoring plan. For every node:

- sort cited items by canonical policy order;
- concatenate each unique source span once;
- retain locators;
- include source-linked static values and required cross-references;
- do not paraphrase;
- do not add conclusions absent from source.

The current plan lacks complete source-item linkage for reusable policy memory. Add that linkage before claiming Graph-S covers all policy-bearing input used by a node. Exact source governs how the node reaches a result; the fixed output, state-write, and routing contracts govern how that result is expressed and passed onward.

### 7.5 Evaluation and Analysis

Report:

- task success under all four conditions;
- control conformance for graph conditions;
- repeated-run reliability;
- full-policy, exact-source, and compiled-instruction payloads, including maximum per-call and cumulative payload;
- paired treatment differences with uncertainty intervals;
- per-policy and macro-averaged results;
- generation, review, and correction statistics.

Paired failure patterns provide the most useful mechanism analysis:

| Pattern | Interpretation |
| --- | --- |
| S succeeds, F fails | Evidence consistent with useful policy scoping |
| F succeeds, S fails | Exact-source selection was insufficient for that case |
| C succeeds, S fails | Node authoring likely clarified or operationalized the source |
| S succeeds, C fails | Node authoring likely omitted or distorted useful content |
| Graph trace conforms but task fails | Structural control did not imply semantic correctness |
| Graph trace violates declared control | Runtime or harness defect |

Use repeated runs and paired bootstrap confidence intervals or another predeclared paired uncertainty procedure. Avoid interpreting small aggregate differences without domain-level and discordant-case analysis.

### 7.6 Governing-Load Analysis

Do not require synthetic distractor units for the first paper. Report naturally occurring variation in:

- governing-unit count under the frozen protocol;
- full-policy token payload;
- exact-source/full-policy ratio;
- node count;
- realized trace length.

Any relationship between these variables and treatment effects is observational unless a benchmark supplies a valid controlled load manipulation.

### 7.7 Short-Paper Ablations and Deferred Studies

The four-condition ladder is the primary ablation. Add at most one node-granularity comparison if nodes can be merged or split while preserving operative content.

Defer unless already available:

- formal non-inferiority margins;
- synthetic distractor-policy construction;
- general policy-adherence annotation;
- transactional side-effect guarantees;
- complete information-flow isolation;
- recovery and fault-injection studies;
- parallel branches, joins, and cycles;
- detailed financial cost attribution.

## 8. Correctness Boundary

### 8.1 Control Correctness

Control correctness can be checked using schema validation, graph validation, property tests, and trace inspection:

- only declared transitions appear;
- outcomes belong to declared spaces;
- attempts remain within budget;
- termination follows declared paths;
- history agrees with graph identity and order;
- the model does not directly select an undeclared successor.

### 8.2 Semantic Correctness

Semantic correctness requires external evaluation or targeted independent review:

- whether policy conditions were interpreted correctly;
- whether policy basis authorizes the result;
- whether evidence exists and supports it;
- whether tool execution produced the expected business state;
- whether the final task outcome is correct;
- whether repeated runs remain reliable.

The core boundary is:

> **Deterministic control is conditional on an accepted semantic result; the model itself remains stochastic and may be wrong.**

## 9. Current Implementation and Claim Boundaries

| Capability | Current status | Permitted wording |
| --- | --- | --- |
| Semantic-result and routing separation | Implemented | The model returns a bounded result; the coordinator applies graph-declared routing |
| Typed node results | Implemented | Result shape and outcome membership are validated; semantic correctness is not guaranteed |
| Attempt budgets and terminal states | Implemented | Bounded control execution may be claimed |
| Fresh node attempts | Implemented | Each node attempt is executed through a fresh bounded agent invocation |
| Node-level skill attachment | Implemented | Selected skills can be scoped by node; complete capability isolation should not be overstated |
| Graph-bound finalized history and resume checks | Implemented | Graph-consistent finalized history and recovery validation may be claimed |
| Source-item dispositions and node citations | Implemented in authoring contract, with structural checks | Exact source items and node mappings may support Graph-S; semantic completeness is not guaranteed |
| Source linkage for reusable policy memory | Incomplete | Must be added or frozen manually before exact-source completeness is claimed |
| Compiled node instruction | Implemented | Current node prompts provide the C starting point |
| Stable node-contract factoring | Not implemented | Task/input, result/outcome, downstream-state, and policy-bearing fields must be separated for a clean F/S/C ablation |
| Downstream state-write interface | Partially prompt-driven | Required writes and consumers must be frozen across treatments; deterministic typed state commit is not yet implemented |
| Full-policy and exact-source graph views | Not implemented | Must be added in the experimental harness |
| Payload measurement | Not implemented | A tokenizer-based script is required |
| Full context projection | Incomplete | Node policy prompt and skills can be scoped, but memory, history, resources, and other channels are not fully minimized per node |
| Evidence-reference semantic verification | Not implemented | Evidence-reference presence is not proof that the evidence exists or supports the judgment |
| Transactional external side effects | Not implemented | Finalized-history admission is not exactly-once business commit |
| Accuracy, reliability, payload, or cost improvement | Not demonstrated | Controlled experiments are required |

Unimplemented mechanisms may remain target-system features, but they become paper contributions only when implemented and evaluated.

## 10. Difference from the Closest Work

### 10.1 Architectural Precedent

COVENANT and related systems already place local interpretation in a model and graph traversal or checks in a controller. Therefore the phrase “the model owns meaning; code owns control” is a useful execution boundary but not independently sufficient novelty.

The contribution must be the integrated source-grounded execution contract, its node-level policy/evidence/capability bindings, the compliance-carrying runtime, and the complete policy-execution evaluation.

### 10.2 Directly Related Directions

- **Compile, Then Page** studies executable SOP programs, active context, and capability gating; local context alone is not novel.
- **MASFactory** and workflow-generation systems show that editable execution graphs can be generated from language; graph generation alone is not the center.
- **Company-policy guard systems** compile policies into tool-call checks; the paper must show value beyond isolated action guards.
- **Natural-language policy to executable decisions** separates model judgment from deterministic computation in a domain-specific production system; this paper emphasizes general multistage contracts and complete execution.
- A separate recent work is already named **AgentFlow**; the submission system should use **Scoped-to-Comply** or another distinct name.

## 11. Claims to Make and Claims to Avoid

### 11.1 Claims Supported if Results Are Positive

- Scoped-to-Comply improves benchmark-native task success relative to monolithic full-policy execution in the evaluated domains.
- Deterministic coordination improves or guarantees the measured graph control-conformance properties.
- Exact node source changes task behavior relative to full-policy exposure under a fixed graph.
- Policy2graph-authored instructions preserve, improve, or reduce exact-source task success by the measured amount.
- Node policy views reduce maximum per-call policy payload, with the reported cumulative-payload trade-off.

### 11.2 Claims to Avoid

- Do not present “Graph Engineering” as an established field.
- Do not claim that graph generation or the model/code split is unique.
- Do not equate typed outputs or legal traces with factual or policy correctness.
- Do not call benchmark task success complete policy adherence unless the evaluator actually checks that property.
- Do not infer semantic preservation from source-item coverage or shorter prompts.
- Do not treat token count, graph size, or governing-unit count as semantic information.
- Do not claim complete context or capability isolation where shared memory, history, resources, or tools remain visible.
- Do not call finalized-history admission transactional external commit.
- Do not claim scaling causality from observational policy-load variation.
- Do not claim accuracy, cost, latency, or reliability improvements before the controlled experiments.

## 12. Venue Scope and Writing Discipline

### 12.1 Four-Page Short Paper

The four-page paper should retain one coherent system proposition:

> **Policy-governed execution can improve when semantic decisions are scoped to typed, source-grounded nodes and deterministic code preserves the authorized procedure.**

The formal object, runtime, whole-system baseline, and fixed-graph ablations should all serve that proposition.

The paper should include:

- one concise graph/node formalization;
- the model-versus-coordinator boundary;
- M versus C as the central comparison;
- F/S/C as mechanism ablations;
- task success, control conformance, reliability, and payload;
- a clear semantic-correctness limitation.

Detailed recovery, version governance, transactional state, general policy-adherence machinery, and industrial deployment operations should remain limitations or future work.

### 12.2 Industry-Track Version

An Industry Track paper can expand:

- production policy scale;
- expert review and correction;
- policy change and versioning;
- operational recovery;
- capability governance;
- tool side effects;
- deployment lessons and aggregate banking evidence.

### 12.3 Introduction Improvement

The current introduction already establishes the authorized-procedure problem and the model/control split. Its final paragraph should add the central comparison and mechanism ladder. Candidate wording:

> We introduce **Scoped-to-Comply**, a graph-structured architecture for policy-governed LLM agents. It transforms authoritative policy into reviewable typed execution contracts that bind each semantic decision to its governing context, evidence obligations, permitted capabilities, bounded outcomes, and admissible transitions. At runtime, the model resolves local policy meaning, while a deterministic coordinator owns routing, retries, result admission, and termination. We evaluate whether this architecture improves end-to-end policy execution relative to a monolithic full-policy agent, measuring semantic task success and deterministic control conformance separately. Holding each generated graph fixed, policy-representation ablations then examine whether concentrating policy information at the current node improves semantic decisions and whether policy-to-node authoring preserves or strengthens that benefit.

### 12.4 Working Titles

Primary:

> **Scoped to Comply: Graph-Structured Execution with Policy-Bound Context for LLM Agents**

Alternative:

> **Models Own Local Meaning, Code Owns Global Control: Scoped Execution for Policy-Governed Agents**

## 13. One-Sentence Positioning

> **We study whether policy-governed agents execute complete procedures more accurately and compliantly when source-grounded semantic decisions are scoped to typed graph nodes and deterministic code owns global execution control.**

## 14. Next Implementation and Writing Tasks

1. Factor and freeze every experimental node into task/input, typed result/outcome, downstream-state, and variable policy components.
2. Audit result requirements, outcomes, guidance, memory, skills, and tools for policy-rule leakage.
3. Complete source-item linkage for reusable policy memory and freeze downstream producers and consumers.
4. Build F, S, and C policy-view variants from one frozen graph and stable node contract.
5. Implement the monolithic M baseline with comparable model, policy, tools, cases, and budgets.
6. Implement tokenizer-based payload measurement.
7. Adapt public $\tau^2/\tau^3$ policies, tools, tasks, and evaluators to the runtime while preserving benchmark semantics.
8. Run a small repeated-trial pilot before scaling.
9. Report policy2graph construction failures, `needs_review` cases, human corrections, and excluded policies.
10. After the strategy and pilot are stable, draft Section 2 and revise the introduction contribution paragraph.

## 15. Publication Feasibility Assessment

The paper has a credible short-paper or Industry Track path if the evidence supports the integrated claim. The decisive result is not merely lower prompt payload. It is a coherent pattern in which:

- C improves or preserves task success relative to M;
- graph traces satisfy the declared control contract;
- S improves or preserves task behavior relative to F often enough to support the scoping mechanism;
- C preserves or improves S behavior at substantially lower per-call payload;
- construction failures and human corrections are disclosed.

### 15.1 Positive Factors

- The problem arises from real policy-governed deployment needs.
- The architecture has an explicit source, evidence, capability, result, and control contract.
- The repository already implements typed results, coordinator-owned routing, bounded attempts, and graph-bound history.
- The four-condition ladder connects a broad system claim to interpretable mechanism ablations.
- Public benchmark evidence can be combined with industrial external validity.

### 15.2 Main Risks

- Close work already covers graph compilation, local context, and controller-owned execution.
- Clean task-shell/policy-block separation is not yet implemented.
- Exact source linkage for memory and cross-references is incomplete.
- Public benchmark adaptation may change task semantics if not carefully audited.
- If C does not improve end-to-end execution, the paper may need to become a systems characterization rather than an improvement paper.
- If S is worse than F, the source-selection protocol requires revision before claiming a scoping advantage.

### 15.3 Minimum Submission Evidence

1. A public worked example of the typed policy contract and source mapping.
2. M, F, S, and C under comparable models, cases, tools, and budgets.
3. Per-domain and macro task success with paired uncertainty.
4. Control-conformance and repeated-run reliability.
5. Full, maximum-per-node, and cumulative policy payload.
6. Construction pass rate, `needs_review` rate, mapping omissions, and human corrections.
7. A limitations statement separating control conformance from semantic policy correctness.

### 15.4 Overall Judgment

> **The strongest paper is an integrated architecture-and-evaluation paper: Scoped-to-Comply improves complete policy-governed execution by combining typed node contracts, node-scoped policy reasoning, and deterministic global control. The full/source/compiled ablations explain when and why that improvement appears, but they do not replace the broader contribution.**
