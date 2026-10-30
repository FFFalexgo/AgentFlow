# STAGE: Paper Direction and Research Narrative

## 1. Working Title

**STAGE: Local Reasoning with Stateful Execution for Reliable Enterprise Agents**

## 2. Central Idea

**Central question:** How should an LLM execution system be designed to reliably carry out complex enterprise workflows?

> STAGE combines typed task nodes, shared execution memory, document tools, and deterministic orchestration into an integrated execution system. We evaluate whether this design improves reliable workflow completion and investigate selected architectural choices.

**Design principle:** Localize the decision. Preserve the task state. Let the runtime coordinate execution.

The paper is a systems contribution centered on integrated engineering design. Typed task nodes bound model responsibilities, shared state preserves reusable information, document tools provide evidence access, and the runtime validates results and coordinates procedural progression. Explain how these components work together to execute enterprise procedures.

The empirical argument uses the existing experimental design: baseline versus STAGE with the same model, available fixed-graph ablations of policy scope and routing ownership, repeated-run evaluation, and analysis by execution-chain length. Updated results and an additional enterprise dataset can extend this evidence without introducing new experimental conditions.

Affordability and traceability explain the industrial significance. The main demonstrated claim concerns reliable completion. Claims of lower operating cost, reduced latency, or improved audit effectiveness require corresponding measurements already available in the results; they are not prerequisites for the paper's central argument.

The industrial context is an internal banking pilot or shadow deployment. Present that context as motivation for the system design and distinguish it from the controlled evaluations that provide quantitative evidence.

## 3. Narrative

### The problem: interdependent semantic decisions

An agent can make a correct local judgment yet fail to complete the business process that depends on it. Enterprise policy execution connects semantic judgments through conditional rules and cross-step dependencies. Deployment requires consistent completion, an acceptable operating budget, and evidence that supports review. These requirements motivate the paper; the experiments focus on execution reliability.

### The tension: semantic reasoning and coordination burden

A monolithic agent must interpret policy and evidence while retaining relevant facts, tracking progress, and choosing subsequent actions. Its observed workflow performance therefore reflects both model capability and the execution responsibilities assigned to it.

The design question is how to integrate bounded semantic reasoning, information persistence, evidence access, and procedural control into a reliable execution system. Localizing decisions creates information handoffs, so shared state remains an essential design component. The current experiments do not isolate its individual effect or its interaction with localization.

### The approach: an integrated execution design

STAGE organizes these responsibilities through four cooperating mechanisms:

| Mechanism | Role in the paper's argument |
|---|---|
| **Executable policy graph and typed task nodes** | Defines permitted transitions and distinct contracts for observation, processing, and decision tasks. |
| **Structured execution memory** | Carries reusable case facts and intermediate decisions across steps. |
| **Managed document access** | Provides interfaces for discovering and accessing task evidence while managing repeated reads. |
| **Runtime coordination** | Validates structured results, applies accepted state updates, and follows declared control rules. |

Explain these mechanisms through one running business example and one execution cycle: obtain the current task state, perform a local judgment using relevant policy and evidence, return a structured result and proposed state update, and advance under runtime coordination. Describe execution records and evidence references as concrete support for review. The example demonstrates how the system fits together; it does not require a separate experiment.

### The research payoff: execution structure and model capability

Use comparisons that hold the model and task conditions fixed to show whether execution organization changes end-to-end performance. Use the evaluated model set to describe variation in benefits, and the existing chain-length analysis to examine where gains and remaining failures occur.

The supported payoff is that workflow performance can improve without changing the underlying model. Favorable comparisons across models can illustrate the importance of execution design, but do not by themselves establish lower operating cost or measure intrinsic model capability.

## 4. Proposed Novelty

> An integrated execution framework for enterprise workflows, supported by evaluation of the complete system and controlled analysis of selected architectural choices.

The integrated system is the main contribution. Explain the engineering choices behind task contracts, memory, document access, and orchestration, and how they work together. Explicit state and graph control are shared with related work, so position the contribution through the concrete design, controlled comparisons, and enterprise evidence. A broader industrial motivation alone does not establish novelty.

This gives the paper three connected layers:

- **System design:** typed task nodes, memory, document tools, and orchestration operating as one execution framework.
- **Empirical effectiveness:** task success and repeated-run reliability across public and banking workflows.
- **Design analysis:** available fixed-graph evidence about policy localization and routing ownership, together with descriptive analysis of failures across execution-chain lengths.

The full-system comparison evaluates the integrated architecture. Attribute individual effects only to mechanisms varied in the ablations. Node types, memory, and document tools can be explained as engineering components without claiming that their individual effects have been isolated. The paper does not require a localization-state interaction study, a new cost benchmark, or a separate audit evaluation.

## 5. Research Questions

### RQ1 — Overall Effectiveness

**How does the complete STAGE system affect task success and reliability across enterprise workflows and models?**

Compare the complete STAGE system with a monolithic policy-following agent while holding the model and task conditions fixed. Report task success and repeated-run reliability across public and banking workflows.

### RQ2 — Selected Design Choices

**Holding the execution graph fixed, how do policy scope and routing ownership affect execution reliability?**

Use the existing full-policy-node and LLM-routing ablations where results are available. Each comparison changes the selected factor relative to STAGE. Do not interpret these comparisons as a test of memory effectiveness or interactions between mechanisms.

### RQ3 — Reliability Across Execution-Chain Lengths

**How do STAGE's performance advantage and error composition vary with execution-chain length?**

Use the existing chain-length analysis for the evaluated models and distinguish chain errors from other execution or terminal failures. Treat these patterns as descriptive evidence; chain length is not experimentally varied independently of case difficulty.

## 6. Planned Contributions

### C1 — An Integrated Execution Architecture

We present STAGE, which integrates typed task nodes for policy-local reasoning, structured execution memory, document tools, and deterministic orchestration for enterprise workflows.

### C2 — An Evaluation Across Models and Enterprise Workflows

We evaluate STAGE against monolithic execution on public and proprietary banking workflows, measuring task success and repeated-run reliability across multiple models. Name additional enterprise datasets in the final contribution only once their results are integrated.

### C3 — Analysis of Selected Design Choices and Failure Patterns

We examine policy localization and routing ownership through controlled comparisons on fixed execution graphs, and describe performance and error patterns across execution-chain lengths.

## 7. Core Experimental Logic

### Overall comparison

Retain the existing baseline-versus-STAGE comparison to answer RQ1. The same-model comparison evaluates the integrated system while holding the underlying model fixed. Updated results and additional enterprise datasets can extend this evidence; report each workflow's actual evaluation criteria.

### Fixed-graph ablations

Retain the existing conditions to answer RQ2:

| Condition | Policy context | Routing ownership |
|---|---|---|
| STAGE | Local policy | Runtime |
| Full-policy nodes | Full policy | Runtime |
| LLM routing | Local policy | Model |

Use the same execution graph and otherwise matched task conditions. Include only completed, verified ablation results. Shared execution state remains part of the integrated system and is not an independently manipulated factor in these comparisons.

No new factorial experiment or memory ablation is required. Do not claim localization-state complementarity from this design.

### Depth, model variation, and operational interpretation

Retain the existing chain-length analysis for RQ3 and describe model variation using the overall comparison. Repeated-run reliability measures consistent successful completion, rather than identical trajectories or deterministic semantic judgments.

Report available token or cost measurements as secondary evidence with their actual comparison conditions. Token reductions within a fixed graph do not establish lower end-to-end operating cost. Execution records support traceability, but do not establish complete auditability or measured reductions in human review effort.

## 8. Proposed Paper Structure

| Section | Main purpose |
|---|---|
| **1. Introduction** | Use four paragraphs: enterprise workflow requirements; the integrated system-design question; STAGE's architecture; contributions and supported findings. |
| **2. STAGE** | Explain the graph, bounded task contracts, shared state and evidence access, and runtime coordination as one execution design. |
| **3. Experimental Settings** | Define the existing comparisons, evaluated models and datasets, and reliability metrics. |
| **4. Results** | Answer RQ1–RQ3 using overall comparisons, available fixed-graph ablations, and chain-length analysis. |
| **5. Related Work** | Position the concrete design and evidence relative to workflow compilation, graph execution, and policy enforcement. |
| **6. Conclusion** | State what the results establish about execution design and reliable enterprise completion, with bounded operational implications. |

## 9. Argument in One Line

**Enterprise workflow requirements → integrated system-design question → typed tasks, memory, document tools, and orchestration → full-system evaluation and selected ablations → reliable end-to-end completion.**

## 10. One-Sentence Positioning

> STAGE is an integrated execution framework combining typed task nodes, shared memory, document tools, and deterministic orchestration. We demonstrate its effectiveness across enterprise workflows and examine selected architectural choices through controlled experiments.
