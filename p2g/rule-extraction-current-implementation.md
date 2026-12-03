# Rule extraction: current implementation and its place in the ontology design

**Updated:** 2026-12-04\
**Code:** [`p2g/rule_extraction`](../p2g/rule_extraction) (schema 2.4, branch `feat/rule-extraction`)\
**Design compared against:** [AgentFlow Ontology Design (2026-12-01)](AgentFlow_Ontology_Design_2026-12-01.md), uncommitted draft

This page summarises what `p2g/rule_extraction` does today and maps it onto the
ontology design. In the design's workflow (Policy → Shared Semantic IR (ASUs) →
Knowledge Graph → Ontology Graph / Policy Executable Graph, design §2.1), rule
extraction is the **ASU extraction stage** (design §3). The current code produces a
precursor to ASUs: rules, conditions, information items, issues and relations in
schema 2.4, not ASU records.

Detailed references for the current code: [README](../p2g/rule_extraction/README.md),
[plan](../p2g/rule_extraction/plan.md),
[relationship plan](../p2g/rule_extraction/relationship_plan.md),
[information ontology plan](../p2g/rule_extraction/information_ontology_plan.md).

## 1. Status at a glance

| Design area | Design section / milestone | Current state |
| --- | --- | --- |
| ASU extraction (Semantic IR) | §3, M2 | **In progress.** Automatic, source-grounded extraction exists, but in the schema 2.4 rule/information model, not the ASU record structure. |
| Local storage (files + LadybugDB) | §4, M1 | **Partial.** JSON result folders plus `build-db` into one LadybugDB file; the graph schema is rule-centric, not `ASU`/`Expression`/`SourceLocation`. |
| KG / Ontology dual layer | §5 | **Prototype.** Ontology tables live in the same LadybugDB file; cross-layer links are `REFERS_TO` and `EVIDENCED_BY`. |
| Ontology induction | §6, M2 | **Manual only.** An agent skill converts `information.json` to `ontology.json` (draft 0.1) with a validator. No per-unit candidate generation, alignment or hierarchy induction. |
| Retrieval and reasoning | §7, M3 | Not started. |
| Evaluation | §8, M4 | Not started. Only development runs; no extraction-quality benchmark. |
| Versioning and cloud (S3/Neptune) | §4.6, M5 | Not started. |

## 2. Current implementation

### 2.1 Pipeline

```mermaid
flowchart LR
    MD["Policy .md"] --> S1["1 Freeze and index<br/>source.py"]
    S1 --> S2["2 Batch extract<br/>extract.py + protocol.py"]
    S2 --> S3["3 One repair per batch"]
    S3 --> S4["4 One reconcile call"]
    S4 --> S5["5 Merge conditions,<br/>fill source text, write"]
    S5 --> OUT["Result folder<br/>(6 JSON files)"]
    OUT -->|build-db| DB["LadybugDB file<br/>graph_db.py"]
    OUT -->|manual skill| ONT["ontology.json<br/>(draft 0.1)"]
    ONT -->|build-db| DB
```

1. **Freeze and index** (`src/source.py`). Reads the bytes, records path, SHA-256,
   encoding, line count and declared `policy_id`/`version`. Splits physical lines
   without reflowing and indexes Markdown units (heading, paragraph, list, table, code,
   front matter). Structural lines need no coverage.
2. **Batch extraction** (`src/extract.py`, `src/protocol.py`). For every batch of
   `batch_size` lines (default 40), one Bedrock call receives the full numbered source,
   outline, units, the focus range and all accepted items. It returns conditions,
   rules, information, issues and relations. Code validates each item independently
   (schema, IDs, references, branch shape, relation endpoints, cycles) and drops items
   whose first line lies outside the batch.
3. **Repair** (at most one call per batch). Only failed items and uncovered lines are
   sent back. Anything still invalid is discarded and recorded in the manifest; lines
   still uncovered become `uncovered` issues.
4. **Reconcile** (one call). The model reviews the whole source against all accepted
   items and returns `upsert`/`discard`. Code prunes dangling relations, orphaned
   inferred rules and unused conditions; unresolved references fail the run.
5. **Finalize.** Duplicate conditions (same subject, operator, value) merge into the
   lowest ID; cited line numbers become `original_line` with exact text; files are
   written sorted by first line.

Model calls (`src/bedrock.py`) are single Bedrock Converse requests with a forced tool
whose input schema is the reply contract. SDK retries are off; a truncated reply fails
the run; a wrong-shape reply is resent once. Budget: `ceil(lines / batch_size)`
extraction calls + 1 reconcile, plus at most one repair per batch.

### 2.2 Output contract (schema 2.4)

| File | Content |
| --- | --- |
| `atomic-rules.json` | Rules: `rule_id`, `original_line`, `condition` (tree or `null`), `branch` (`yes`/`no`), `action {actor, modality, do}` |
| `conditions.json` | Condition registry: `condition_id`, `subject`, `operator` (10 operators), `value` |
| `information.json` | `definition`, `example` or `context` items with `text` and `original_line` |
| `issues.json` | `ambiguity`, `missing_reference`, `conflict`, `uncovered` |
| `relations.json` | `sequential`, `conditional`, `parallel` (rule ↔ rule); `defines`, `exemplifies`, `results_from`, `context` (information → item) |
| `run-manifest.json` | Status, source hash, model, settings, per-call tokens/cost/time, discards, failures |

Key modelling choices:

- **One rule = one independently assessable obligation, prohibition, permission,
  calculation or check.** Choice sets and calculations stay intact.
- **Decisions are flows.** Each decision is its own check rule; gated rules carry the
  condition plus a `branch`, linked by `conditional` relations. A condition holds only
  the directly preceding decision; exceptions ("unless", "even if") become check chains.
- **Inferred rules.** A branch the source leaves unstated gets `R_L<line>_<nn>_inf`
  (agent / `should` / "do nothing"), the only rule not stated in the source.
- **Outcomes are information.** "When A happens, B will happen" links to the causing
  rule by `results_from`.
- **Unknowns become issues**, never invented defaults.

### 2.3 Storage and ontology prototype

- **`build-db`** (`src/graph_db.py`) validates a completed result folder (schema 2.3 or
  2.4, references, relation kinds, optional `ontology.json`) and builds a new LadybugDB
  file. JSON stays the source of truth; databases are rebuilt, never overwritten.
  - Knowledge tables: `Rule`, `Condition`, `Information`, `Issue`, `ParallelGroup`, `Run`.
    Source lines and text are node properties; condition trees are stored as JSON text.
  - Ontology tables: `Concept`, `Property`, `Enumeration`, `EnumValue`, `Constraint`,
    `Reason`, `Fact`, `CompetencyQuestion`.
  - Edges: `USES_CONDITION`, `PRECEDES`, `IN_GROUP`, `INFORMS`, `CONCERNS`, ontology
    structure edges, plus cross-layer `REFERS_TO` (rule → term) and `EVIDENCED_BY`
    (ontology element → information).
- **Ontology** ([information-to-ontology skill](../p2g/rule_extraction/ontology/information-to-ontology/SKILL.md)):
  an agent-driven, whole-document conversion of `information.json` into `ontology.json`
  (draft 0.1), checked by `validate_ontology.py`. The plan is marked "proposed, not
  implemented in the pipeline".

### 2.4 Evidence in the repository

- Result `p2g/rule_extraction/result/salary_income_prepared_for_extraction/`
  (schema **2.3**, Claude Sonnet 5): 192 rules (151 `must`, 22 `must_not`, 19 `may`),
  49 conditions, 41 information items, 0 issues, 70 relations, plus an `ontology.json`
  with 14 concepts, 30 properties, 6 enumerations, 8 constraints, 3 facts and 48 rule
  references. There is no schema 2.4 result committed yet.
- Offline tests (`p2g/rule_extraction/tests`): 81 passed, 4 skipped when `ladybug` is
  not installed (2026-12-04). They check mechanics, not extraction quality.

## 3. How the design differs from the current implementation

### 3.1 Unit of extraction

| Aspect | Design (ASU, §3.2, §3.5) | Current (schema 2.4) |
| --- | --- | --- |
| Unit | One complete statement with one `kind`: `definition`, `rule`, `assertion`, `calculation` | Separate item types: rule, condition, information, issue, relation |
| Orientation | **Declarative**: a rule keeps its full condition, mode, conclusion and exceptions together | **Procedural**: decisions are split into check rules, branch rules and relations, close to an execution flow |
| Exceptions | Inside `body.exceptions`, or a link to another complete ASU | Rewritten as chains of checks |
| Non-source content | Every unit is supported by the source (IR → Source check) | Inferred `_inf` "do nothing" rules are added for unstated branches |
| Rule mode | `requirement`, `permission`, `prohibition` | `must`, `must_not`, `should`, `should_not`, `may` (no ASU equivalent for `should`/`should_not`) |
| Calculation | Own kind with `output`, `inputs`, `expression`, `conventions` (units, rounding, period) | A rule whose `do` text describes the calculation |
| Definition | `term` + `definition_expression`, one meaning per scope | Information `definition` (free text; also holds value lists, limits and outcomes) |
| Assertion | Descriptive claim with a structured `proposition` | Information `context`/`definition` text; `example` has no ASU kind |

Rough correspondence when migrating: rule (`must`→`requirement`, `must_not`→`prohibition`,
`may`→`permission`), information `definition`→`definition` ASU, descriptive
`context`/outcome→`assertion`, calculation rules→`calculation`. Check rules, branch
rules and inferred rules have no ASU counterpart; in the design they belong to Policy
Executable Graph construction (§2.1), which reads the KG and returns to the source.

### 3.2 Content representation

| Aspect | Design (§3.2.2, §3.4) | Current |
| --- | --- | --- |
| Condition | Full tree in `body.condition`, built from Entity/Event/Relation expressions with variables and quantifiers (`EXISTS`) | Registry of flat `subject operator value` checks; tree holds only the directly preceding decision |
| Conclusion | Structured expression: events with participant roles (`agent`, `object`, …) and relations | `action {actor, modality, do}`; `do` is free text |
| Parameters and bindings | `body.parameters`, local `bindings`, definition calls with arguments | None; subjects are noun phrases, so the same object cannot be bound across units |
| Logic | AND/OR/NOT/EXISTS with scope kept | `all`/`any`/`not` over condition IDs |

### 3.3 The seven common field groups (§3.3)

| Group | Design | Current |
| --- | --- | --- |
| Identity | `unit_id`, `revision_id`, `build_id` | Line-derived ID (`R_L0159_02`); stable only within one source version; no revision or build ID per item |
| Source | Per-fragment `document_id`, `source_version`, precise locator (paragraph + char range, table cell, footnote), quote | `original_line` map of physical line → text; document hash only at run level; one document per run |
| Meaning | `kind`, normalised `text`, typed `body` | Kind implied by item type; rules have no full `text`, only `do` |
| Context | Document/section scope, product, region, effective period, with sources | None per item; section headings are only cited as lines |
| Dependencies | Per-unit list: target, role, position (`from_path`), basis, resolution status | Separate `relations.json`; no body position or resolution status |
| Trace | Per-unit method, model, config, edits | Run-level `run-manifest.json` (calls, discards) |
| Review | Check results, review status, comments, unresolved items | `issues.json` plus manual review; no per-item review status |

### 3.4 Process and checks (§3.1, §3.6)

- **Input.** The design takes multiple policies, SOPs, amendments, tables and appendices
  with document versions. The current code takes one Markdown file and does not fetch
  references (they become `missing_reference` issues).
- **Builder order.** The design runs source parsing → candidate ASUs → definition and
  coreference resolution → linking and parameter binding → bundle recomposition →
  source check. The current code has no definition/coreference resolution, binding or
  recomposition step; relations are produced in the same calls as items.
- **Checks implemented:** type/field validity, reference resolution, unique IDs, and
  line-level Source → IR coverage.
- **Checks not implemented:** IR → Source semantic support, logic/scope preservation,
  recomposition, and measured repeat-run stability (development runs showed
  run-to-run variation).
- **Bundles** (§3.5, §4.2) do not exist; `parallel`/`sequential` relations are the
  closest composition record.

### 3.5 Storage (§4)

| Aspect | Design | Current |
| --- | --- | --- |
| File layout | `data/sources/`, `data/parsed/`, `data/asu/{unit_id}/{revision_id}.json`, `data/bundles/`, `data/ontology/`, `data/alignments/`, `data/builds/` | One folder per run with collection files; the parsed source index is not persisted |
| Knowledge tables | `ASU`, `Expression`, `SourceLocation` | `Rule`, `Condition`, `Information`, `Issue`, `ParallelGroup`, `Run` |
| Expression projection | Each expression node keeps its ASU revision and `body_path` | Condition trees kept as JSON strings; no expression nodes |
| Ontology tables | `Concept`, `RelationType`, `Constraint` | `Concept`, `Property` (attributes and relationships), `Enumeration`, `EnumValue`, `Constraint`, `Reason`, `Fact`, `CompetencyQuestion` |
| Cross-layer mapping | Alignment records with identity, semantics (type membership, type reference, relation correspondence), basis, status and version | `REFERS_TO` and `EVIDENCED_BY` edges without mapping identity, version or status |
| Same-file dual layer, rebuild from JSON | Yes | Yes (already implemented) |

### 3.6 Ontology induction (§5–§6)

The design induces the ontology per ASU (candidate discovery → semantic alignment →
hierarchy induction → knowledge alignment → validation), with LLM-only and hybrid
(seed entries) routes. The current ontology is produced manually by an agent from the
whole `information.json`; rules enter only through `rule_references` (`REFERS_TO`
edges, 48 of 192 rules in the salary-income result). The draft 0.1 contract was designed for Neo4j/RDF export, while the design
targets LadybugDB then Neptune.

## 4. Gaps to close to reach design-level ASU extraction

1. Define an ASU JSON contract (seven groups, four kinds, typed bodies) and decide how
   schema 2.4 output maps to it, including where check/branch/inferred rules go.
2. Extract declarative rules with full conditions, mode, conclusion and exceptions
   instead of flow-level check chains; keep flow construction for the Policy Graph.
3. Add `calculation` and `assertion` kinds and structured `definition` bodies.
4. Represent conditions and conclusions with Entity/Event/Relation expressions,
   parameters and bindings.
5. Add per-unit Context, Dependencies (with `from_path` and resolution), Trace and
   Review, plus `revision_id`/`build_id` and document-versioned source locators.
6. Add definition/coreference resolution, binding, bundle recomposition and
   IR → Source checks; measure repeat-run stability.
7. Move storage to the `data/` layout and project ASUs into `ASU`/`Expression`/
   `SourceLocation` tables; load the Appendix C example as the M1 acceptance case.
