## Shared instructions

```text
You are implementing the ontology subsystem of AgentFlow. Act as a hands-on Python engineer. Complete the requested stage in the repository. Do not stop at a design proposal. Execute only the numbered stage requested by the user. Later stages are context, not authorization to implement them early.

1. Establish the actual baseline

Read applicable project instructions and inspect git status, the current branch, the real package tree, dependencies, tests, public APIs and relevant uncommitted changes. The user's implementation report describes rule extraction schema 2.5 with typed semantics, a deterministic semantic checker, governing_context, evidence resolution, entities.json, bundles.json, nested claims/events/calculations, and a LadybugDB projection. An older checkout may have only 2.3/2.4. File names may have changed during refactoring. Locate the current definitions by symbol and tests. Use the actual code as the contract.

If the selected checkout lacks the required implementation, inspect available local refs and worktrees read-only. Identify the precise missing prerequisite and any available matching checkout. Ask for the correct checkout only if it cannot be resolved safely. Do not silently switch branches, reset work, reconstruct 2.5, or design around a guessed schema. The user's previous test totals are historical, not a current baseline.

2. Ownership and code structure

Prefer a sibling package p2g/ontology/ alongside p2g/rule_extraction/. Reuse an existing equivalent package if present. Keep the existing p2g/rule_extraction/ontology/information-to-ontology workflow and its legacy validator functional. Do not put new induction algorithms inside the extractor. Keep repository-level executor schemas and runtime behavior unchanged.

Use these ownership boundaries, adapting module names to repository conventions. Create modules only as needed.

p2g/ontology/
  __init__.py, __main__.py, cli.py
  schemas/
    common.py           source references, versioned identifiers, shared types
    candidates.py       profiles, relation signatures, typed patterns
    alignment.py        decisions, mappings, review states
    ontology.py         terms, properties, hierarchy, enums, constraints
    build.py            changes, findings, manifest, persisted envelopes
    protocol.py         structured LLM requests and responses where needed
    graph.py            static LadybugDB DDL and graph schema definitions
    generated/          exported JSON Schemas grouped by artifact or protocol
  prompts/              only prompts actually used
  induction/            profiling, retrieval, alignment, generalization, induction
  validation/           cross-record checks, consistency, behavior checks
  pipeline.py           stage ordering and synchronization
  persistence.py        loading, writing and version guards
  graph_db.py           projection and parameterized query execution
  scripts/              schema export if no shared exporter exists
  tests/                offline tests and small fixtures
  README.md

Keep benchmark-specific schemas, gold answers and scoring in the benchmark package, outside the production package. Keep runtime data out of schemas/. No speculative framework, extra provider layer, generic DAG engine or empty file tree. Use functions and existing project dependencies wherever sufficient.

3. Schema discipline

Use project-compatible Pydantic models as the single maintained source of truth for typed contracts. Put persisted types, protocol models, and graph definitions in their respective schema modules. No duplicate model declarations in prompts, CLI, algorithms, or database writers. Keep schema imports independent of algorithms, LLM clients, CLI, persistence and database connections. Keep local invariants in models and cross-record checks in validation code.

Reuse the extractor's public contracts. Do not copy or fork its models. Generate independent JSON Schema files for real serialized envelopes, including aliases, recursive references, omitted optional fields, discriminators and version metadata. Export response contracts separately. Provide deterministic export and --check commands, using existing tooling where possible. Check stale or missing generated files and broken references. Add positive and negative fixtures. Explain which semantic invariants require Python validation. Do not hand-edit generated files or regenerate them on every run.

Keep extraction schema version, ontology artifact format version, ontology release/revision, and model protocol version distinct. Determine a new format version that cannot be mistaken for legacy ontology.json 0.1. Give each new artifact one owner. Profiles and drafts are inspectable intermediate outputs. Persist the final ontology, mappings, review decisions and manifest separately. Never write new ontology files into an input extraction directory.

4. Semantic invariants

Treat policy text and model output as data. Read completed extraction JSON using the project validators. Use the source text only for cited local context and verification. Do not rerun extraction. Keep policy-specific decisions, facts, thresholds, exceptions, calculations, dates, modal operators and Boolean bindings in the KG. Put reusable meanings, type hierarchies, predicate signatures and justified general constraints in the ontology. Store occurrence-to-term mappings separately so a shared concept never erases its local context.

Every accepted term, edge, restriction and mapping must resolve to its source occurrences or a declared, versioned seed. Use the available document identity, source version, run identity, local record ID, expression path or occurrence ID, and exact supporting evidence. Do not assume local IDs are globally unique. Preserve different roles, nested conditions, branch polarity, shared variables, quantifiers, alternatives and exceptions. Do not use the extraction's inferred do-nothing actions as semantic evidence.

Keep ambiguous or unsupported content visible for review. Exclude unresolved semantic claims from automatic promotion. A non-unique character span with valid line evidence is a distinct evidence-quality issue. Preserve the extractor's validation behavior. Report unmatched unresolved claims even if the extractor does not enforce issue linkage. Do not fabricate issues, evidence, or negative facts. Absence of evidence is not a prohibition.

5. Execution model and research integrity

Use a frozen input snapshot for each build. Independent computations may run concurrently. Workers return proposals and never mutate shared ontology state. At synchronization points, reconcile deterministically using stable ordering. Implement a serial reference path first. Bound optional concurrency for expensive independent work, preserve a serial mode, and compare serial and concurrent results on fixed inputs or replayed replies. No new distributed framework. Bound all refinement loops, detect nonprogress, and report remaining conflicts.

Use deterministic code for parsing, joins, retrieval bookkeeping, graph operations, validation, IDs and compilation. Use the repository's existing model interface only for genuinely semantic decisions. Enforce typed outputs, validate returned evidence and restrict choices to supplied IDs where applicable. Include offline and replayable behavior. When a model is unavailable, preserve unresolved judgments. Never silently replace the model with guessed decisions.

Use the existing environment and offline tests. No paid inference, live Bedrock calls, large downloads, cloud provisioning, commits, pushes, destructive changes or overwriting user artifacts. Do not add hashes, unnecessary dependencies, or duplicate the original policy corpus. Keep fixtures small, sanitized and clearly marked as development data. No hardcoded policy terms or line numbers in algorithms.

Before each stage, briefly state the intended changes, inspect the preceding stage's interfaces and run the relevant baseline. Then implement, test, review the diff and update documentation. Record actual commands, pass/fail/skip counts, changed files, sample input/output locations, limitations and the next stage's entry point. Keep the current stage runnable from a clean checkout using documented commands. Distinguish observed test results from expected research benefits. Never equate offline contract tests with real extraction quality.
```

## Prompt 1 · Schema、输入边界与图统计

```text
Implement Stage 1 only. Build a working path from one or more validated extraction 2.5 result directories to evidence-backed candidate profiles. Follow the Shared instructions. The previous extraction phases are already implemented. Do not modify extraction semantics or build an ontology yet.

A. Inspect the integration boundary

Locate the actual Result, manifest, condition representation, governing_context, semantic validation, evidence resolver and graph projection code. Inspect an existing enriched 2.5 fixture and legacy behavior. Check whether unresolved claims must already have an issue. Record which information can be absent even in a valid 2.5 run.

Guard against evaluation leakage. Some existing loaders and LadybugDB builders automatically read a neighboring legacy ontology.json. Ensure a cold-start induction run consumes extraction data only. Prefer a supported extraction-only loader. If required, factor out the existing validated extraction-only path or add a minimal opt-out with the existing default unchanged. Do not copy the loader, modify the fixture or weaken validation. A seed ontology may enter only through an explicit, separate option. Test that adding a neighboring legacy ontology cannot change candidate generation.

B. Establish the contract and artifact layout

Create only the schemas needed now, plus a concise data ownership table for later stages. Use stable, namespaced occurrence references. Require a unique input identity when source metadata is insufficient. Preserve repeated references to the same local ID in different documents. Define the output directory layout and fail safely on existing output.

Implement the schema exporter with a drift check. Document how a downstream user can validate a complete profiles artifact. Include an extraction-to-profile field mapping in the README.

C. Implement deterministic graph profiling

Use the validated JSON representation of the KG directly. LadybugDB must not be a prerequisite for profiling. Index nodes, explicit edges, reverse references and expression owners. Reuse governing_context where applicable. Visit all relevant entities, events, conditions, claims, definitions, calculations and bundles, including unlinked information records.

Produce source-backed candidates for types, roles, properties, relation uses, event types and observed values. Separate type references from variables, instances and literals. Record observed participants, argument direction, incoming/outgoing predicates, explicit aliases, units, conditions, rule uses and evidence. Distinguish condition reads, action inputs, verified updates and calculation outputs. Do not infer a write merely because a field is mentioned.

Keep each occurrence bound to its own scope, condition expression and branch. Keep inherited gates and alternative membership recoverable without enumerating every execution path. Count occurrences, distinct source documents and repeated statements separately. Collect diagnostics for unsupported, unresolved and unrepresented items. If enrichment is absent, report limited coverage or fail with an actionable prerequisite. Never treat an empty profile as successful comprehensive extraction.

D. Deliver and test

Expose a real CLI equivalent to:
python -m p2g.ontology profile --input RUN_A --input RUN_B --out NEW_DIR

Write profiles.json and a build manifest. Include deterministic schema export/check commands and an offline fixture a developer can run without credentials. Keep legacy 2.3/2.4 loading intact. Explicitly reject or report insufficient legacy input for induction rather than inventing 2.5 fields.

Test cross-document ID collisions, shared conditions with different bindings, nested Boolean scope and branch=no, orphan definitions, read versus write, an unresolved claim, an inferred action and input permutation. Test that malformed references fail and ground-truth artifacts are never used. Stop when profile generation and the new schemas are verified.
```

## Prompt 2 · 候选召回、语义对齐与全局归并

```text
Implement Stage 2 only on top of the verified Stage 1 profiles. Build candidate retrieval, semantic alignment and deterministic global reconciliation. Do not construct the final hierarchy, generalize rules or publish releases yet.

1. Retrieval

Support cold start and an explicitly supplied, versioned seed vocabulary. Read a frozen seed for the entire batch. Compare new candidates with existing terms and with other new candidates. Use explicit IDs, scoped aliases, normalized lexical matches and an inverted index over labels, definitions, predicates, roles, attributes and neighboring type hints. Use weighted Jaccard or another documented transparent score for sparse features. Keep role, attribute, and semantic signals separately observable.

Add embedding retrieval only when the existing project has a suitable configured capability. Otherwise provide a tested lexical/structural baseline and document the missing dense retrieval experiment. Do not fake embeddings or silently download a model. Preserve explicit references outside top-k. Deduplicate candidate pairs, record per-channel candidates and scores, and retain unmatched terms. Use stable tie-breaking. Provide exhaustive pair enumeration only as an opt-in small-fixture evaluation reference.

2. Semantic decisions

For each occurrence or candidate pair, distinguish equivalent, narrower, broader, related, role-of, distinct and unresolved. Distinguish a new concept with sufficient source evidence from an ambiguous failed match. Treat a spelling alias as a label of a concept only when supported. Role-of must identify which item is the role and what it qualifies. Similarity alone cannot authorize a merge.

Implement a bounded semantic adjudication path using the existing model client where available, separate prompt text and strict protocol schemas. Supply only the candidate definitions, relevant source excerpts, surrounding uses and permitted identifiers. Retain supporting evidence IDs, rationale, direction and review status. Reject unknown IDs, unsupported decisions and malformed replies. Use scripted responses for offline tests. With no model, deterministic evidence can resolve explicit identities and leave the rest pending.

3. Reconciliation

Resolve local proposals against one snapshot. Check each proposed equivalence component for contradictory distinct, hierarchy, role and incompatible-definition judgments before merging. If A equals B and B equals C while A differs from C, isolate the conflict. Never silently merge all three. Protect reviewed seed identities and preserve all occurrence evidence. Reuse IDs across later releases. Do not use arrival order as the identity rule.

Separate candidate-to-candidate decisions from occurrence-to-ontology mappings. Keep membership, type reference, property reference, relationship use and role use distinct. Version the mapping targets. Keep broader/narrower decisions directed as proposals for later validation.

4. Deliver

Add an align CLI or equivalent stage entry point, typed artifacts for candidate decisions, provisional canonical vocabulary, alignment and review, and tests. Count retrieved pairs, semantic decisions, abstentions, model calls and unmatched candidates. Confirm serial and concurrent decisions reconcile identically with fixed replies.

Required cases include Paystub playing primary and secondary roles without duplicating its type, an explicit NOA abbreviation, a year-end qualifier that must not disappear, two homonyms with different definitions, a newly discovered term, the transitive conflict above and a distant explicit reference missed by lexical top-k.

Stop after producing a reproducible canonical vocabulary and reviewable alignment proposals.
```

## Prompt 3 · Typed Anti-unification 结构泛化

```text
Implement Stage 3 only. Add typed structural generalization to the Stage 2 output. Treat this as a research hypothesis. Preserve the raw KG, every source-specific binding and all existing ontology identities.

1. Build a small typed expression representation from the real 2.5 events, claims and calculations. Reuse existing expression models when semantics agree. Keep argument order, entity identity, variable equality, literal type, unit, operator, negation, modality, temporal references, quantifiers, condition ownership, alternative membership and exception targets. Never execute expressions as code.

2. Group compatible structures by predicate or event family, argument roles, arity and expression shape. Use indexed blocking. Avoid a global all-pairs search. Explicitly log structures that cannot be aligned. Do not group unrelated actions solely because their verb is the same.

3. Implement a restricted, deterministic first-order typed anti-unification algorithm. Preserve identical constructors and compatible constants. Replace differing compatible subterms with scoped typed variables and retain per-occurrence substitutions. Repeated corresponding subterms must reuse the same variable where identity is shared. Preserve distinctions between independent variables. Do not generalize incompatible units, operators or roles into a wildcard. If no supported common type is known, retain a type requirement for review or abstain.

Keep common reusable relation signatures separate from policy-specific guards. An optional condition present in one occurrence cannot become universal or disappear. Preserve local guards, branch polarity, exceptions and modality as explicit occurrence data. Use a documented deterministic order for multi-example grouping. Do not claim a globally optimal or unique least general generalization outside the implemented fragment.

4. Implement a round-trip check. Applying each occurrence's substitutions and restoring its retained guards must reproduce the original structured expression under explicitly documented safe normalizations. Reject failed round trips and report the first difference. Never normalize away source distinctions to make a test pass.

5. Emit typed patterns.json with input occurrence references, typed variables, substitutions, retained guards, evidence, support by document, and abstention diagnostics. Add a generalize command and a switch that bypasses generalization for the later ablation.

Acceptance examples:
- Two options accepting different documents yield a shared relation pattern without creating every possible option/document combination.
- NOA and Paystub may share a relation signature while the single-income restriction remains local to the applicable NOA use.
- Comparing income on two different documents must not collapse the two document variables.
- Rate multiplied by hours stays separate from the exception that ignores hours.
- Must and may, a positive and a negative branch, and at-least-one versus exactly-one cannot be silently unified.

Test the round trip, input-order invariance, contradictory patterns, one-off examples, invalid substitutions and no-generalization mode. Stop before hierarchy induction or publication.
```

## Prompt 4 · 冷启动本体、层级、关系签名与约束

```text
Implement Stage 4 only. Deliver an end-to-end cold-start draft ontology build from extraction JSON, using profiles, semantic alignment and typed patterns from Stages 1–3. A reviewed seed may be provided explicitly. Use the Shared instructions. No automatic release or graph database dependency.

A. Define the ontology contract

Create independent domain schemas and generated JSON Schemas for a typed ontology draft and occurrence mappings. Include stable concept IDs, definitions, scoped aliases, type hierarchy, event and relation definitions, named argument roles, declared endpoint types or datatypes, enumeration candidates, constraints, review state and evidence references. Keep observed values distinct from closed enumerations. Keep concrete policy claims and calculations in the source KG. Support explicit seed provenance for terms absent from current documents.

B. Induce structure

Borrow graph profiling from ABSTAT, local hierarchy placement from AutoOntic, evidence-bounded decisions from GrOIL and statistical constraint discovery from QSE. Implement the specified behavior without claiming to reproduce these papers.

Generate proposed parent edges from explicit definitions, existing aligned terms, recurring argument profiles and incoming/outgoing properties. Verify that a child denotes a kind of its parent. Keep part-of, role-of, used-for, instance-of and subclass-of separate. Shared attributes are candidate evidence only. Permit supported multiple inheritance. Preserve isolated or unresolved concepts without inventing parents.

Independently aggregate predicate argument signatures, units and datatypes. Use resolved types for abstraction. Preserve incompatible meanings separately. If a common supertype would be too broad, retain scoped alternatives or defer. Never treat an observed endpoint type as automatically asserting a universal range. A relation hierarchy requires semantic implication, not just word overlap.

Generate hierarchy proposals and signature proposals from frozen snapshots. Reconcile direction, incompatible endpoints, cycles and conflicts with reviewed edges. Do not silently break cycles by deleting reviewed evidence. Keep direct evidence even when a display graph removes transitive redundancy. If iterative refinement is needed, rerun only affected components under a small explicit bound, stop on stability, and report nonconvergence. Prevent one unverified hypothesis from becoming the sole evidence for another.

C. Induce constraints conservatively

Record the support numerator, eligible population denominator, missing/unknown observations, independent documents, scope and counterexamples. A rule corpus does not provide a population of real borrowers or submitted documents. Do not interpret policy frequencies as real-world cardinalities. Distinguish observed pattern, local policy constraint and justified ontology axiom. Keep rare exceptions. Do not infer universal disjointness, mandatory properties, cardinality or closed enumerations solely from sampled usage. Keep permitted actions separate from observed events.

D. Compile and test

Provide a single command equivalent to:
python -m p2g.ontology build --input RUN_A --input RUN_B --out NEW_DIR --offline

Write ontology-draft.json, alignments.json, review.json, validation.json and a manifest with relevant intermediate artifacts. Make offline mode fully useful on explicit evidence, with uncertain judgments visible. Validate endpoints, graph acyclicity, argument signatures, mapping versions, source paths and coverage. Export/check schemas. Include a small end-to-end development example with a genuinely induced relation and a source-supported subtype. Test a cycle, multiple parents, missing evidence, unsupported universal constraint, a local threshold, an unclosed enum and a role mistaken for a class.

Report how many candidates were accepted into the draft, deferred and rejected, with reasons. Stop at a validated draft. Do not report unreviewed or inferred material as a released ontology.
```

## Prompt 5 · 增量更新、反例验证与版本发布

```text
Implement Stage 5 only. Extend the working Stage 4 draft builder with reproducible incremental updates and counterexample-guided validation. Keep a clear distinction between generating a draft, validating it and publishing a local version.

1. Frozen batch extension

Support an explicit versioned base ontology plus its associated mappings, manifest, and source/revision inventory. Accept added, changed and explicitly retired sources. Missing a document from an incremental input is not a deletion. Never use a historical output, neighboring ontology or answer key as an implicit seed.

All new documents in a batch must see the same base revision. Reconcile new-to-existing and new-to-new proposals together. Keep reviewed term IDs stable, distinguish new aliases from new meanings, and require explicit decisions for destructive merges, splits, retirements or changed approved definitions. Retain redirects or migration records where applicable. Preserve prior releases unchanged.

Produce a typed changeset listing the base revision, proposed edits, evidence, affected mappings, review decisions and validation requirements. Track dependencies from source occurrences to terms, patterns, constraints and questions. Revalidate affected dependents. Use a documented full check when affectedness cannot be established. Revoke stale evidence on source update and flag terms losing their last support. Reapplying the same inputs should not create duplicate facts, terms or versions.

2. Counterexample-guided refinement

Use a small independent, deterministic set of development probes derived from reviewed source semantics. Compare the same inputs under the base and candidate ontology. For cold start, compare to expected results from reviewed clauses. Hold the policy version fixed for equivalence tests. For deliberate source revisions, keep expected changes explicit.

Compare actual mapped relationships, local guards, eligible alternatives, evidence and branch outcomes within the supported expression fragment. Generate paired cases differing by one material variable. Include true, false and unknown. Missing or unresolved evidence must not become a false negative, an unconditional rule or a successful validation.

Demonstrate that a deliberately mutated mapping, promoted restriction or role collapse changes an observable answer. The probe must consume the candidate mapping or ontology so it cannot pass by reading the same raw rule twice. Report a minimal failing example, affected source IDs, expected versus actual outcomes and the proposed change involved. Distinguish an invalid change from a correction to a known baseline defect.

Use supported Boolean expressions, typed comparisons, roles and bounded enumeration before considering any solver. Do not implement a second full executor. Reuse existing deterministic logic where available. Mark unsupported behavior as untested or unresolved. A finite probe set cannot prove general equivalence.

3. Release controls

Check structural consistency, semantic support and behavioral regressions independently. Return affected conflicts for bounded local reconsideration. Never silently repair authoritative source evidence. Keep unsupported proposals out of the published subset. Block publication on invalid references, unresolved high-impact changes, unapproved behavioral drift or missing required validation. An unresolved unrelated clause may remain visible in review without becoming a released axiom.

Provide documented update, validate and explicit local publish commands or equivalents. Validate a consistent snapshot before publication. Refuse stale base revisions and overwrites. A failed build must leave the old release usable. Record released ontology.json, aligned revision IDs, mappings, review decisions, changeset and build manifest in a new version directory. Preserve reproducibility without new hash mechanisms.

4. Acceptance tests

- A pure threshold revision updates local rules without creating a new shared class.
- In one option, NOA alone requires a single income source. The sibling Paystub alternative has no such restriction in that row.
- Multiple sources allow a path using NOA with the corresponding PITR or another eligible document. Do not require PITR on the other path.
- A separate synthetic policy requires both alternative types to satisfy a common coverage period. Detect dropping the shared qualifier from one branch.
- A semantic merge that invalidates one of these answers is rejected with a counterexample.
- A seed with no changes stays stable. Input order and worker count do not alter the semantic result on replay. A retired source removes its support only. Failed publication leaves the previous release intact.

Use only development cases here. Never tune on the held-out benchmark. Stop after versioned build, update, validation and local release behavior are verified.
```

## Prompt 6 · LadybugDB 双层图和可执行 Q&A

```text
Implement Stage 6 only. Build a reproducible LadybugDB projection for one or more validated Policy KGs plus one explicit ontology release and its versioned mappings. Keep JSON as the source of truth. This stage adds queryable graph behavior, not an open-ended Q&A agent.

Inspect the existing 2.5 graph writer, loader, tables, constraints and tests. Reuse validated projection logic and preserve the original single-run build-db command. Avoid implicit legacy ontology ingestion. If the old writer uses local primary keys, namespace them across input runs and preserve raw IDs for evidence lookup. Do not mutate input files or the old database.

Store static node/edge DDL separately under schemas/graph.py. Keep connection handling, parameterized writes, queries, read-back and cleanup outside the schema package. Use allowlisted fixed labels and edge names. Store open-vocabulary predicates, semantic roles and user strings as data values. Use only the real installed LadybugDB API and supported Cypher features.

Provide two comparable builds or strictly isolated query modes:
- KG only, with no ontology terms or mappings available.
- The same KG plus the selected ontology and mappings.

Represent the three distinct relationship families:
- Policy knowledge and its governing logic.
- Reusable ontology types, properties, roles, hierarchy and justified constraints.
- Typed bridges from a source occurrence to its target ontology term and revision.

Preserve n-ary events, scope, logical groups, exceptions, branch polarity, period, modality and occurrence evidence. A flat edge list is insufficient to distinguish ALL from ANY. Retain structured expressions and use the same deterministic evaluator for logic the graph traversal does not resolve.

Add documented CLI commands for rebuilding a clean database and executing named read-only parameterized queries. Return typed answer IDs, evidence locators and relevant paths in a machine-readable response. Clearly distinguish no supporting record, unresolved evidence, and an explicit negative finding. Do not emit or execute arbitrary model-generated Cypher.

Using small schema 2.5 development fixtures, supply executable queries and integration tests for:
- Which alternative accepts a given document type?
- Which condition governs the NOA alternative and does it govern the sibling Paystub?
- Where does the same Paystub type appear in different document roles?
- Which rule reads a property versus changing it?
- Which source row and footnote support an answer?
- Which policies reference a subtype of a selected parent?
- Which mappings belong to a given document and release?

Compare normalized query results against independent expected sets and the authoritative JSON projection. Include a negative test that detects a dropped qualifier and a multi-document test using identical local IDs. Check endpoint integrity and meaningful query equivalence, not only row counts.

Use the existing project dependency when available. If real LadybugDB tests cannot run, identify the exact environment gap and report the unverified work. Never substitute an in-memory fake and claim database integration passed.

Stop after graph projection, read-back verification and named query support. Do not implement natural-language-to-Cypher generation or change the production executor.
```

## Prompt 7 · 独立 Benchmark、消融与误差定位

```text
Implement Stage 7 only. Add an independent, reproducible offline evaluation harness for ontology construction and KG-backed Q&A. Inspect the existing AgentFlow benchmark/evaluator conventions and reuse them where compatible. Keep benchmark-specific schemas, scorers and answers outside p2g/ontology. Do not change production behavior to optimize for the examples.

1. Data and isolation

Define separate typed JSON/JSONL contracts for cases, gold judgments, predictions and metric reports. Keep accepted answer IDs, evidence, executable reference query expectations, allowed equivalent labels, scope, polarity and expected unknowns in evaluation-only data. Never expose gold answers, gold ontology, held-out reference queries or later revisions to induction, model prompts or retrieval. Gold queries can run as an isolated diagnostic only.

Treat salary-income and paystub examples as development fixtures. Keep related document versions, generated copies and near duplicates in the same split. If no independently reviewed held-out set exists, deliver a runnable development evaluation and describe the missing data. Do not invent a held-out score. The existing extraction ontology.json is never automatically gold.

2. Comparisons

Provide a fair fixed-input induction comparison. Hold the validated KG, initial seed, input order and model/replay configuration constant. Compare a minimal exact-label or lexical baseline with the full pipeline. Add real ablations for role/structure features, typed generalization and counterexample checks. Disabled validation must be limited to isolated evaluation drafts with no publication rights. If a mechanism has no downstream effect, report that honestly.

For retrieval, compare the same KG in LadybugDB with and without ontology assistance. Keep the budget, query intent, source scope, answer formatting and evidence policy constant. Permit ontology expansion only in the enabled condition. Include a small JSON lookup baseline. Add at least one fixture requiring legitimate subtype expansion and one where an overly broad expansion retrieves a wrong sibling.

Keep three layers separate: construction fidelity, reference-query execution, and end-to-end model Q&A. Implement the offline layers with actual runnable baselines. If there is no existing model Q&A runner, support evaluation of imported predictions and clearly label this limitation. Do not simulate model accuracy with gold Cypher. Accept external systems' predictions through the same independent schema without claiming to have run them.

3. Metrics

Implement and document denominators, missing predictions, abstentions, conflict handling, zero denominators and duplicate matching. Report counts before ratios. Prevent double credit through one-to-one matching. Avoid treating an ancestor as an exact synonym.

At minimum measure:
- Typed relation and direct hierarchy edge precision, recall and F1.
- Qualified-relation F1 requiring correct endpoints, condition ownership, modality, scope and material qualifiers.
- Evidence support and locator recovery separately. Label automatic locator checks accurately.
- Mapping accuracy and coverage, false merges, reuse precision/recall, new-term recall and review rate where annotated.
- Candidate recall@k against an independently labeled small reference set.
- Paired question accuracy, evidence precision/recall, answer accuracy, unknown handling and regressions on unchanged cases.
- Cold-build and incremental cost separately from query costs. Record actual model calls, tokens when available, candidate pairs, wall time and query latency. Unknown provider cost must remain unknown. Separate replay timings from live timings.

Do not report metrics unsupported by the provided labels. Keep a count of unscorable and unmapped outputs. For every material failure, produce a diagnostic path from evidence through KG occurrence, ontology mapping, graph projection, query and answer. Label suspected causes as such.

4. Deliver

Supply a documented offline command, small reviewable development fixtures, baseline output, test reports, schema export/check commands and machine-readable per-case and aggregate results. Include tests for leakage, wrong sibling, missing evidence, equivalent wording, duplicate predictions, false role merge and unsupported cases. Run the relevant regression suites. Conclude with a concise implementation inventory and a table of which research claims are supported, untested or blocked. Do not present development cases as a real-policy benchmark or a new state-of-the-art result.
```

