# Policy-to-Skill Typed Graph Roadmap

## Goal

Deploy a cloud-based AgentFlow service, potentially using AWS AgentCore or another suitable AWS service, that autonomously executes generated multi-agent workflow graphs. Provide reliable fan-in, fan-out, parallel agent execution, and tool use. Establish rigorous methodologies for graph generation, graph evaluation, and graph-evolution training. Pursue a NAACL paper if the implementation and evaluation work produces a sufficiently novel and evidence-supported research contribution.

Target: December 31, 2026

Success targets:

- Pass rate: At least 95% end-to-end on each agreed benchmark or task suite, including tau2, Smart Dispute, and future benchmarks, while pursuing higher performance where practical.
- Cost: Below $0.10 average cost per case while maintaining the pass-rate target.
- Latency: Below 60 seconds end-to-end per case, with seconds-level latency preferred.
- Publication: Pursue a NAACL submission only if M1 to M4 produce a sufficiently novel contribution supported by rigorous evidence; submission and acceptance are not guaranteed.

## Current

### M0 — Current Baseline

Status: In Progress

This milestone captures the implemented and experimentally demonstrated foundation. Done means that the stated baseline exists, not that it is production-ready or complete against the final project goal.

Deliverables:

- Basic deterministic graph executor structure — Done
- Reference policy-to-graph authoring skill and compiler — Done
- Simple policy-to-graph-to-execution pipeline demonstrations — Done
- Working-memory management foundation — In Progress
- Tool access and usage foundation — In Progress
- Typed graph schemas and deterministic validation — Done
- Execution workspaces, history, retry, and resume foundation — Done
- Pre-run and post-run lifecycle hook foundation — Done
- AWS Bedrock, Codex, and OpenRouter provider integrations — Done
- Local graph inspection and execution interface — Done
- Initial experiments on public benchmarks and proprietary test cases — Done
- Initial paper on graph-based microflow execution principles — Done

## Next

### M1 — Evaluation Pipeline Foundation

Status: In Progress

Priority: Critical

Build a shared evaluation bridge that runs a monolithic-agent baseline and AgentFlow through the same benchmark-owned cases, tools, simulators, and evaluators. Provide one small integration boundary across static, conversational, tool-based, simulator, and multimodal benchmark shapes while preserving each benchmark's native semantics. In parallel, make only the executor changes required for clean benchmark integration. M1 ends with a benchmark-ready evaluator and a minimal benchmark-ready executor; broad optimization and case-level concurrency remain later work.

Sprint scope:

- Sprint 1: Reproduce or improve the prior tau2 result.
- Sprint 2: Add the Paystub and T4 benchmark integrations.

Deliverables:

- Shared evaluator bridge for varied benchmark shapes — In Progress — Critical
- Minimal benchmark-ready executor boundary — In Progress — Critical
- Comparable monolithic-baseline and AgentFlow execution path — Planned — High
- Initial tau2, SOP-Bench, and Smart Dispute integrations — Planned — High
- Isolated case execution with native evaluation and traceable results — Planned — High

### M2 — Executor and Schema Redesign Prototype

Status: In Progress

Priority: High

Use findings from benchmark evaluation and the paper experiments to redesign and prototype the general executor and its data contracts. Refine graph, overlay, and runtime schemas together with retry, missing-input, missing-output, and other error semantics; upgrade agent and node-level lifecycle hooks; prototype a more stable memory system; and improve filesystem behavior, tool access, execution efficiency, and AWS adaptability. M1 provides only the minimum benchmark-enabling patches. M2 is a broader design and prototype milestone, not a production deployment.

Deliverables:

- Executor debugging and experiment-discovered defects — In Progress — High
- Graph, overlay, data-schema, retry, and error-control redesign — Planned — High
- Agent and node-level lifecycle-hook upgrade and prototype — Planned — Normal
- Stable memory-system redesign and prototype — Planned — High
- Filesystem, tool-access, performance, and AWS adaptability prototype — Planned — Normal

### M3 — Policy-to-Graph Methodology, Execution, and Quality

Status: In Progress

Priority: High

Develop a rigorous source-grounded methodology for translating policy text into executable graphs. Implement policy segmentation, atomic source-item extraction, semantic and logical mapping, context-to-node lowering, routing and memory construction, and deterministic graph compilation. The first-stage executable workflow is intentionally limited to the SKU-wise workflow and does not require implementing or validating every reasoning architecture. Evaluate broader single-agent, multi-agent, deterministic, and hybrid architectures separately. Define measurable graph quality and generation stability, update the supporting schemas, and establish an evaluation-guided graph review, repair, and evolution methodology.

Deliverables:

- Stable source-grounded policy-to-graph reasoning methodology — In Progress — High
- First-stage SKU-wise policy-to-graph reasoning workflow — Planned — High
- Measurable graph quality and generation-stability evaluation — Planned — High

### M4 — Production AWS Deployment and Application Integration

Status: Planned

Depends on:

- M3 — Policy-to-Graph Methodology, Execution, and Quality

Deploy AgentFlow as a production-level service on a suitable AWS platform. Research the application architecture and managed AWS services before selecting the final deployment approach. Integrate the deployed service with Harness and an appropriate user interface, and establish the minimum operational foundation required for secure, observable, reliable, and scalable execution. The detailed scope remains provisional until the application and deployment research is complete.

Deliverables:

- AWS service and application architecture research — Planned
- Production-level AgentFlow deployment on AWS — Planned
- Harness and user-interface integration — Planned
- Security, observability, reliability, and scaling foundation — Planned

### M5 — Conditional Research Contribution and Paper

Status: Planned

Treat a paper as a desired but conditional outcome rather than a guaranteed deliverable. Look for substantive research questions, difficult technical problems, new methods, and defensible empirical findings throughout M1 to M4. Develop and submit a NAACL-targeted paper only if that work produces a sufficiently novel contribution supported by rigorous evidence. The venue cycle and submission timing should follow research readiness; neither submission nor acceptance is guaranteed.

Deliverables:

- Candidate research question and contribution from M1 to M4 — Planned
- Novelty, evidence, and reproducibility assessment — Planned
- NAACL-targeted manuscript and submission if research is viable — Planned

## Working With This Roadmap

`ROADMAP.yaml` is the source of truth. `ROADMAP.md`, `dependencies.md`, visualizations, and `jira.csv` are derived views.

### Visualization

- Use this document for the milestone view and `dependencies.md` for the dependency view.
- The repository's existing `visualization` application displays executable policy graphs and execution state. It is not a roadmap dashboard.
- When a richer roadmap view is useful, generate a temporary timeline, dependency SVG, or spreadsheet dashboard from `ROADMAP.yaml`. Do not maintain it as another source of truth.

### Jira CSV Import

1. Review `jira.csv` and populate exact sprint-end dates before import.
   Use the end date of the ticket's final listed sprint as its due date. Leave the due date blank when the sprint is unspecified. Owners and statuses remain unset until they are deliberately assigned.
2. In Jira Cloud, use the CSV importer for the target space. Importing into an existing space through External System Import requires site or organization administrator access.
3. Map `Summary`, `Issue Type`, `Description`, and `Due Date` to their Jira fields. Map `Milestone` and `Local ID` to custom text fields or labels if those fields exist.
4. Map `Sprint` only when the value exactly matches an existing Jira sprint. Values such as `Sprint 1 - Sprint 2` are planning spans, not canonical Jira sprint assignments, so keep them as planning text unless the Jira configuration supports that representation.
5. Treat `Parent Epic` as planning metadata unless matching epic work items are included in the import. Treat `Depends On` as text unless the CSV is transformed into Jira work-item-link columns.
6. Validate the import before creating work items and save the mapping configuration if it will be reused.

Official Jira Cloud guidance: [Import work into an existing space using CSV](https://support.atlassian.com/jira-software-cloud/docs/import-issues-into-an-existing-space-in-jira-using-csv/) and [Map CSV data to Jira fields](https://support.atlassian.com/jira-software-cloud/docs/mapping-csv-data-to-jira-fields/).
