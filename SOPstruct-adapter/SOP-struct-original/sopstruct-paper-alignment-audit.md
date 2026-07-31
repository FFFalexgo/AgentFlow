# SOPStruct Paper-to-Implementation Alignment Audit

## Scope

This audit compares the current project against *Generating Structured Plan Representation of Procedures with LLMs* by Garg et al. (arXiv:2504.00029v1, 2025), using the local source [`sop-struct-paper.pdf`](References/sop-struct-paper.pdf). The implementation reviewed is the current working copy of [`SKILL.md`](SKILL.md), [`References/schema.md`](References/schema.md), [`References/categories.md`](References/categories.md), and [`References/example.md`](References/example.md).

The term **implementation** needs qualification: this repository currently contains a prompt-based skill specification, a prose schema, and an example. It contains no executable SOPStruct pipeline, schema validator, graph engine, PDDL adapter, tests, or evaluation datasets.

## Executive conclusion

The project is **conceptually aligned with the paper's representation and LLM decomposition method, but it is not implementation-equivalent to the paper**.

- The DAG model, core node fields, five categories, segment-first generation, and dual deterministic/LLM validation concepts closely match the paper.
- The project adds useful extensions that are not in the paper: explicit edges, terminal flags, runtime prompts, deterministic branch matches, optional-node handling, external-document lookup hints, and a Mermaid/catalog renderer.
- The largest equivalence gap is evaluation: the paper's Structured Plan Score is based on generating and solving a PDDL meta-planning problem. The current skill replaces this with breadth-first graph reachability and prose-described invariants.
- Two derived-state definitions differ materially: the current schema derives `initial_state` only from root nodes and `goal_state` only from terminal nodes, while the paper defines them over all node inputs and all unconsumed outputs, respectively.
- Some stated runtime capabilities, including `sop_graph_engine.loader.find_unused_output_nodes(dag)`, are references to code that does not exist in this project.

## 1. Paper summary

The paper's central idea is to use an LLM to convert an unstructured SOP into a standardized Directed Acyclic Graph. Nodes represent subtasks; edges represent logical or temporal dependencies. Segmenting a long SOP before graph generation reduces loss of fine-grained details. A constrained JSON node representation encourages complete, syntactically consistent output. The resulting graph is evaluated through both deterministic planning checks and semantic LLM checks.

The paper describes three primary phases (Figure 1 and Section 4):

1. **SOP segmentation**: an LLM identifies process-segment boundaries; code then extracts the source text between those boundaries. Segmentation may be applied recursively.
2. **SOP structure generation**: an LLM converts each segment into nodes with `name`, `description`, `dependencies`, `inputs`, `inputs from dependencies`, `output`, and `category`; segment subgraphs are aggregated into one DAG.
3. **Evaluation**: deterministic PDDL-based planning checks connectivity and data dependencies, while an LLM checks initial-state fidelity, goal-state fidelity, and completeness.

The five paper categories are Human Input, Information Processing, Information Extraction, Knowledge, and Decision. The paper evaluates SOPStruct on nested API calls, recipes, and business processes. It reports 100% for Structured Plan, Dependency, and Input-from-Dependency scores on all three datasets, with semantic completeness scores from 92.52% to 95.65%.

## 2. Step-by-step alignment matrix

Status meanings: **Aligned** = materially the same; **Partial** = same intent with an important omission or changed mechanism; **Diverges** = materially different; **Extension** = useful behavior not claimed by the paper; **Absent** = described by the paper but not implemented here.

| Paper idea or step | Paper source | Current project mapping | Status | Finding |
|---|---|---|---|---|
| Represent an SOP as a DAG | Sections 3.1 and 4 | `SKILL.md`, overview and Steps 2-3 | Aligned | Nodes are subtasks and directed edges encode logical/temporal dependencies. |
| Capture sequential and parallel work | Section 4, p. 5 | System-specific branches, branch/rejoin guidance, aggregation | Partial | Branches are represented, but concurrency has no explicit execution semantics such as fork/join or parallel groups. Independent nodes can imply parallelism, but the renderer/runtime contract does not state this. |
| Three primary phases | Section 4 and Figure 1 | Five displayed stages: Segment, Structure, Aggregate, Validate, Render | Extension | Aggregation appears in the paper's figure and is reasonably promoted to a stage. Rendering is project-specific. The presentation should say it is an operational expansion of the paper's three phases. |
| LLM detects segment boundaries | Section 4.1 | `SKILL.md` Step 1 boundary heuristics | Aligned | The current prompt provides stronger BMO-specific boundary heuristics than the paper. |
| Programmatically extract text inside identified boundaries | Section 4.1 | Segment metadata contains `boundary_start` and `boundary_end` | Absent | No parser or extractor exists, and the schema does not retain offsets, source spans, hashes, or extracted segment text. Boundary labels alone are not reliable when headings repeat. |
| Recursive segmentation for oversized segments | Section 4.1 | Long-SOP guidance and a suggestion to split segments over about 10 subtasks | Partial | The idea is present heuristically, but no recursion rule, stopping criterion, or code path is defined. |
| Generate a subgraph for each segment | Section 4.2 | `SKILL.md` Step 2 and segment `subtask_names` | Aligned | This closely matches the paper. |
| Node `name` | Section 4.2 | Required node field | Aligned | The project adds uniqueness and `snake_case` constraints. |
| Node `description` | Section 4.2 | Required node field | Aligned | The project strengthens traceability by requiring operational details and external-reference names. |
| Node `dependencies` | Section 4.2 | Required node field plus explicit `edges` | Partial | Both representations exist, but no invariant requires incoming dependency edges to exactly equal the node's `dependencies`. The two graph representations can disagree. |
| Node `inputs` | Section 4.2 | Required node field | Aligned | Both define these as initial-state inputs rather than dependency outputs. |
| Node `inputs_from_dependencies` | Section 4.2 | Required mapping and deterministic validation | Aligned | This is one of the strongest matches to the paper. |
| Node `outputs` | Section 4.2 | Required non-empty array | Aligned | The project consistently uses plural `outputs`; the paper describes a list despite using the heading “Output.” |
| Five node categories | Section 4.2 | `References/categories.md` | Aligned | Category names and meanings closely track the paper, with useful domain examples. |
| JSON-constrained generation | Section 4.2 | `References/schema.md` | Partial | A detailed prose contract exists, but there is no machine-readable JSON Schema/Pydantic model or validator. |
| Aggregate segment subgraphs | Figure 1 | `SKILL.md` Step 3 | Aligned | Cross-segment references, a start node, terminals, edges, and state derivation are made explicit. |
| DAG acyclicity/topological execution | Sections 4 and 7 | Cycle check and acyclic validation rule | Aligned | The project adds explicit cycle handling, although “re-entry” cloning needs a formal provenance rule to avoid changing semantics. |
| Structured Plan Score | Sections 4.3-4.4 | BFS reachability from a global start | Diverges | The paper generates a PDDL problem and asks a planner whether a valid plan exists. BFS tests only topological reachability; it does not prove that required variables become available in an executable order. |
| PDDL `available`, `required-input`, `subtask-output`, and variable `map` model | Section 4.4 | No equivalent | Absent | Exact string checks do not implement the paper's planner or its variable-mapping predicate. |
| Dependency Score | Section 4.3 | Check that every `inputs_from_dependencies` key appears in `dependencies` | Aligned | The project operationalizes the paper's deterministic check. It should additionally compare `dependencies` against incoming edges. |
| Input-from-Dependency Score | Section 4.3 | Check inherited input names against parent outputs | Aligned | This matches the paper's deterministic definition. |
| Initial-state derivation | Sections 4.3-4.4 | Union of `inputs` only on nodes with no dependencies | Diverges | The paper treats initial state as input variables not supplied by dependencies, and describes it as the union of node `inputs`. A later non-root node may still require an initially available input. The worked example's non-root `step2_review_account.inputs = ["card_number"]` demonstrates this inconsistency. |
| Goal-state derivation | Sections 4.3-4.4 | Unconsumed outputs only from terminal nodes | Diverges | The paper's semantic metric defines the goal as outputs not consumed by subsequent subtasks, without restricting them to terminal nodes. Section 4.4 also describes planner goals broadly as subtask outputs plus alignment checks. |
| LLM initial-state validation | Section 4.3 | `plan_initial_state_validation` | Aligned | Both compare derived state with SOP meaning semantically. |
| LLM goal-state validation | Section 4.3 | `plan_goal_state_validation` | Aligned | Same intent, subject to the different deterministic goal derivation above. |
| LLM completeness validation | Section 4.3 | Section-by-section omissions/hallucinations check | Aligned | The project adds counts and issue lists, which improve auditability. |
| Reproduce the paper's empirical evaluation | Section 5-6 | No tests, benchmark data, or evaluation runner | Absent | The paper's reported results cannot be reproduced from this repository. |
| Runtime optimization fields | Not in paper | `static_prompt`, `match`, `decision_field`, `query`, `reference_documents`, `optional`, etc. | Extension | These are reasonable execution-layer additions, but should be identified as post-paper extensions and validated separately. |
| Mermaid diagram and validation catalog | Not in paper | `SKILL.md` Step 5 | Extension | Useful human-review output; not evidence of paper-method equivalence. |

## 3. Highest-priority alignment issues

| Priority | Issue | Why it matters | Recommended direction |
|---|---|---|---|
| P0 | The repository is not executable | Prompt instructions cannot guarantee segmentation, schema conformance, graph correctness, scoring, or reproducibility. | Introduce a small deterministic package and tests; keep the LLM only for semantic work. |
| P0 | PDDL evaluation is absent | The project currently claims the paper's methodology while replacing its key deterministic contribution with BFS. | Either implement the PDDL meta-planning validation or explicitly label the current validator a lighter non-PDDL approximation. |
| P0 | Initial-state formula is too narrow | Inputs needed by non-root nodes can be omitted from `initial_state`, contradicting both the paper and the current example. | Derive initial state as the union of every node's `inputs`, since those fields are defined as inputs not supplied by dependencies. |
| P1 | Goal-state formula is narrower than the paper | Unconsumed outputs on non-terminal nodes disappear from the declared goal. | Decide whether to reproduce the paper literally or intentionally adopt terminal outcomes; document the choice and use separate `workflow_outcomes` if needed. |
| P1 | `dependencies` and `edges` can disagree | The project stores the same topology twice without enforcing equivalence. | Validate `set(node.dependencies) == set(incoming dependency-edge sources)` under a clearly defined exception for reference/context edges. |
| P1 | Segment extraction is not source-grounded | Heading strings can be duplicated or paraphrased, and later completeness checks cannot prove which text was structured. | Store stable source spans and extract them in code. Add node-level source evidence. |
| P1 | A nonexistent helper is presented as shipped code | `sop_graph_engine.loader.find_unused_output_nodes(dag)` may cause downstream users to rely on an unavailable runtime. | Add the helper in a real package or change the text to pseudocode/future-work language. |
| P2 | Parallelism is implicit | A DAG supports concurrency, but branch decisions and independent concurrent tasks are not the same thing. | Add derived fork/join semantics to the runtime or document that any ready nodes may execute concurrently. |
| P2 | No schema version | Adding execution/skill fields later will make compatibility ambiguous. | Add a top-level `schema_version` before extending the schema. |

## 4. What should move from prompt text into code

The correct boundary is: use the LLM for semantic interpretation; use code for extraction, normalization, invariants, derivation, execution, and rendering.

| Capability currently described in prose | Best implementation | Priority | Keep an LLM involved? |
|---|---|---|---|
| Read document structure and extract the text between chosen boundaries | Format-specific parser plus stable source spans | P0 | Yes, to propose semantic boundaries; no, to extract text once boundaries are chosen. |
| Validate the output shape and field types | JSON Schema or Pydantic model | P0 | No. |
| Check unique names, segment membership, edge endpoints, and metadata counts | Deterministic validator | P0 | No. |
| Reconcile `dependencies` with incoming edges | Canonical graph builder/validator | P0 | No. |
| Check inherited inputs against dependency outputs | Deterministic validator | P0 | No. |
| Derive `initial_state` and `goal_state` | Pure functions over the graph | P0 | No. |
| Detect cycles and produce a topological order | Standard graph algorithms | P0 | No. |
| Compute reachability and all deterministic scores | Pure graph/scoring functions | P0 | No. |
| Reproduce the paper's formal validation | PDDL domain/problem serializer plus a planner adapter | P1 for paper equivalence | No for planning; optionally yes for explaining failures. |
| Apply edge `match` operators | Typed deterministic expression evaluator | P0 for runtime use | No; use LLM fallback only when a branch intentionally has no machine rule. |
| Find unused outputs and optional-node candidates | Data-flow analysis (`find_unused_output_nodes`) | P0 because the skill already claims it exists | No for candidate detection; yes or human review for policy-required capture decisions. |
| Normalize enum values and verify exhaustive/non-overlapping decision branches | Schema-aware linter | P1 | Sometimes; LLM may propose normalization, code must validate it. |
| Generate Mermaid, node catalog, and edge table | Templates driven by validated JSON | P1 | No. |
| Preserve node-to-source evidence and calculate coverage | Source-span ledger plus coverage report | P1 | LLM maps semantic content; code tracks spans and detects uncovered/duplicated regions. |
| Check omissions, hallucinations, and semantic state fidelity | Structured LLM evaluator with evidence citations | Keep semantic | Yes; this is intentionally non-deterministic in the paper. |
| Decide task granularity and category in ambiguous cases | Constrained LLM classification with rules | Keep semantic | Yes, with deterministic post-validation. |
| Write exact operator wording when it depends on context | Template first, LLM only for genuinely dynamic language | P2 | Sometimes. |
| Resolve tools/skills and bind typed inputs/outputs | Capability registry and contract validator | P1 for the proposed extension | No for exact matches; LLM can rank ambiguous candidates. |

### Suggested minimal code modules

This is a design recommendation, not an implementation in this change.

```text
sopstruct/
├── models.py              # typed DAG and schema-version models
├── source_parser.py       # document parsing and segment extraction
├── graph_builder.py       # canonical nodes, dependencies, and edges
├── derive.py              # initial state, goal state, terminals, counts
├── validate.py            # graph/data-flow invariants and scores
├── pddl.py                # optional paper-equivalent planner adapter
├── capabilities.py        # tool/skill registry and binding validation
└── render.py              # JSON, Mermaid, catalog, and edge-table output
tests/
├── test_schema.py
├── test_graph_invariants.py
├── test_state_derivation.py
├── test_pddl_equivalence.py
└── fixtures/
```

## 5. Adding node-attached tools and generated skills

### 5.1 Distinguish a tool from a skill

| Concept | Meaning | Typical example | Contract |
|---|---|---|---|
| Tool | A concrete executable capability or external integration | Query an account system, send an email, calculate a deadline | Strict typed inputs/outputs, permissions, side effects, timeout/error behavior |
| Skill | A reusable agent workflow containing concise instructions and optional scripts, references, and assets | Authenticate a caller under a specific policy; prepare a dispute package using several tools | Trigger description, workflow, resource bundle, allowed tools, validation evidence |

A skill may orchestrate one or more tools. A tool should not contain business reasoning that belongs in a skill. Neither should be represented as an unversioned block of prompt text embedded directly in a node.

### 5.2 Where the generation phase belongs

Capability generation should occur **after the semantic DAG is aggregated and semantically validated**, but before the final execution package is rendered:

1. Segment the SOP.
2. Generate and aggregate the semantic DAG.
3. Validate the semantic DAG against the source SOP.
4. Analyze nodes for execution candidates.
5. Reuse an existing registered tool/skill where its contract matches.
6. Generate a new skill only when no suitable reusable capability exists.
7. Validate and approve the generated skill in isolation.
8. Bind approved capability versions to DAG nodes.
9. Validate the executable graph, permissions, input/output bindings, and fallbacks.
10. Render the semantic DAG plus an execution overlay.

This order prevents generating automation for a node that is later removed or corrected. Candidate hints can be collected during structure generation, but final generation and binding should wait until semantic validation passes.

### 5.3 Which nodes are good skill-generation candidates

Generate a skill only when the node or a repeated node cluster is:

- bounded and has a clear success condition;
- reusable across SOPs or repeated within one SOP family;
- stable enough to justify maintenance;
- supported by explicit inputs and outputs;
- testable without relying on hidden conversational context; and
- richer than a single deterministic API call.

Prefer a direct tool binding for a single deterministic operation. Keep execution human/LLM-assisted for subjective decisions, policy exceptions, sensitive approvals, and one-off instructions. Do not generate one micro-skill per node by default; that produces excessive context, weak triggers, and unmaintainable artifacts.

### 5.4 Recommended schema shape

Do not overload the existing `category`: category describes **what a node means**, while an executor describes **how the node is carried out**.

The recommended design is a normalized top-level capability catalog plus an optional node-level reference. Add a top-level `schema_version` first. The following is illustrative only and has not been added to `References/schema.md`:

```json
{
  "schema_version": "2.0",
  "capabilities": {
    "skill:authenticate-caller@1.2.0": {
      "kind": "skill",
      "artifact_uri": "skills/authenticate-caller/",
      "digest": "sha256:...",
      "status": "approved",
      "input_schema": ["customer_call", "account_number"],
      "output_schema": ["caller_identity_verified"],
      "allowed_tools": ["tool:customer-profile.lookup@2.1.0"]
    },
    "tool:customer-profile.lookup@2.1.0": {
      "kind": "tool",
      "registry_uri": "tool-registry://customer-profile.lookup",
      "side_effects": "read_only",
      "permissions": ["customer_profile:read"]
    }
  },
  "structured_sop": {
    "step1_authenticate_caller": {
      "name": "step1_authenticate_caller",
      "category": "Human Input",
      "executor": {
        "kind": "skill",
        "capability_ref": "skill:authenticate-caller@1.2.0",
        "input_bindings": {
          "customer_call": "initial_state.customer_call",
          "account_number": "initial_state.account_number"
        },
        "output_bindings": {
          "caller_identity_verified": "caller_identity_verified"
        },
        "approval": "required",
        "fallback": { "kind": "human" }
      }
    }
  }
}
```

Why this shape is preferable to flat `tool` and `skill` strings:

- `kind` is a discriminant that a validator can enforce.
- `capability_ref` is versioned and resolvable; generated content is not duplicated in every DAG.
- Bindings make data flow explicit rather than relying on matching names by accident.
- Permissions, side effects, approval, and fallback behavior are first-class.
- A skill can declare the tools it is allowed to use without confusing the node's primary executor.
- The original paper fields remain intact, making it possible to compare the semantic DAG separately from the execution overlay.

For stronger separation, `capabilities` and each node's `executor` can be emitted as a separate `<source>_execution.json` sidecar. The core SOPStruct JSON then remains paper-oriented, while deployment-specific bindings can vary by environment. The tradeoff is managing two synchronized artifacts. A schema version plus top-level catalog is simpler initially; a sidecar becomes attractive when the same DAG is deployed into multiple tool environments.

### 5.5 Skill-generation artifact and lifecycle

A generated skill should be a real artifact folder, not a long string in JSON:

```text
skills/<verb-led-skill-name>/
├── SKILL.md
├── agents/openai.yaml       # recommended UI metadata
├── scripts/                 # only deterministic/repeated operations
├── references/              # domain rules loaded only when needed
└── assets/                  # templates or other output resources
```

Generation should be reuse-first and approval-gated:

1. Create concrete usage examples from the source nodes.
2. Search the capability registry for an existing compatible skill or tool.
3. Define the skill's input/output contract, permissions, side effects, and failure modes.
4. Choose the appropriate freedom level: prose for contextual judgment, parameterized scripts for repeatable patterns, strict code for fragile deterministic operations.
5. Generate a concise `SKILL.md` with only `name` and `description` in its frontmatter, plus optional reusable resources.
6. Validate its folder structure and metadata.
7. Test bundled scripts and forward-test the skill on source-grounded examples.
8. Review security and policy implications; never embed secrets or environment credentials.
9. Approve, version, hash, and publish the artifact to the registry.
10. Bind the immutable version to eligible nodes and retain a human fallback.

### 5.6 Additional execution-schema validation

After capability binding, code should enforce these new invariants:

1. Every `capability_ref` resolves to exactly one approved artifact and immutable version/digest.
2. Every required capability input binds to either `initial_state` or an upstream node output available at execution time.
3. Every bound capability output maps to an output declared by the node.
4. Tool/skill side effects are compatible with the node's declared approval policy.
5. A skill can invoke only its declared/allowed tools.
6. Secrets are references to a secure runtime store, never values in the SOP JSON or generated skill.
7. Timeouts, retries, idempotency, and fallback behavior are defined for side-effecting operations.
8. Generated skills pass structural validation, script tests, and representative forward tests before receiving `approved` status.
9. Capability binding does not alter the semantic DAG or hide an SOP instruction.
10. The execution overlay can be removed while leaving a complete human-executable SOP representation.

## 6. Recommended sequence of future work

| Order | Change | Rationale |
|---|---|---|
| 1 | Decide whether exact paper equivalence or a documented “SOPStruct-inspired” variant is the target | This determines whether PDDL is mandatory and how state formulas should be interpreted. |
| 2 | Add `schema_version` and a machine-readable model | All subsequent changes need compatibility and validation. |
| 3 | Implement source extraction, graph construction, derivation, and invariant checks | These are deterministic foundations currently left to prompting. |
| 4 | Correct and test initial-state, goal-state, and dependency/edge equivalence | These are current correctness gaps independent of skill generation. |
| 5 | Implement PDDL validation or explicitly rename the BFS approximation | Prevents overstating paper alignment. |
| 6 | Add source evidence and semantic evaluation records | Makes completeness/hallucination scores auditable. |
| 7 | Add the capability registry and node executor references | Establishes stable tool/skill attachment without generating anything yet. |
| 8 | Add reuse-first skill generation, validation, approval, and versioning | Generation should sit on top of a trusted DAG and contract system. |
| 9 | Add benchmark fixtures and regression tests | Measures whether extensions preserve the paper's core quality claims. |

## 7. Bottom line

The current skill captures the paper's most important modeling insight: segment first, create a richly typed DAG, and validate both graph mechanics and semantic completeness. It also contains thoughtful execution-oriented extensions. However, it should not yet be described as the same implementation as the paper because the paper's PDDL planner is absent, deterministic behavior is mostly prose, two state formulas differ, and no runnable engine exists.

The safest path for tools and generated skills is to preserve the paper-aligned semantic DAG, add a versioned execution layer with typed capability references, and make skill generation a reuse-first, tested, human-approved phase after semantic validation.

## Source notes

- Paper methodology and segmentation: Sections 4.0-4.1, p. 5.
- Paper node schema and categories: Section 4.2, p. 6.
- Paper evaluation metrics and PDDL model: Sections 4.3-4.4, pp. 6-7.
- Paper datasets and results: Sections 5-6, pp. 8-9.
- Current main workflow: [`SKILL.md`](SKILL.md).
- Current output contract: [`References/schema.md`](References/schema.md).
- Current category and runtime guidance: [`References/categories.md`](References/categories.md).
- Current worked example: [`References/example.md`](References/example.md).
