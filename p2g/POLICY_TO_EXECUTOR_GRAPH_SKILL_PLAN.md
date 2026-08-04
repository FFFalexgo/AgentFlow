# Native Policy-to-Executor Graph Skill Plan

## 1. Objective

Create a new skill that reads one authoritative policy or Standard Operating Procedure, segments it using the SOPStruct method, decomposes each segment into source-grounded executable units, and emits a graph that directly conforms to this repository's executor contract.

The new skill must not generate the legacy SOPStruct JSON and then invoke the existing adapter as its normal workflow. It should preserve the useful SOPStruct reasoning process internally and compile directly to the current executor graph format. This avoids an unnecessary lossy intermediate conversion while retaining a paper-aligned audit record.

Recommended skill name: `build-policy-executor-graph`.

Recommended repository-local location for the later implementation: `p2g/build-policy-executor-graph/`.

## 2. Source-of-truth hierarchy

The implementation should resolve conflicts using this order:

1. The current machine contracts and validators define what the executor can accept and run:
   - [`schema/graph.schema.json`](../schema/graph.schema.json)
   - [`schema/GRAPH_SCHEMA.md`](../schema/GRAPH_SCHEMA.md)
   - [`src/executor/validation.py`](../src/executor/validation.py)
   - [`src/executor/graph.py`](../src/executor/graph.py)
   - [`schema/MEMORY.md`](../schema/MEMORY.md)
2. The SOPStruct paper defines the semantic method for segmentation, subtask decomposition, data-dependency reasoning, aggregation, and evaluation:
   - [`sop-struct-paper.pdf`](../SOPstruct-adapter/SOP-struct-original/References/sop-struct-paper.pdf)
3. The original SOPStruct skill supplies useful operating instructions, examples, and heuristics, but its legacy output schema and runtime extensions are not the target contract:
   - [`SOP-struct-original/SKILL.md`](../SOPstruct-adapter/SOP-struct-original/SKILL.md)
   - [`SOP-struct-original/References/schema.md`](../SOPstruct-adapter/SOP-struct-original/References/schema.md)
   - [`SOP-struct-original/References/categories.md`](../SOPstruct-adapter/SOP-struct-original/References/categories.md)
4. The existing adapter is a reusable design reference for category lowering, routing conversion, memory authoring, deterministic compilation, and review:
   - [`adapt-sopstruct-graph/SKILL.md`](../SOPstruct-adapter/adapt-sopstruct-graph/SKILL.md)
   - [`ADAPTER_IMPLEMENTATION.md`](../SOPstruct-adapter/ADAPTER_IMPLEMENTATION.md)
   - [`adapter.py`](../SOPstruct-adapter/adapt-sopstruct-graph/scripts/adapter.py)

The paper is the methodological source of truth. The executor schema and runtime validator are the output-compatibility source of truth. The skill must disclose any place where current executor constraints prevent a literal paper representation.

## 3. Scope decisions and assumptions

These are the recommended version-one decisions. They must be confirmed before implementation if the intended scope differs.

1. Version one accepts one authoritative UTF-8 Markdown policy file. PDF, DOCX, HTML, and scanned-document ingestion require a separate normalization layer and are deferred.
2. The primary result is a complete executor-loadable policy package, not only a standalone JSON object. `graph.json` is the central artifact, while `memory.md` is also required by `PolicyGraph.load()`.
3. The generated graph uses schema version `2.0.0` and is created with lifecycle status `generated`. The skill must never mark its own output `reviewed` or `approved`.
4. The skill follows the paper's segmentation and decomposition principles but is described as `SOPStruct-inspired` unless exact PDDL validation is implemented.
5. Policy content is authoritative. Existing examples and previously generated graphs may be used for tests or comparison, but they cannot override the source policy.
6. Approved knowledge and skill references are optional inputs. The generator leaves `knowledge_refs` and `skills` empty when no approved resolvable references are supplied.
7. The target graph is intentionally limited by the current runtime validator to deterministic, non-converging execution paths. Unsupported parallel or converging structures trigger review instead of silent semantic changes.

## 4. Requirements

### 4.1 Required inputs

The skill must receive:

1. `policy_path`: path to one authoritative UTF-8 Markdown policy or SOP.
2. `output_root`: directory in which the package and audit artifacts will be created.
3. Policy identity metadata:
   - `policy_id`, using `^[a-z][a-z0-9_]*$`;
   - policy title;
   - policy version;
   - source URI, normally the bundled relative URI `policy.md`.
4. Graph identity metadata:
   - `graph_id`, using `^[a-z][a-z0-9_]*$`;
   - `graph_version`.
5. An explicit default node control profile containing:
   - `on_missing_input`;
   - `on_invalid_output`;
   - `on_error`;
   - `max_attempts`.

The skill may propose IDs and versions from unambiguous source metadata, but it must surface the proposal and request review. It must not silently invent policy versions, stable identities, or source authority.

### 4.2 Optional inputs

The skill may receive:

1. Approved knowledge references available to specific nodes.
2. Approved versioned skill bindings in the form `skill://<name>@<version>` and their resolvable source directories.
3. Policy-owner guidance about operational controls or intended entry points.
4. A generation configuration containing model name and reasoning effort for provenance.
5. A requirement for exact paper-equivalent PDDL validation.

An action verb in the policy is not sufficient evidence for inventing a knowledge reference, tool, or skill binding.

### 4.3 Required executor package output

The skill should produce this package:

```text
<output_root>/package/
├── graph.json
├── memory.md
└── policy.md
```

Additional package content is allowed only when explicitly required:

```text
<output_root>/package/
├── overlay.json       # Optional, human-owned additive guidance only
└── skills/            # Optional, only for graph-bound local skills
```

Output rules:

1. `graph.json` must validate against `schema/graph.schema.json` and `executor.validation.validate_graph()`.
2. `memory.md` must contain exactly one `<execution_id>` placeholder, the final graph ID, policy-supported predefined variables, and an `Agent working memory` section.
3. `policy.md` must preserve the source policy content. If future input normalization is added, the transformation and source hash must be recorded rather than described as a byte-identical copy.
4. The package must load successfully through `PolicyGraph.load()`.
5. The generator must not overwrite the source policy or write outputs over any input path.

### 4.4 Required audit and review output

The skill should place non-runtime artifacts outside the package:

```text
<output_root>/artifacts/
├── segmentation.json
├── semantic-plan.json
├── generation-report.json
└── graph-review.md
```

These artifacts have distinct responsibilities:

| Artifact | Required content |
| --- | --- |
| `segmentation.json` | Stable segment IDs, titles, source start/end locators, extracted text hashes, and extraction diagnostics |
| `semantic-plan.json` | Paper-aligned candidate subtasks, source evidence, original five-category classification, dependencies, inputs, dependency inputs, outputs, and explicit mapping to target node IDs |
| `generation-report.json` | Validation results, source coverage, topology transformations, category transformations, warnings, unresolved items, and generator provenance |
| `graph-review.md` | Mermaid route view plus node and branch catalogs generated from the validated final graph |

The audit artifacts are evidence for generation and review. The executor must not depend on them at runtime.

### 4.5 Segmentation requirements

The skill must:

1. Read the complete source before proposing boundaries.
2. Detect process phases, numbered steps, actor or system changes, decision-table boundaries, preconditions, cross-cutting rules, and terminal outcomes.
3. Record stable machine-readable segment IDs such as `segment_1` rather than relying only on heading text.
4. Programmatically extract the exact text inside accepted boundaries.
5. Retain source locators and hashes so repeated or similar headings cannot silently select the wrong text.
6. Recursively split a segment only when its size or semantic density would reduce decomposition accuracy.
7. Preserve descriptive segments even when they produce an empty `node_ids` array in the final graph.
8. Require every executable target node to belong to exactly one origin segment.

### 4.6 Semantic decomposition requirements

For each segment, the skill must first identify paper-aligned candidate units before lowering them to the executor format.

Each candidate unit must record:

1. A stable candidate ID and reader-facing description.
2. Exact source evidence locators.
3. One of the paper's five semantic categories:
   - Human Input;
   - Information Processing;
   - Information Extraction;
   - Knowledge;
   - Decision.
4. Dependencies and candidate edges.
5. Initial inputs not supplied by dependencies.
6. Inputs obtained from specific dependency outputs.
7. Outputs produced for later work.
8. Whether it is executable, contextual, duplicated, or unsupported.

The decomposition must preserve conditions, exceptions, thresholds, calculations, scripts, system names, external references, and termination behavior. It must not add customary steps that are absent from the source.

### 4.7 Executor node authoring requirements

Every final target node must contain only fields permitted by `graph.schema.json`:

1. `title` with a concise reader-facing operation name.
2. `category` equal to `observe`, `process`, or `decide`.
3. `prompt` containing a complete executable instruction grounded in the policy.
4. `result_requirement` describing the semantic result that must be retained.
5. At least one `policy_refs` entry with a declared source ID and a valid segment ID.
6. `knowledge_refs`, empty unless approved references are available.
7. `skills`, empty unless approved bindings are resolvable.
8. An explicit `control` object.
9. `next` for Observe and Process nodes, or `branches` for Decide nodes.

Node prompts must be self-contained. The generator must not assume that `policy_refs` will supply missing instructions to the node agent. Policy references are provenance, while the prompt is the executable contract.

Observe and Decide result requirements must require concrete evidence because the runtime rejects successful Observe or Decide results without `evidence_refs`.

### 4.8 Routing requirements

The skill must compile routing according to current runtime behavior rather than the more permissive JSON array shapes alone.

1. Every entry node must exist and have no incoming route.
2. Every node must be reachable from an entry node.
3. Cycles are prohibited.
4. An Observe or Process node may have at most one successor.
5. Each Decide branch may have at most one successor.
6. A node may not receive incoming routes from distinct predecessor nodes.
7. Multiple branches from the same Decide node may target the same successor.
8. A terminal path is represented by an empty `next` list or an empty branch `next` list.
9. The model returns a semantic Decide outcome. It never returns or chooses a target node ID.
10. Branch keys must use normalized lowercase identifiers and branch descriptions must preserve the full policy meaning.

When the paper-aligned candidate graph contains fan-out, fan-in, or required parallel execution, the skill must use this resolution order:

1. Absorb supporting work into one coherent node when it is genuinely one executable unit.
2. Serialize tasks only when the source permits either order and concurrency is not semantically required.
3. Duplicate a downstream operation per branch only when doing so is policy-faithful, safe, and explicitly reported.
4. Otherwise stop with `needs_review`.

Every serialization, duplication, merge, split, removed contextual node, and material route change must appear in `generation-report.json`.

### 4.9 Category-lowering requirements

The five SOPStruct categories do not map one-to-one to the three executor categories. Classification must use the target node's primary successful result and routing behavior.

| SOPStruct candidate category | Normal target treatment | Required judgment |
| --- | --- | --- |
| Human Input | `observe` when the node's result is acquired human-provided facts or evidence | Human interaction is not a separate executor category; do not encode an unsupported interaction mechanism |
| Information Extraction | `observe` | Require evidence and identify where the fact must be acquired |
| Information Processing | `process` when it transforms or performs work; `decide` when its defining result is a bounded policy outcome | Classify the complete executable unit, not individual verbs |
| Knowledge | Usually no executable node; retain as policy context, prompt content, an approved knowledge reference, or an empty descriptive segment | Keep a node only when an actual acquisition or operation must execute |
| Decision | `decide` | Define exhaustive source-supported outcome keys and descriptions |

Supporting observation or calculation may be folded into a Decide node when it does not need independent execution. The report must retain the candidate-to-target mapping so this lowering remains auditable.

### 4.10 State and memory requirements

Legacy `initial_state`, `goal_state`, `inputs`, `outputs`, and `inputs_from_dependencies` must not be copied into unsupported graph fields.

The skill must place information according to the current ownership model:

| Information | Destination |
| --- | --- |
| Case files and live execution inputs | Executor input directory at runtime |
| Policy-defined values that must be reused across nodes | Predefined variables in `memory.md` |
| Temporary calculations or one-run notes | Agent working memory |
| Node summary, evidence, reason codes, outcome, retries, and routing | Executor-owned node history |
| Static policy rules needed to execute a node | Node `prompt` and `result_requirement` |
| Source provenance | `policy_sources`, `segments`, and `policy_refs` |

Every predefined memory variable must have one canonical name, an unambiguous definition, an explicit scope, and a blank `Value` or `Values` area. The generator must not create memory variables for paths, document handles, audit records, node outcomes, retries, external-reference constants, or temporary calculations.

### 4.11 Validation requirements

The final workflow requires four validation layers.

#### Source and segmentation validation

1. Every accepted segment extracts non-ambiguous source text.
2. Segment source spans are within bounds and do not accidentally overlap or omit substantive material.
3. Every substantive source item has a recorded disposition.

#### Paper-aligned semantic validation

1. Candidate IDs and segment assignments are unique.
2. Candidate dependency endpoints exist.
3. Dependency inputs reference declared dependency outputs.
4. The candidate graph is acyclic.
5. Initial inputs are derived as the union of candidate `inputs`, matching the paper rather than only root-node inputs.
6. Candidate goal outputs are outputs not consumed by later candidate units, matching the paper rather than only terminal-node outputs.
7. A semantic review checks initial-state fidelity, goal-state fidelity, omissions, and hallucinations against source evidence.
8. Exact paper-equivalent Structured Plan Score may be claimed only if the PDDL meta-planning check is implemented and executed.

#### Executor graph validation

1. Validate JSON shape against `schema/graph.schema.json`.
2. Run `executor.validation.validate_graph()` to enforce topology rules not expressed fully by JSON Schema.
3. Add generator-side checks that every `policy_refs.segment_id` resolves to a declared segment and agrees with node segment membership. The current runtime validator does not enforce this relation.
4. Resolve every non-empty skill binding and verify its version when declared.
5. Confirm node and segment counts plus source hashes in the report.
6. Confirm graph prompts, result requirements, categories, and Decide outcomes remain source-grounded.

#### Package validation

1. Verify the memory template has exactly one `<execution_id>` placeholder.
2. Verify the Graph ID in memory equals `graph_metadata.graph_id`.
3. Load the package through `PolicyGraph.load()`.
4. Confirm no generated artifact overwrote or modified the source.
5. Confirm the runtime package contains only supported files.

### 4.12 Non-functional requirements

1. Use deterministic Python for parsing, extraction, schema validation, identifier normalization, graph algorithms, compilation, hashing, and rendering.
2. Use model judgment only for segmentation proposals, semantic decomposition, classification, prompt authoring, and semantic completeness review.
3. Validate every model-produced intermediate object against a closed JSON Schema before compilation.
4. Record model, reasoning effort, source hash, schema version, graph version, and generation timestamp.
5. Keep the policy source unchanged and trace every final node to source evidence.
6. Keep unit tests deterministic and offline. Mark live-model tests separately.
7. Use the project interpreter at `C:\Coding\Policy-to-skill-typed-graph_v0\.venv\Scripts\python.exe`.
8. Add no new third-party dependency unless exact PDDL validation or a future document parser requires it.
9. Never embed secrets, credentials, private endpoints, or live case data in the graph, memory template, report, or skill.
10. Keep the skill concise through progressive disclosure. Detailed schemas and authoring rules belong under `references/`, while deterministic behavior belongs in scripts.

### 4.13 Explicit non-goals for version one

1. Ingest PDF, DOCX, scanned images, or arbitrary URLs directly.
2. Generate or approve node-attached operational skills automatically.
3. Auto-approve a generated graph for production execution.
4. Change the executor schema or relax current fan-in and fan-out restrictions.
5. Reproduce the paper's benchmark results.
6. Claim exact SOPStruct implementation equivalence without PDDL validation.
7. Create an overlay unless a human owner explicitly supplies additive guidance or resources.

## 5. Paper and executor differences

| Concern | SOPStruct paper | Current executor contract | Consequence for the new skill |
| --- | --- | --- | --- |
| Primary purpose | Standardized semantic DAG representation of a procedure | Immutable executable policy control contract | Generate a paper-aligned semantic plan, then lower it to an executor-native graph |
| Pipeline | Segmentation, structure generation, aggregation, evaluation | Load an already-authored graph package, execute nodes, validate results, route, record history | Graph authoring stays outside the executor and must produce a loadable package |
| Graph expressiveness | General DAG with sequential and parallel relationships | Acyclic, reachable, non-converging paths; validator rejects fan-out and distinct-predecessor fan-in | Parallel and converging semantics require safe lowering or review |
| Node identity | Node object includes `name` | Node ID is the key in the `nodes` map and is not repeated | Compiler must normalize stable keys and omit an internal `name` field |
| Node semantic fields | Description, dependencies, initial inputs, dependency inputs, outputs, category | Title, prompt, result requirement, references, skills, control, routes | Paper fields remain in the audit plan; prompts, memory, and routes carry executable meaning |
| Categories | Human Input, Information Processing, Information Extraction, Knowledge, Decision | Observe, Process, Decide | A semantic category-lowering pass is mandatory |
| Edges | Dependencies and DAG edges represent logical or temporal dependency | Routes are embedded as `next` or outcome-keyed `branches` | No top-level edge array or dependency list appears in `graph.json` |
| Conditional routing | Dependency edges and semantic decisions | Decide branch key is the only allowed runtime outcome and selects the route deterministically | Convert conditions into bounded outcome keys and full branch descriptions |
| Terminal semantics | Leaf tasks and goal outputs | Empty successor list terminates a path | Collapse terminal restatement nodes unless they perform a real final action |
| Segments | Text subsets used to create subgraphs | Optional provenance groupings that do not create execution order | Preserve segmentation metadata and assign every target node exactly once |
| Initial state | Union of every node's initial inputs | No graph-level initial-state field | Keep it in semantic validation; place runtime files in inputs and reusable values in memory |
| Goal state | Outputs not consumed by later subtasks | No graph-level goal-state field | Keep it in semantic validation and express final policy outcomes through terminal routes and results |
| Runtime values | Explicit node inputs and outputs support planning evaluation | Shared Markdown memory plus input files; semantic results are stored separately in history | Do not copy legacy dataflow fields into the target JSON |
| Knowledge | One of five possible node categories | Approved references or policy content; no Knowledge category | Remove descriptive Knowledge nodes or turn genuine acquisition into Observe |
| Evidence | Not a stable category-level runtime result requirement | Observe and Decide results require evidence references | Author evidence requirements explicitly |
| Validation | PDDL-based structured-plan test plus deterministic dependency checks and LLM semantic checks | JSON Schema, topology and reference validation, category result checks, package loading | Run both semantic-plan validation and executor validation; do not substitute simple reachability for PDDL while claiming equivalence |
| Source grounding | Segment text is extracted after LLM boundary selection | Nodes cite policy source and segment IDs; prompts are authoritative | Retain stable source spans in audit artifacts and complete instructions in prompts |
| Execution controls | Outside the paper's graph schema | Missing-input, invalid-output, error, and retry controls are required per node | Require an explicit control profile and record its non-policy provenance |
| Skills and tools | Downstream automation is a motivation, not a node schema field | Versioned optional skills are node bindings; tools are runtime-authorized and audited | Bind only approved resolvable skills and do not invent tool semantics during graph generation |

### 5.1 Original skill output-field disposition

The existing SOPStruct skill contains paper fields plus project-specific runtime extensions. The new direct generator must account for them explicitly rather than copying them into the closed target schema.

| Original skill field or artifact | Target treatment |
| --- | --- |
| `sop_metadata.title`, `version`, `source_file`, `domain` | Split across `graph_metadata`, `policy_sources`, and the generation report; do not add unsupported domain or filename fields to `graph.json` |
| `sop_metadata.total_*` | Recalculate and store in the generation report; current graph metadata has no count fields |
| `segments[].boundary_start`, `boundary_end`, `step_range` | Preserve in `segmentation.json`; final graph segments retain only `segment_id`, `title`, and `node_ids` |
| `segments[].subtask_names` | Compile to final `segments[].node_ids` after candidate-to-target lowering |
| `structured_sop` keyed nodes | Compile to the final `nodes` map |
| Node `name` | Use as a candidate ID or normalize to the final map key; do not repeat it inside the target node object |
| Node `description` | Use as source-grounded authoring evidence for the final `title`, `prompt`, and `result_requirement` |
| `dependencies` and top-level `edges` | Retain in the semantic plan for validation; compile successful control flow into `next` or `branches` |
| `inputs`, `inputs_from_dependencies`, and `outputs` | Retain in the semantic plan; use them to identify runtime inputs and reusable memory, but do not copy them into `graph.json` |
| Five-value `category` | Lower semantically to `observe`, `process`, or `decide` |
| `step_number` | Keep only in audit/source locators when useful; it is not a target node field |
| `is_terminal` | Compile to an empty successor list |
| `external_references` | Classify as policy or approved knowledge references; omit and warn when no stable approved reference exists |
| `static_prompt` | Author the final graph prompt directly from the authoritative policy; optional human-only guidance belongs in an explicitly supplied overlay |
| `decision_field` and edge `match` | No direct target equivalent; express a bounded semantic outcome in a Decide branch and let the executor validate the returned outcome |
| `query` and `reference_documents` | Express the acquisition task in an Observe prompt and bind only approved available knowledge; do not assume the current executor will fetch a reference automatically |
| `skippable_if_known`, `output_requirements`, `optional`, and `interaction` | No direct target fields; express required behavior through prompt, result requirement, shared memory, and the allowed control policy without inventing skip semantics |
| `initial_state` and `goal_state` | Retain in paper-aligned semantic validation and the report; they are not graph root fields in the executor schema |
| `validation` scores and issue lists | Recompute from the new semantic plan and final graph and store in `generation-report.json` |
| Mermaid diagram output | Generate `graph-review.md` from the validated target graph; it is a review artifact, not an executor input |

## 6. Recommended transformation pipeline

```text
Authoritative policy.md
        |
        v
1. Deterministic read, hash, and metadata preflight
        |
        v
2. LLM boundary proposal -> deterministic segment extraction
        |
        v
3. Paper-aligned candidate subgraphs per segment
        |
        v
4. Aggregate candidate graph and validate semantic dataflow
        |
        v
5. Lower five categories and general DAG semantics to executor nodes
        |
        v
6. Author memory template and executor-native routing
        |
        v
7. Deterministic compile -> graph.json + package
        |
        v
8. Schema, graph-aware, package, and semantic review
        |
        v
Generated package + audit artifacts
```

The semantic plan is an authoring and audit representation, not a legacy runtime artifact. The compiler must create the target graph directly from the reviewed plan.

## 7. Proposed skill package

```text
build-policy-executor-graph/
├── SKILL.md
├── agents/
│   └── openai.yaml
├── scripts/
│   └── policy_graph.py
└── references/
    ├── authoring-plan.schema.json
    ├── 01-input-and-segmentation.md
    ├── 02-semantic-decomposition.md
    ├── 03-executor-node-lowering.md
    ├── 04-routing-and-memory.md
    └── 05-validation-and-review.md
```

Responsibilities:

| File | Responsibility |
| --- | --- |
| `SKILL.md` | Concise invocation workflow, resource-reading order, commands, stopping conditions, and non-negotiable rules |
| `agents/openai.yaml` | Human-facing skill metadata generated from the completed skill |
| `scripts/policy_graph.py` | `prepare`, `compile`, `validate`, and `render-review` commands with deterministic behavior |
| `authoring-plan.schema.json` | Closed contract for segments, candidate nodes, source evidence, target nodes, mappings, memory variables, topology notes, warnings, and metadata |
| `01-input-and-segmentation.md` | Input preflight, boundary proposal, extraction, recursion, and source-span requirements |
| `02-semantic-decomposition.md` | Paper-aligned candidate categories, dependencies, inputs, outputs, aggregation, and completeness rules |
| `03-executor-node-lowering.md` | Three target categories, prompt and result requirements, policy grounding, skill and knowledge references |
| `04-routing-and-memory.md` | Current topology restrictions, decision outcomes, terminal handling, and memory ownership |
| `05-validation-and-review.md` | Deterministic checks, semantic review, package load, and delivery gate |

Do not add a README, changelog, quick-reference file, or other documentation that duplicates `SKILL.md` and its references.

## 8. Implementation phases

### Phase 0: Confirm contract decisions

1. Confirm the version-one Markdown-only input scope.
2. Confirm that the skill produces the full package plus audit artifacts.
3. Confirm the skill name and installation location.
4. Confirm whether exact PDDL validation is required now or deferred.
5. Confirm the conservative default control profile.

Exit criterion: no unresolved decision can change the input format, runtime package, validation claim, or operational failure behavior.

### Phase 1: Initialize the skill

1. Run the skill-creator initializer at the confirmed location.
2. Create only the required `scripts` and `references` resource directories.
3. Define trigger language for policy-to-executor-graph requests and distinguish this skill from the legacy-graph adapter.
4. Generate `agents/openai.yaml` from the completed skill metadata.

Exit criterion: the skeleton passes the skill structural validator.

### Phase 2: Define the native authoring-plan contract

1. Create a closed JSON Schema for metadata, source hash, segments, source items, paper-aligned candidates, target nodes, mappings, memory variables, topology transformations, warnings, and review status.
2. Require every substantive source item to have one disposition.
3. Require every executable target node to map to at least one source-grounded candidate.
4. Require every candidate to map to target nodes or have a reviewed removal reason.
5. Keep compiler-only fields out of the final graph.

Exit criterion: valid and intentionally invalid fixtures prove the schema rejects missing coverage, bad mappings, and unsupported fields.

### Phase 3: Implement deterministic preparation

1. Read and hash the source without changing it.
2. Validate UTF-8 Markdown input and output path safety.
3. Extract or request required metadata.
4. Accept a reviewed boundary proposal and extract exact segment text.
5. Detect duplicate, overlapping, missing, or out-of-bounds spans.
6. Write a prepared context for semantic authoring.

Exit criterion: repeated headings and boundary edge cases produce stable extraction results or explicit diagnostics.

### Phase 4: Implement the semantic skill workflow

1. Author segmentation instructions from the paper and original skill heuristics.
2. Decompose one segment at a time into paper-aligned candidates.
3. Aggregate candidates and resolve cross-segment references.
4. Derive paper-aligned initial and goal states.
5. Run completeness and hallucination review with source evidence.
6. Stop when unsupported cycles, required concurrency, or ambiguous source authority cannot be resolved safely.

Exit criterion: the reviewed semantic plan is complete, acyclic, source-grounded, and valid against its schema.

### Phase 5: Implement executor lowering and compilation

1. Apply the category crosswalk using primary result semantics.
2. Remove or embed descriptive Knowledge candidates.
3. Author complete prompts and category-compatible result requirements.
4. Convert conditions into bounded Decide outcomes.
5. Normalize routing to the runtime's fan-in and fan-out restrictions.
6. Author policy references, optional approved resources, controls, segments, entries, and metadata.
7. Derive the reviewed memory template from reusable policy-defined values.
8. Compile directly to `graph.json`, `memory.md`, and `policy.md`.
9. Reuse `executor.validation.validate_graph()` rather than duplicating current runtime rules.

Exit criterion: compilation either produces a valid loadable package or a structured report with no partial valid-looking package.

### Phase 6: Add review rendering and reports

1. Generate the Mermaid route view from validated graph routing.
2. Generate node, source-mapping, memory-variable, and Decide-branch catalogs.
3. Record all lowering decisions and validation outcomes in the report.
4. Clearly distinguish observation, transformation, warning, unresolved issue, and recommendation.

Exit criterion: a reviewer can trace every final node and branch to source evidence and understand every material structural change.

### Phase 7: Test

Add focused offline tests for:

1. Metadata and source hashing.
2. Segment extraction with repeated headings and recursive splits.
3. Candidate dependency and dataflow validation.
4. Each five-to-three category mapping.
5. Knowledge-node removal and source coverage preservation.
6. Decision outcome normalization.
7. Terminal-route lowering.
8. Same-Decide branch convergence, which is supported.
9. Distinct-predecessor fan-in, which must be transformed safely or rejected.
10. Non-Decide fan-out, which must be transformed safely or rejected.
11. Cycle rejection.
12. Memory variable selection and exclusions.
13. Unresolved knowledge and skill references.
14. JSON Schema and `validate_graph()` integration.
15. `PolicyGraph.load()` package smoke test.
16. Source overwrite protection and partial-output handling.

Use the paystub policy as a full regression fixture. Compare source coverage and executor behavior with the existing adapted graph, but do not require byte-for-byte graph equality because the new workflow is a direct native generation path.

Exit criterion: relevant tests pass with the project interpreter and no network access.

### Phase 8: Forward-test and refine

1. Run the skill on one linear SOP, one branching SOP, and one SOP containing unsupported parallel or converging structure.
2. Give forward testers the raw skill and policy artifacts without the intended answers.
3. Inspect generated packages, reports, and refusal or review behavior.
4. Repair the skill or deterministic compiler, rerun validation, and repeat representative tests.

Exit criterion: independent runs produce source-grounded loadable graphs for supported cases and explicit `needs_review` results for unsafe cases.

## 9. Acceptance criteria

The implementation is complete only when all of the following are true:

1. The new skill converts policy text directly into the current executor format without requiring a legacy SOPStruct graph.
2. The complete source is segmented and every substantive source item has an auditable disposition.
3. The semantic plan retains paper-aligned dependencies, dataflow, categories, initial state, goal state, and source evidence.
4. The final graph contains only schema-supported fields and uses only `observe`, `process`, and `decide`.
5. Every final node has complete executable instructions, a category-compatible result requirement, an explicit control, and source grounding.
6. Every Decide route is selected by a bounded semantic outcome.
7. The final graph satisfies the stricter runtime topology restrictions, not only the JSON Schema.
8. Unsupported parallelism, fan-out, fan-in, loops, missing metadata, or unresolved authority causes review rather than silent rewriting.
9. Reusable policy-defined values are represented in a reviewed memory template without duplicating history or runtime input ownership.
10. `graph.json` passes JSON Schema validation and `executor.validation.validate_graph()`.
11. The package loads through `PolicyGraph.load()`.
12. The source policy remains unchanged.
13. The report exposes all warnings, mappings, removals, merges, splits, serializations, duplications, and validation limitations.
14. The skill passes the skill structural validator and all relevant offline tests.
15. Documentation calls the method SOPStruct-inspired unless the PDDL check is actually implemented.

## 10. Open decisions with recommended defaults

| Decision | Recommended default | Why it matters |
| --- | --- | --- |
| Skill location | `p2g/build-policy-executor-graph/` | Keeps the plan and implementation together until installation is requested |
| Input formats | UTF-8 Markdown only in version one | Matches current repository sources and keeps extraction deterministic |
| Deliverable | Full package plus separate audit artifacts | A standalone graph is not enough for `PolicyGraph.load()` |
| PDDL | Defer, label the method SOPStruct-inspired | Avoids an unrequested planner dependency and false equivalence claims |
| Lifecycle | Always `generated` | Review and approval are separate human-governed acts |
| Default controls | `needs_review`, `retry`, `needs_review`, maximum two attempts | Matches the current conservative adapter pattern but must be confirmed as an operational policy |
| Knowledge and skills | Empty unless explicitly approved and resolvable | Prevents invented dependencies and runtime failures |
| Overlay | Do not generate by default | Overlay content is human-owned and cannot replace graph behavior |
| Unsupported topology | Stop with `needs_review` | Preserves policy meaning under current executor limits |

## 11. Principal risks

1. A direct model-generated executor graph may look valid while omitting policy detail. The source-item coverage ledger and semantic plan are required controls.
2. Collapsing five categories into three can hide human-input or knowledge distinctions. Candidate-to-target mappings and category rationale must remain in the report.
3. The executor's non-converging topology cannot express all DAGs described by the paper. Silent serialization or duplication could change policy semantics.
4. Current policy references are coarse segment-level provenance. Stable source spans must therefore remain in generation artifacts even though they are not fields in `graph.json`.
5. The current validator does not verify every policy reference's segment against declared segments. The compiler must enforce this stronger invariant.
6. The executor does not gate execution on `lifecycle_status`. Operational deployment must enforce review and approval outside the generator.
7. Memory is Markdown and is semantically governed rather than mechanically parsed. Variable definitions and scopes require human review.
8. Exact paper equivalence cannot be claimed if PDDL is replaced by reachability and schema checks.

## 12. Recommended first implementation slice

Build the smallest end-to-end path that proves the architecture:

1. Markdown input and metadata preflight.
2. Reviewed segmentation with exact source extraction.
3. Native authoring-plan schema.
4. Linear and branching `observe`/`process`/`decide` lowering.
5. Memory-template generation.
6. Direct compilation to a three-file package.
7. JSON Schema, `validate_graph()`, and `PolicyGraph.load()` validation.
8. One generation report and one Mermaid review artifact.
9. Offline tests using a small fixture and the paystub policy.

Do not implement general document ingestion, automatic skill generation, a plugin system, or PDDL until this slice reliably produces source-grounded loadable graphs.
