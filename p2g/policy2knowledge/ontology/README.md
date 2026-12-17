# p2g/policy2knowledge/ontology — ontology induction

Stages 1–5 of the ontology subsystem. Stage 1: turn one or more completed **rule extraction 2.5** result directories into
evidence-backed **candidate profiles** (nothing accepted, merged or generalized). Stage 2 aligns them, Stage 3 generalizes
structures, and Stage 4 (`build`) compiles all three into a validated cold-start **draft** ontology — never a release.
Stage 5 (`update` → `check` → `publish`) turns a draft into explicit, versioned local releases and updates them incrementally.

All commands run from `service/` (same environment as `p2g.policy2knowledge.kg_extraction`). The legacy
`python -m p2g.ontology` and `p2g.ontology.*` imports still work as aliases.

```bash
cd service
export PYTHONPATH=agentflow-agentcore-runtime:..

# Offline demo on the committed development fixtures (no credentials, no model, no database)
.venv/bin/python -m p2g.policy2knowledge profile \
  --input ../p2g/policy2knowledge/tests/ontology/fixtures/dev-policy-a \
  --input ../p2g/policy2knowledge/tests/ontology/fixtures/dev-policy-b \
  --out /tmp/ontology-profiles                      # OUT must not exist
.venv/bin/python -m p2g.policy2knowledge validate /tmp/ontology-profiles/profiles.json

# Tests and schema drift check
.venv/bin/python -m pytest -q ../p2g/policy2knowledge/tests/
.venv/bin/python -m p2g.policy2knowledge export-schemas --check    # without --check: regenerate
```

`--input` takes a result directory, optionally named `ID=DIR`. Without an ID the identity comes from the
manifest (`declared_policy_id`, plus `-v<declared_version>`; else `sha-<12 hex of source.sha256>`). A manifest with no
source metadata needs an explicit ID. Identities must be unique within a build; record IDs (`ENT_L0002_01`, …) are
only unique within a document, so every reference carries its `input_id`.

## Input boundary

- Inputs are read with `p2g.policy2knowledge.kg_extraction.graph_db.load_extraction`: the extractor's full validation
  (schema, references, semantic checks, unresolved-claim issues), but **never `ontology.json`**. The default
  `load_result` / `build-db` path still reads a neighboring `ontology.json`, unchanged.
- Only 2.5 results with at least one entity, claim, calculation or event are profiled. 2.3/2.4 results still load
  in the extractor but are rejected here (they have no entities, claims, events or bundles); an enriched result
  with none of those records fails too, so an empty profile cannot pass for complete coverage.
- No seed ontology is accepted at this stage. A seed will be an explicit, separate option of a later stage.
- What a *valid* 2.5 run may still lack: entities, claims, calculations, events, scopes and bundles can each be
  empty; `Rule.event` and `scope_id` are optional; `type_hint` is optional; a condition may have no typed
  `subject_ref`; evidence may omit `mention` or carry an unresolved one; `manifest.source` may be `null`;
  information may have no claims; an unresolved claim is allowed when an issue cites it. The profile reports each as
  a finding or coverage count rather than guessing.

## Output layout

```text
OUT/                       created fresh; an existing OUT is an error and is never modified
  profiles.json            ontology-profiles/1.0  — inputs, candidates, findings
  build-manifest.json      ontology-build-manifest/1.0 — command, inputs, files actually read, counts
```

Nothing is written into an input extraction directory.

## Ownership of artifacts

| Artifact | Owner (stage) | Schema | Status |
| --- | --- | --- | --- |
| `profiles.json` | profile (1) | `schemas/candidates.py`, `schemas/build.py` | inspectable intermediate |
| `build-manifest.json` | each stage writes its own | `schemas/build.py` | inspectable |
| `candidate-decisions.json` (pairs, decisions) | align (2) | `schemas/alignment.py` | inspectable intermediate |
| `vocabulary.json` (provisional canonical vocabulary) | align (2) | `schemas/alignment.py` | provisional, not a release |
| `alignment.json` (occurrence→term mappings, hierarchy/role proposals) | align (2) | `schemas/alignment.py` | proposals only |
| `review.json`, `align-manifest.json` | align (2) | `schemas/alignment.py` | inspectable |
| `patterns.json` (typed patterns, per-occurrence substitutions and guards, abstentions) | generalize (3) | `schemas/patterns.py` | inspectable intermediate; hypothesis, not ontology content |
| `generalize-manifest.json` | generalize (3) | `schemas/patterns.py` | inspectable |
| `ontology-draft.json` (concepts, properties, predicates, hierarchy, enumeration candidates, constraints) | build (4) | `schemas/ontology.py` | validated draft, not a release |
| `alignments.json` (occurrence → draft element, versioned by draft revision) | build (4) | `schemas/build.py` | proposals marked `needs_review` |
| `review.json` (every element's outcome and reasons; deferred/rejected live only here) | build (4) | `schemas/build.py` | inspectable |
| `validation.json`, `manifest.json` | build (4) | `schemas/build.py` | inspectable |
| `seed.json` (the base release as a seed), `candidate.json`, `mappings.json`, `review.json`, `changeset.json`, `manifest.json` | update (5) | `schemas/release.py` | candidate, not a release |
| `ROOT/<release_id>/ontology.json`, `mappings.json`, `review.json`, `changeset.json`, `validation.json`, `probes.json`, `manifest.json` | publish (5) | `schemas/release.py`, `schemas/probes.py` | released, never modified |
| review decisions, development probes | reviewer input (5) | `schemas/release.py`, `schemas/probes.py` | development data |
| adjudication request/response | align (2) | `schemas/protocol.py` | model-facing, not persisted |
| LadybugDB tables | graph projection | `schemas/graph.py` | later |

Four versions stay distinct: the extraction schema version (`2.5`, read from the input), the artifact format
(`ontology-profiles/1.0`, `ontology-build-manifest/1.0` — never `ontology.json` 0.1), the ontology release/revision
(Stage 5: a reviewer-chosen `release_id` plus the draft `revision` it was compiled from) and the model protocol version.

## Layout

```text
schemas/common.py      OccurrenceRef, EvidenceRef, format versions   (imports only extractor schemas)
schemas/candidates.py  observations, candidates, signatures, stats
schemas/build.py       ProfilesFile, findings, input profile, BuildManifest
schemas/generated/     JSON Schemas, produced by scripts/export_schemas.py
induction/index.py     GraphIndex: nodes, explicit edges, reverse references, condition owners
induction/profiling.py profiling, aggregation, determinism
persistence.py         input loading, output writing, version guard
pipeline.py            `profile` stage
align.py               `align` stage (retrieve → adjudicate → reconcile → write)
induction/retrieval.py     units, explicit links, per-channel inverted index, weighted Jaccard
induction/adjudication.py  deterministic decisions, bounded model adjudication, reply validation
induction/reconcile.py     union-find components, contradiction checks, vocabulary, mappings, review
prompts.py             adjudication instructions
schemas/alignment.py   seed, pairs, decisions, vocabulary, mappings, proposals, review, align manifest
schemas/protocol.py    AdjudicationRequest / AdjudicationResponse
schemas/patterns.py    terms, guards, patterns, abstentions, PatternsFile, GeneralizeManifest
induction/structures.py  events, claims, calculations -> typed terms, guards, Stage 2 lookups
induction/terms.py       canonical keys, substitution, first difference
induction/antiunify.py   blocking, restricted typed anti-unification, clustering, round trip
generalize.py          `generalize` stage
schemas/ontology.py    draft contract: concepts, properties, predicates, hierarchy edges, enumerations, constraints, provenance
induction/snapshot.py    the frozen Stage 1-3 + seed + extraction snapshot a build reads
induction/hierarchy.py   structural-predicate lexicon, hierarchy votes, kind checks, cycles, redundancy, hypotheses
induction/signatures.py  predicate signatures, abstraction via accepted edges, property datatypes, enumeration candidates
induction/constraints.py observed patterns (support/eligible/missing/counterexamples) and local policy constraints
draft.py               `build` stage (profile → align → generalize → compile → validate → write)
validation.py          cross-record checks of a patterns artifact, a draft and a release (`check_release`)
schemas/release.py     decisions, source inventory, release ontology/mappings/review, changeset, update and release manifests
schemas/probes.py      development probes, answers, gate report
elements.py            element lookup and references shared by update, changeset, validation
update.py              `update` stage (inventory → derived seed → build → publishable subset → changeset)
changes.py             typed changeset, evidence revocation, dependencies, validation requirements
probes.py              bounded Kleene evaluator of probes through an ontology view (mappings, hierarchy, redirects, axioms)
gate.py                `check` (consistency, structure, support, changes, behaviour) and `publish` (atomic new version)
release_cli.py         `update`, `check`, `publish`, `validate RELEASE_DIR`
cli.py                 `profile`, `align`, `generalize`, `build`, `update`, `check`, `publish`, `validate`
```

## Extraction → profile mapping

| Extraction (2.5) | Profile |
| --- | --- |
| `Entity` kind `type_reference` (+ `aliases`, `type_hint`) | `type` candidate, observation `via: declaration`; the hint is also a `type` observation `via: type_hint` |
| `Entity` kind `instance` / `variable` | not a candidate; observed under the type its `type_hint` (or, for a variable, its `ranges_over` targets) names, carrying its uses; untyped → `entity_untyped` |
| `Entity` kind `role` | `role` candidate (`qualifies` = type hints); observed again `via: played` when an event names it as a participant, with the other participants as `players` |
| `AttributeRef` anywhere | `property` candidate keyed by the owner's type and the attribute; `use` ∈ `condition_read`, `condition_compared`, `action_input`, `action_output` (participant role `output`), `calculation_input`, `calculation_output`, `claim_subject`, `claim_object` |
| `Claim` | `relation` candidate (predicate; subject → object signatures; `source_predicate` wordings) |
| `Rule.event` of a non-inferred rule | `event_type` candidate (actor, modality, negation, temporal, participant roles and types) |
| `TypedValue` (condition value, claim operand, participant, expression operand) | `value` candidate keyed by kind, normalized value and unit; an enumeration yields one per member |
| `Calculation` | property uses for output/inputs; literals as values; `unit`, `period`, expression operator on the observation |
| `governing_context` (scopes, conditional gates, bundles), claim/calculation scope and bundles | `Context` of each observation (`scope_ids`, `branch`, `gates`, `bundles`, `condition_ids`) |
| condition tree leaf | one observation per *use*: `at.path` is the position (`condition.all[0].not`), `negated` an odd number of `not` groups |
| `Evidence` | `EvidenceRef` with `status`: `exact`, `line_only`, `ambiguous_span`, `mention_not_found`, `unverified` |
| `Issue` of an `unresolved` claim | the claim's observations get `promotable: false`, `exclusion: unresolved_claim` |
| inferred (`_inf`) rules | skipped; `inferred_rule_excluded` finding |

A mention is never a write: only `calculation_output` and an `output`-role participant (both stated by the extraction)
are write-like uses.

### Counts

`stats.occurrences` counts observations, `documents` distinct `input_id`s, `statements` distinct
(document, source line) pairs cited, and `repeated_statements` statements whose line text repeats another cited line
of the same candidate (only when the extraction carries the line text). They are never merged into one number.

### Evidence quality

The extractor stores one `unresolved` flag for "mention not found *or* found more than once". Where the cited line's
text is in the extraction (rule/information/issue `original_line`) the profile tells the two apart; otherwise
`unverified`. These are evidence-quality findings, separate from semantic uncertainty.

## Validating a profiles artifact

```bash
.venv/bin/python -m p2g.policy2knowledge validate OUT/profiles.json        # Pydantic contract + version guard
```

or with any JSON Schema 2020-12 validator against
[profiles.schema.json](../schemas/generated/ontology/profiles.schema.json) (`build-manifest.schema.json` for the manifest). The
schemas check shapes; Python code checks what a schema cannot: that an observation is promotable exactly when it has
no exclusion (a model validator) and that every ID resolves in its extraction (the extractor's loader, run before profiling).
Generated files are never edited by hand; `export_schemas.py --check` fails on stale, missing, unexpected files or
unresolvable `$ref`s.

## Limits

- Tests use synthetic fixtures; they prove the contract and the bookkeeping, not extraction quality on real policies.
- Candidate keys are casefolded, whitespace-normalized labels. Nothing is merged across spellings or synonyms yet.
- A property owner is the single type of its entity; an untyped or multi-typed owner gives `owner_type: null`.
- Condition uses that appear only in an inferred rule are not profiled; a condition used nowhere gets `condition_unused`.
- Findings are sorted and profile output is independent of input order; `created_at` in the build manifest is the only
  wall-clock value.

## Stage 2: align

Profiles (and an optional seed) → retrieved pairs → decisions → provisional vocabulary + occurrence mappings + review items.

```bash
# offline, no model: explicit links decide, everything else stays pending
.venv/bin/python -m p2g.policy2knowledge align --profiles /tmp/ontology-profiles/profiles.json --out /tmp/ontology-align
# replay recorded replies (JSON keyed by pair_id); --workers N runs them concurrently with identical results
.venv/bin/python -m p2g.policy2knowledge align --profiles P --out OUT --replies replies.json --workers 4
# live Bedrock adjudication (billed): --model MODEL_ID [--max-calls N]; a --seed SEED.json is the only way a vocabulary enters
.venv/bin/python -m p2g.policy2knowledge validate OUT/vocabulary.json   # any ontology artifact, by format_version
```

Output (a new directory, never overwritten): `candidate-decisions.json`, `vocabulary.json`, `alignment.json`, `review.json`,
`align-manifest.json` (`ontology-*/1.0`). Value candidates stay occurrence-level; the vocabulary covers type, role, property,
relation and event_type candidates.

**Seed** (`ontology-seed/1.0`): `seed_id`, `seed_version`, terms with `term_id`, `kind`, `label`, optional scoped `aliases`,
`definition`, `owner_type`, hints, and `explicit_ids` (candidate IDs the seed declares to be the term, however distant), plus optional
reviewed `broader` (parent seed term IDs of the same kind, used by Stage 4 as reviewed hierarchy edges). Seed terms are frozen for the
whole batch, keep their IDs, are compared with candidates but never with each other, and never merge with each other.
Seeds are read only from `--seed`; a neighboring `ontology.json` is never read.

**Retrieval** compares units (candidates and seed terms of compatible kinds; role↔type pairs allowed for `role_of`). Channels stay separate in
`pairs[].scores`: `explicit` (candidate ID in a seed, stated alias equal to another label, seed label, stated role qualifier),
`lexical` (label/alias tokens), `semantic` (definition tokens, hints, predicates, signatures, wordings), `role`, `attribute`.
Score = weighted Jaccard over binary features, weight `1 + ln(N/df)` per channel. Per unit and channel the top `--top-k` (5)
neighbours with score ≥ `--min-score` (0.2) are kept, ties broken by reference; every explicit link is kept regardless of rank.
`--exhaustive` enumerates all compatible pairs (small-fixture reference only). Dense retrieval is **not implemented**: the project
configures no embedding capability, so this is a lexical/structural baseline and the dense-retrieval experiment is open.

**Decisions** (`subject relation object`): `equivalent`, `narrower`, `broader`, `related`, `role_of` (subject is the role), `distinct`,
`unresolved`. Explicit links are `accepted` (basis `explicit_id`, `explicit_alias`, `seed_alias`, `seed_label` (unambiguous seed label),
`explicit_qualifier`). Other pairs go to the model, one pair per call, only definitions/uses/excerpts and the supplied evidence IDs;
a reply is accepted only if it parses, names the pair, uses an allowed relation, cites supplied evidence IDs, names the role item
for `role_of`, and does not call equivalent a pair where one label carries a qualifier the other lacks. Accepted model decisions are
`proposed`. Everything else (no model, over `--max-calls`, rejected, error, abstained) is `unresolved`/`pending` with its reason.

**Reconciliation** is deterministic: union-find over accepted/proposed `equivalent` decisions; a component with a `distinct`,
hierarchy or `role_of` decision inside it, or with two seed terms, is isolated: nothing in it merges, a `conflicts` entry is written,
members keep separate terms. Term IDs are the seed ID or `term:<smallest member candidate ID>`. Dispositions: `seed`, `merged`,
`new_concept` (supported, no unresolved match), `pending_review` (a match was attempted and not decided), `conflict`,
`unsupported` (no promotable occurrence). Mappings keep occurrence → term separate from decisions, with kind `membership`,
`type_reference`, `property_reference`, `relationship_use`, `role_use` or `event_use`, the vocabulary version, and review
`auto` / `needs_review` / `excluded` (unresolved claims stay excluded). Hierarchy and `role_of` decisions become directed
`proposals` for later validation, not vocabulary content.

Counts in `align-manifest.json`: pairs retrieved (total and per channel), decisions per relation, explicit and model decisions,
abstentions, model calls, rejected replies, unmatched (new-concept) candidates, terms per disposition, conflicts, mappings.

### Limits (Stage 2)

- Offline tests prove the contracts and bookkeeping with scripted replies, not the quality of real adjudication or extraction.
- `explicit_links` checks all compatible pairs (quadratic); fine for the profiled corpus, not for very large vocabularies.
- A later release must feed a reviewed vocabulary back as a `--seed` to reuse its term IDs; converting `vocabulary.json` into a seed is not automated yet.
- Induced IDs depend on the member set (smallest candidate ID), so adding a smaller-keyed member to a merged term renames it unless seeded.

## Stage 3: generalize

Stage 2 output + the extraction runs it came from → typed structural patterns. This is a research hypothesis: the raw KG,
every source-specific binding and all Stage 2 identities are untouched, and `--no-generalize` bypasses it for an ablation.

```bash
.venv/bin/python -m p2g.policy2knowledge generalize --input RUN_A --input RUN_B \
  --profiles /tmp/ontology-profiles/profiles.json --align-dir /tmp/ontology-align --out /tmp/ontology-patterns
.venv/bin/python -m p2g.policy2knowledge validate /tmp/ontology-patterns/patterns.json   # schema + cross-record checks
# ablation: every structure is its own pattern (mode "none"); --workers N runs blocks concurrently with identical results
.venv/bin/python -m p2g.policy2knowledge generalize ... --no-generalize
```

`--input` must be the runs `--profiles` was built from, with the same identities (and the same source SHA-256 where recorded);
anything else is refused. Output `patterns.json` (`ontology-patterns/1.0`) and `generalize-manifest.json`
(`ontology-generalize-manifest/1.0`); an existing OUT is an error. Only extraction data and the Stage 2 output are read.

**Structures** are typed terms (data, never executed) read from non-inferred rules with an `event`, promotable claims and calculations:
- event: `event:<aligned event term>(actor, modality, polarity, negated, temporal|absent, arg:<role>(target, qualifiers...)...)`;
  polarity is the rule's branch (`yes` when unbranched), so a positive and a negative branch never unify.
- claim: `claim:<type>:<aligned relation term>(subject, object|absent, period|absent)`.
- calculation: `calc:<outcome>(output, expr:<operator>(operands...)|absent, unit, rounding, period)`.
- leaves: `entity` (`concept:<term>` for types and roles, `entity:<input>:<id>` for instances and variables, plus kind and type),
  `attribute` (owner, normalized name), `literal` (typed value), `symbol` (a source feature; *fixed* symbols — actor, modality,
  polarity, negation, qualifiers, unit, rounding — must be equal; period and temporal are variable).
- an optional part present in one occurrence and absent in another is a different constructor, so it can neither vanish nor become universal.

**Guards** (condition tree and its checks, branch, gates, bundle memberships incl. exception targets, scopes, condition status) are
copied per occurrence from the extraction and never generalized. Unresolved claims are excluded; inferred do-nothing rules are never read.

**Algorithm.** Structures are blocked by `(kind, head, shallow argument shape)` (no global all-pairs), sorted by `(input, record)`, and each
joins the first cluster it anti-unifies with, otherwise starts a new one. Anti-unification is n-ary and first-order: identical subterms stay
constants; differing entities, literals and non-fixed symbols become a typed variable, and the same tuple of differing subterms reuses
the same variable (shared identity is kept, independent positions stay independent). It fails, instead of building a wildcard, on differing
constructors or operators, fixed symbols, attribute names, entity kinds, entity types without a common type, literal kinds or units, and on
different alternative-bundle operators/counts (`any`/`at_least` vs `exactly_one`). Variable types are the Stage 2 type terms; a binding
without a supported type keeps the variable with a `requirement` and `needs_review`. Not a globally optimal or unique least general
generalization; accepted `narrower_than` proposals are not used to find a common supertype.

**Round trip.** For every occurrence, applying its substitution to the body must give back its original term, and the original and the
guard must equal those freshly derived from the extraction; otherwise the cluster is rejected (`round_trip_failed`, first difference path).
The only equality rules: display `label`s are ignored (they follow from the entity/record), and predicate, role and attribute names are
casefolded and whitespace-normalized as in Stage 1 keys. Nothing else is normalized. `validate` re-checks the same property from the artifact alone.

**Abstentions** (`one_off`, `fixed_mismatch`, `incompatible_structure`, `incompatible_sort`, `incompatible_unit`, `alternation_mismatch`,
`round_trip_failed`, `unresolved_claim_excluded`, `rule_without_event`) record the first difference and the structure it failed to unify with.
Counts (structures, patterns, variables, patterns needing review, abstentions per code) are in `generalize-manifest.json`.

### Limits (Stage 3)

- Offline tests use synthetic structures; they prove the contracts and the behaviour on the listed cases, not real-policy quality or benefit.
- Conditions are guards, not generalized terms; checks such as "income on document A equals income on B" generalize only when stated as a claim.
- Clustering is greedy in sorted order; a different but equally valid clustering may exist. Singletons are `one_off` abstentions, not patterns.
- Attribute names are compared exactly (after normalization); attributes are not typed or aligned to property terms yet.
- Patterns inherit the review state of Stage 2: unresolved or model-proposed terms make a pattern `needs_review`.

## Stage 4: build (cold-start draft ontology)

One command from extraction runs to a validated draft. It runs Stages 1–3 into subdirectories, then compiles them.

```bash
.venv/bin/python -m p2g.policy2knowledge build \
  --input ../p2g/policy2knowledge/tests/ontology/fixtures/dev-policy-a \
  --input ../p2g/policy2knowledge/tests/ontology/fixtures/dev-policy-b \
  --out /tmp/ontology-build --offline                       # OUT must not exist; removed again if the build fails
.venv/bin/python -m p2g.policy2knowledge validate /tmp/ontology-build   # re-runs every cross-record check on a build directory
# options: --seed SEED.json (reviewed, versioned), --replies R.json (offline Stage 2 replay), --workers N, --no-generalize;
# --model MODEL_ID instead of --offline sends Stage 2 adjudication to Bedrock (billed). One of --offline/--model is required.
```

```text
OUT/profile/ align/ generalize/   the Stage 1-3 artifacts this draft was compiled from (listed in manifest.json)
OUT/ontology-draft.json           ontology-draft/1.0, status "draft", revision "draft:<vocabulary>" (e.g. draft:cold-start)
OUT/alignments.json               ontology-draft-alignments/1.0  occurrence → draft element (concept, property, predicate, edge)
OUT/review.json                   ontology-draft-review/1.0      outcome + reasons of every element, incl. deferred/rejected
OUT/validation.json               ontology-validation/1.0        checks and coverage; exit code 1 when invalid
OUT/manifest.json                 ontology-draft-manifest/1.0    command, inputs, files read, seed, lexicon version, counts
```

Versions stay distinct: extraction schema `2.5`, artifact formats `ontology-*/1.0`, the Stage 2 `vocabulary_version`, the draft
`revision` (what every mapping targets; not a release number — releases are Stage 5) and the lexicon `structural-predicates/1`.

**Outcomes.** Every candidate element gets exactly one: `accepted` (explicit evidence or a reviewed seed), `proposed` (in the
draft, needs review), `deferred` or `rejected` (only in `review.json`), each with reason codes. Stage 2 terms: `seed` → accepted;
`unsupported` → deferred (`no_promotable_evidence`); `pending_review` / `conflict` / model-merged → proposed (`identity_unresolved`,
`identity_conflict`, `model_proposed`); otherwise accepted (`source_supported`), downgraded to proposed (`weak_evidence`) when no
evidence is exact or line-only. Counts per outcome, element kind and reason are in `manifest.json`; the CLI prints them.

**Hierarchy** (`subclass_of`, `subproperty_of`, `role_of`, `part_of`, `used_for` kept apart; instance-of is KG membership):
| Evidence | Result |
| --- | --- |
| unconditional definition/assertion claim whose normalized predicate is in the structural lexicon (`isA`, `isKindOf`, `partOf`, `usedFor`, `roleOf`, …), both sides type references | accepted (`explicit_definition` / `explicit_statement`); a normative `rule` claim → proposed |
| the same claim with a condition, gate or unresolved status | deferred (`conditional_statement`) |
| subject a role / an instance; parent a role | rejected (`role_is_not_a_kind`, `instance_belongs_to_kg`, `parent_is_a_role`) |
| `type_hint` on a type reference | proposed `subclass_of` (`extractor_type_hint`) |
| `type_hint` on a role | `role_of` (never a subclass) |
| Stage 2 `narrower_than` / `role_of` proposal | accepted if the decision was accepted, else proposed; role↔type narrower is rejected |
| seed `broader` | accepted (`seed`), never removed |
| shared attributes / predicates between two classes | `hypothesis`, always deferred (`structural_evidence_only`) |

An accepted vote with no exact or line-only evidence leaves the edge `proposed` (`weak_evidence`); Stage 2 decision citations
of excluded (unresolved) occurrences never support an edge; a term with no promotable occurrence is deferred whatever its
Stage 2 disposition. Multiple parents are kept. Edges in a cycle are deferred (`cycle`) with their evidence; reviewed seed edges never are, so a
seed-only cycle fails validation instead of being broken. Self-loops and edges to elements outside the draft are deferred.
`redundant: true` marks a direct edge implied by others; it stays as evidence. Claims of a structural predicate are hierarchy
evidence: the relation is `rejected` as a domain predicate (`structural_predicate`) and its occurrences map to the edge.
Hierarchy and signatures are computed in one pass from one frozen snapshot (deferring an edge cannot enable another), so no
refinement loop runs.

**Signatures.** Predicates are relations (claim predicates) and events (rule event types; modality stays on the KG rule).
Each observed endpoint combination is its own `signature`; each argument lists `observed_types` and datatypes. The
`abstraction` is the lowest common supertype through **accepted** `subclass_of` edges only; it is `deferred` when there is
none (`no_common_supertype`) or when it covers accepted subclasses never observed there (`supertype_too_broad`). Neither is ever a
declared range. Properties carry their observed owner `domain`, `datatypes` (literal kind + unit) and uses; mixed families or
units → proposed (`incompatible_datatypes`).

**Constraints and enumerations.** `observed_pattern` (endpoint types): `support`/`eligible` occurrences, `missing` (untyped or
absent), `documents`, every `counterexamples` occurrence; always `proposed`, even at full support — the denominator is the rule
corpus, not borrowers or documents, so no range, mandatory property, cardinality or disjointness is inferred.
`local_policy_constraint` (a threshold or comparison a condition states): scoped to the stating occurrence, `negated` kept, value
copied for review only (the KG stays the source of truth). `ontology_axiom` needs a seed or explicit definition (model invariant);
none is induced from usage. `enumerations` list observed categorical values of a property and are never `closed` without a seed.

**Validation** (`validation.json`, also `validate OUT`): unique IDs, references (edge endpoint kinds, domains, endpoint types,
abstractions, enumeration and constraint targets), acyclicity of `subclass_of`/`subproperty_of`/`part_of`, signatures
(declared arguments, observed types, abstraction is an accepted supertype), evidence quality of accepted elements and constraint
levels, mapping versions (draft revision, vocabulary version, target kinds), source paths (every cited occurrence is profiled,
lines within the source), review consistency, coverage. `validate ontology-draft.json` alone runs the checks that need no companion file.

**Development example** (the committed fixtures above): `Paystub subclass_of Document` is accepted from the explicit statement
`A Paystub is a Document` (L7) and corroborated by the extractor's type hint; the induced `accept` event has `object: Paystub` in
4/4 occurrences across both documents (an observed pattern, not a range) and `document_role` primary/secondary document (roles,
linked to Document by accepted `role_of`). Most other terms are `proposed` because offline Stage 2 leaves their retrieved pairs pending.

### Limits (Stage 4)

- Offline contract tests on synthetic data; they show the behaviour on the listed cases, not ontology quality on real policies.
- No model adjudicates hierarchy or signatures; non-explicit hierarchy evidence stays proposed or deferred for review.
  `--model` only reaches Stage 2 and was not exercised (no paid inference).
- The structural lexicon is small and English; other wordings of subsumption are missed (they stay ordinary relations).
- Stage 3 patterns are linked (`predicates[].patterns`, `alignments[].pattern_id`) but do not change signatures yet.
- Fixed while building Stage 4: `patterns.json` with an untyped variable could not be read back (`Variable.sort` was required
  but omitted when null); it now defaults to null.

## Stage 5: update, check, publish (incremental versions and counterexample validation)

Three separate commands: generating a candidate, validating it and publishing a local version never blur.

```bash
F=../p2g/policy2knowledge/tests/ontology/fixtures
# 1. generate: a cold-start candidate (no --base); the reviewer's approvals are explicit decisions
.venv/bin/python -m p2g.policy2knowledge update --input $F/dev-policy-c --input $F/dev-policy-d \
  --decisions $F/stage5/decisions-v1.json --out /tmp/cand-v1 --offline
# 2. validate: structure, support, change decisions, development probes (writes nothing; --report NEW_FILE, --full)
.venv/bin/python -m p2g.policy2knowledge check /tmp/cand-v1 --probes $F/stage5/probes.json
# 3. publish: re-validates a consistent snapshot, then writes /tmp/ontology-releases/v1 atomically
.venv/bin/python -m p2g.policy2knowledge publish /tmp/cand-v1 --probes $F/stage5/probes.json \
  --releases /tmp/ontology-releases --release-id v1
.venv/bin/python -m p2g.policy2knowledge validate /tmp/ontology-releases/v1
# an update of v1: named inputs are added or changed; unnamed base sources are carried forward (never deleted)
.venv/bin/python -m p2g.policy2knowledge update --base /tmp/ontology-releases/v1 --input $F/dev-policy-c \
  --out /tmp/cand-v2 --offline          # [--retire INPUT_ID] [--decisions D.json] [--workers N]
.venv/bin/python -m p2g.policy2knowledge publish /tmp/cand-v2 --probes $F/stage5/probes.json \
  --releases /tmp/ontology-releases --release-id v2   # refused: no change against v1, no new version
```

**Sources.** Each candidate and release carries an inventory: `input_id`, path, the run identity the extraction manifest
states (source sha256 and path, declared policy/version, `started_at`, `model`, `code_version` — compared field by field, no
new hash) and `active`/`retired`. A named input whose `input_id` is in the base is `unchanged` (same run) or `changed`; a new
one is `added`. A base source that is not named is carried forward from its recorded path; if that run changed on disk, the
update stops and asks for an explicit `--input ID=DIR`. Only `--retire ID` makes a source inactive. A new policy version with a
new declared version is a new `input_id`: add it and retire the old one.

**Base and identities.** `--base` names one released directory, the only seed of an update (no neighbouring ontology, earlier
output or answer key is read). It becomes `OUT/seed.json` (`seed_id: release`): every released concept, property and predicate
with its ID, label, aliases, definition, member candidate IDs (`identities`) and reviewed `subclass_of`/`subproperty_of` edges.
Stage 2 links every member candidate to its released term (`explicit_id`), so reviewed IDs stay stable; a new spelling an
existing alias or label covers joins the term (`members_added`, a new alias); anything else becomes its own term (a new
meaning). All sources go through one Stage 4 build that sees the same base revision, so new-to-existing and new-to-new
proposals reconcile together. Stage 2 never merges two seed terms (`seed_identity_collision`). Stage 2 now accepts a seed ID
starting with `term:` only when the term lists the candidate that ID names, and refuses colliding term IDs.

**Decisions** (`ontology-review-decisions/1.0`, every entry with a rationale): `approve` / `reject` a candidate element;
`merge` (into a surviving element: a redirect), `split` (named member candidates move to a new element), `retire`, `redefine`
(approve a changed definition) — the only ways a released element changes meaning or disappears; `promote` (a local
constraint becomes an `ontology_axiom` justified by `review_decision`); `accept_drift` (a probe's changed answer, where no
expected answer is given). Decisions referring to unknown elements, a merge across kinds, approving an observed pattern, or an
identity decision without `--base` stop the update before anything is written.

**Publishable subset** (`candidate.json`, `ontology-release/1.0`): a draft element is published when it is accepted, or
proposed and approved (it then keeps `status: proposed` with reason `review_approved`); not retired or merged; supported by an
active source or a declared seed — the derived release seed never counts as provenance, so an element whose last source was
retired or changed away is `no_support`; and every element it references is published (a bounded fixpoint;
`dependency_not_published` otherwise). Observed patterns are never published. A released element keeps its released status
and reasons. `mappings.json` targets only published elements (others `deferred`/`excluded`); `review.json` lists every
element's publication outcome and the decisions applied; `migrations` keep merges, splits and retirements across releases.

**Changeset** (`changeset.json`): base release and revision, sources, decisions, and typed changes, each with evidence
`revoked`/`added`, `affected_mappings` (occurrences whose target changed), `decision_ids` and `requires_decision`:

| Change | Impact | Resolved by |
| --- | --- | --- |
| `element_added`, `members_added`, `aliases_changed`, `support_changed`, `local_constraint_changed`, observational `element_modified` | low | — |
| `definition_changed` | high | `redefine` |
| `members_removed`, `split` | high | `split` |
| `merged`, `retired` | high | the `merge` / `retire` decision |
| `support_lost` (only retired or changed-away sources supported it) | high | `retire` |
| `element_removed` (a released concept, property, predicate, edge or enumeration no longer induced) | high | `retire`, or the decision that removed what it references |
| `promoted`, `element_modified` of kind, label, level, endpoints, closure | high | `promote` / explicit decision |

Elements are compared on meaning: statuses, reasons, provenance and counts are left out; evidence is compared separately.
An occurrence of a changed or retired source is revoked unless the same record states it with the same evidence again.
`changed_elements` (direct changes, endpoints of changed edges, what changed constraints are about), `affected_elements`
(their transitive dependents), `affected_patterns` (Stage 3) and `dependencies` record what must be revalidated.

**Check** (`check CANDIDATE --probes P.json`; exit 0 when publishable): a consistency snapshot (every file names the same
revision, base and sources; the base is the release the update read; every active source is still the run the update used),
then independent checks: `draft_structure` (all Stage 4 checks of `OUT/build`), `release_*` (Stage 4 checks on the published
subset plus closure, migrations and identities, sources), `support`, `changes` (every high-impact change resolved) and
`behavior`. `reconsider` lists the unresolved changes and the changes/decisions behind each counterexample, for local
reconsideration by the reviewer; nothing is repaired automatically and no refinement loop runs.

**Probes** (`ontology-probes/1.0`, development data only, never a held-out benchmark): a question in ontology IDs about one
document — `predicate`, `argument`, optional `role_argument`, KG `scope` label and `within` concept — with fixed facts and one
varied property over paired cases (at least two known values and one unknown) with reviewed expected answers. The answer is
every alternative path (alternatives `any`/`exactly_one` × requirements `all` bundles; rules outside bundles are single paths)
that contains a rule realizing the predicate, with its status (`eligible`/`ineligible`/`unknown`), requirements (concept,
role, qualifiers, prohibition) and guard readings. The evaluator reads the KG's rules, conditions and bundles but resolves the
predicate of each rule, each participant's concept and each guard's property **only through the candidate's mappings**, plus
its published hierarchy (`within`), redirects and axioms (a promoted equality decides unknown facts; facts contradicting an
axiom are reported `inconsistent`). Three-valued logic: unknown is never false; an unmapped event, participant or guard makes
the case `unresolved`; gates, exception/applicability bundles over the probe's rules, `at_least`/`at_most`, `value_ref`,
quantifiers, `exists`, dates and more than 64 paths make it `untested`. A finite probe set proves no general equivalence.

| Case outcome | Classification | Blocks publication |
| --- | --- | --- |
| candidate = expected | `matches_expected`, or `corrects_baseline` when the base answer was wrong | no |
| candidate ≠ expected | `regression` (base was right), `known_defect` (base equally wrong), `invalid_change` (no base comparison) | yes |
| an expected answer distinguishes IDs a merge collapses | `invalid_change` (a merge erasing a distinction) | yes |
| no expected answer: candidate = base / ≠ base | `equivalent` / `drift` (`approved_drift` with `accept_drift`) | drift: yes |
| unresolved / untested / inactive input | `unresolved` / `unsupported` / `input_inactive` | yes for a `required` probe |

Expected IDs are redirected through merges before comparison. The base comparison runs only when the probe's source is
`unchanged` (equivalence holds the policy version fixed); for a changed source the expected answers must state the deliberate
change (a new probe-set version). A failing probe reports a **counterexample**: the failing case with the fewest known facts
(a drift is shrunk further by dropping fixed facts one at a time), the expected-but-missing and produced-but-unexpected
paths, the source records involved and the change/decision IDs touching what the case read.

**Incremental revalidation.** Structure, support and changes are always checked in full. Behaviour: a probe is re-evaluated
when its source is not `unchanged`, when it is new or edited relative to the base release's `probes.json`, when its base
result was not a pass, or when its recorded `reads` (every ontology ID the evaluation consulted) meet `changed_elements`;
otherwise the base result is carried forward (`mode: carried_forward`). The full probe set runs when affectedness cannot be
established — a cold start, any `merge` or `split` (redirects any probe may name), a base without recorded probe results —
on `check --full`, and always in `publish`, so a candidate edited after `update` cannot slip through.

**Publish** (`publish CANDIDATE --probes P.json --releases ROOT --release-id ID`): refuses an invalid release ID, an existing
`ROOT/ID`, a stale base (the candidate's base must be the head of `ROOT`'s single release chain; a cold start needs an empty
`ROOT`), a base read from another directory, an empty changeset (reapplying the same inputs creates no version) and any blocked
check. It writes `ontology.json` (`status: released`), `mappings.json`, `review.json`, `changeset.json`, `validation.json`
(the gate report, including each probe's `reads`), `probes.json`, `decisions.json` and `manifest.json` into a temporary
directory under `ROOT` and renames it into place; a failure removes the temporary directory. Earlier versions are never
modified, so a failed publication leaves the previous release current.

**Development example.** Policy C: under Option 1 the NOA alone needs a single income source while the sibling Paystub has no
restriction; with multiple sources the NOA needs the corresponding PITR or a Paystub (PITR only on its own path). Policy D: a
T4 or a Paystub, both covering the most recent 12 months. The tests show: a pure threshold revision (12 → 18 months) changes
only the two local constraints (`local_constraint_changed`) and needs the probe set to state the new expectation; dropping the
shared guard from the Paystub branch fails every case (the minimal counterexample is the all-unknown case: Paystub wrongly
`eligible`); merging PITR into NOA, or the two roles, is rejected because the expected answer distinguishes them; promoting
"income source = single" to an axiom turns the unknown case's NOA path `eligible` and the multiple case `inconsistent`; a
mapping mutated after `update` fails at `publish`; retiring D revokes only D's evidence (Paystub keeps C's) and leaves T4 and the
coverage property `support_lost` until retired by decision.

### Limits (Stage 5)

- Offline contract tests on synthetic development data. They show the behaviour on the listed cases; they say nothing about
  ontology or extraction quality on real policies, and the probes are a finite development set, not an equivalence proof.
- An update cannot take a user seed (`--seed` is cold start only); a reviewed term absent from the base release must be induced.
- Probe evaluation covers the fragment above; non-equality axioms do not decide unknown facts; gates and exceptions are untested.
- The run identity is what the extraction manifest states: a run edited in place without a new manifest identity is not
  detected as changed (its differences still appear in the changeset, since every update rebuilds from the sources).
- Release paths are recorded as given; carried-forward sources must stay readable at those paths (run from the same directory).
- `--model` reaches Stage 2 only and was not exercised (no paid inference).

## Next stage entry point

Stage 6 (LadybugDB two-layer graph, executable Q&A) starts from a release directory: `update.read_release(ROOT/ID)` gives the
released `OntologyRelease`, its `ReleaseMappingsFile` (occurrence → released element, `revision` and `release_id`) and the
manifest's source inventory (paths of the 2.5 extraction runs). `probes.evaluate` shows how a question is answered through
mappings; Stage 6 should project the same view instead of reimplementing it, and must not modify released directories.
