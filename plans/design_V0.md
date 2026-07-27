# Part 0: The System at a Glance

Three artifacts plus a folder of on-disk **skills**, split by **owner** and **lifecycle**:

| Artifact | Owner | When created | Mutability |
|---|---|---|---|
| **Graph (SOP)** | LLM generator (you own it) | Offline, regenerable | Thrown away & rebuilt |
| **Overlay** | Human | Offline, stable | Hand-edited, rarely |
| **Run log / state store** | Runtime engine | Per execution | Append-only |
| **Skills** (on disk) | Human | Offline, stable | A folder of prose + pinned data per skill |

The **joins** between them:

```text
graph.nodes[id]                --id--> overlay.nodes[id]              (node augmentation)
overlay.nodes[id].skills       --slug--> skills/<policy>/<slug>/      (skill binding -> on-disk folder)
node.reads / node.writes       --key--> graph.state_keys              (data-flow contract, one home)
runtime get / put              --key--> graph.state_keys              (scope + write_policy enforced)
overlay.graph_hash             --------> pins the specific graph      (explicit, checked binding)
run.*.hash                     --------> pins graph + overlay         (reproducible replay)
```

**Guiding principles** (every decision traces to one):

- **One fact, one home** — no duplication → no drift.
- **Human/machine seam** — regenerating the graph never touches human work.
- **The node owns its data contract and its prompt** — a skill adds reusable know-how, never a competing contract.
- **Skills are an on-demand tool/workflow library** — the node's agent consults them; it never hands control to them.
- **Detect, never silently corrupt** — collisions and staleness raise errors.
- **Engine decides, not the LLM** — dispositions computed from structured findings.

---

# Part 1: Graph (SOP) Schema

**LLM-generated, trusted, regenerable.** Owns topology, node descriptions, data flow, the declared state-key contract, and policy-defined severity (`on_fail`).

```json
{
  "graph_metadata": {
    "policy": "paystub",
    "schema_version": "1.0.0",
    "generated_at": "2026-07-22T00:00:00Z",
    "generator": {
      "model": "gpt-x",
      "thinking_level": "high",
      "prompt_hash": "sha256:...",
      "source_policy_hash": "sha256:..."
    }
  },

  "scopes": ["run", "subject"],
  "disposition_levels": ["suspicious", "suspicious_or_reject", "reject"],

  "state_keys": {
    "paystub_document": {
      "scope": "subject",
      "producer": null,
      "write_policy": "once",
      "kind": "handle"
    },
    "current_ei": {
      "scope": "subject",
      "producer": "extract_fields",
      "write_policy": "once",
      "kind": "scalar"
    },
    "ytd_ei": {
      "scope": "subject",
      "producer": "extract_fields",
      "write_policy": "once",
      "kind": "scalar"
    },
    "ei_caps_reference": {
      "scope": "run",
      "producer": "setup",
      "write_policy": "once",
      "kind": "handle"
    },
    "ei_result": {
      "scope": "subject",
      "producer": "check_ei_cap",
      "write_policy": "once",
      "kind": "object"
    }
  },

  "nodes": {
    "extract_fields": {
      "description": "Extract expected paystub fields (current/YTD EI, ...) from the document.",
      "depends_on": [],
      "reads": ["paystub_document"],
      "writes": ["current_ei", "ytd_ei"],
      "is_terminal": false
    },
    "check_ei_cap": {
      "description": "Validate YTD EI deductions against the CRA EI annual cap when current EI is 0.",
      "depends_on": ["extract_fields"],
      "reads": ["current_ei", "ytd_ei", "ei_caps_reference"],
      "writes": ["ei_result"],
      "on_fail": "suspicious",
      "is_terminal": false
    }
  }
}
```

### Field explanations

**`graph_metadata.generator`** — provenance of how this graph was generated (the generation act, **not** runtime behavior): `model`; `thinking_level` (generation-time reasoning effort, not a runtime knob); `prompt_hash`; and `source_policy_hash` (the reproducibility anchor — change the policy, regenerate; old runs still point at the old graph hash).

**`scopes`** — declared list of isolation dimensions. `"run"` = once per execution (shared config, reference data); `"subject"` = once per subject/document. Declaring scopes generically (rather than hardcoding "one document per run") lets one engine handle single-subject and multi-subject runs without special-casing.

**`disposition_levels`** — the policy's declared severity vocabulary (e.g. `suspicious` / `suspicious_or_reject` / `reject`). A node's `on_fail` must be one of these. Declaring it per graph (rather than baking one fixed enum into the validator) lets different policies use different severity vocabularies. Validated by `on_fail_declared`, exactly mirroring `scope_declared`.

**`state_keys`** — the contract for runtime state; the linchpin of the whole system. Each key declares:

- `scope` — which isolation dimension it lives in.
- `producer` — the node(s) that write it: a **single node id**, a **list of candidate node ids**, or `null` (seeded at run start). See "Multiple candidate producers" below.
- `write_policy` — `"once"` (second write to the same `(key, subject, attempt)` = error), `"append"` (multi-valued list), or `"accumulate"` (reducer). `once` is what catches the overwrite bug.
- `kind` — `scalar` / `object` / `handle`. `handle` = "large blob stored out-of-context, passed by reference" (the raw document is never loaded into a prompt).

**Multiple candidate producers (get-or-compute).** A `once` key may declare several candidate producers when more than one node can produce the value (e.g. a primary extractor and a fallback the executor reroutes to). It stays sound because each candidate uses **get-or-compute**: it `get`s the key first and only `put`s if the value isn't already present. Whichever candidate runs first writes; any later one reads the existing value and never writes — so the single-write invariant holds without an "exclusive branch" primitive. The validator checks the static half (`once_key_producers_match_writers`: the set of nodes writing the key equals the declared `producer` set); guaranteeing at least one candidate actually fires for a subject is a runtime (executor) concern.

**`nodes[id]`** — the trusted structure:

- `description` — the generated baseline prompt for the step.
- `depends_on` — **topology only**, for scheduling/ordering (checked acyclic).
- `reads` / `writes` — **authoritative** lists of state keys. Data flow is derived by matching a node's `reads` against each key's `producer`.
- `on_fail` — **optional**; when present must be one of `disposition_levels`. Present only on check nodes that emit a pass/fail finding; a node without it contributes nothing to disposition.
- `is_terminal` — routing hint.

**The node owns the prompt.** At runtime the executor agent's prompt for a node is `node.description` + `overlay.guidance` (if any), with `node.reads` projected in as values. There is no separate per-skill prompt (see Part 3).

---

# Part 2: Overlay Schema

**Human-edited, keyed by `node_id`, bound to exactly one graph.** Its narrow job: *complete or correct an incomplete node description and bind skills*. One combined object per node; absent entry = generated node runs as-is.

**Cardinality:** one graph → many overlays; one overlay → exactly one graph (declared explicitly by `graph_hash`).

```json
{
  "overlay_metadata": {
    "policy": "paystub",
    "version": "0.1.0",
    "graph_hash": "sha256:..."
  },

  "nodes": {
    "check_ei_cap": {
      "skills": ["ei-cap"],
      "guidance": "Include the pay date in the result. When Current EI is non-zero, skip the check and treat as valid. When both Current and YTD EI are 0 or blank, skip and treat as invalid."
    }
  }
}
```

### Field explanations

**`overlay_metadata.graph_hash`** — the specific graph this overlay targets, pinned by hash. This makes the graph↔overlay binding **explicit and checked** rather than implicit-by-node-id-coincidence. If you regenerate the graph, its hash changes and stale overlays **fail validation loudly** (`overlay_graph_hash_matches`) instead of silently detaching. Multiple overlays can target the same graph (many-to-one is first-class); they all carry the same `graph_hash`.

**`nodes[id]`** — **one combined object per node** the human touched, holding all augmentations together. This is deliberately **not** the rejected "parallel maps" shape (separate `skills` / `guidance` top-level maps each keyed by node). One object per node means everything about a node lives in one place — easier to read and edit, and no risk of parallel maps disagreeing about which nodes exist.

- **`skills`** — a **list** of bare slugs, each resolving to an on-disk skill folder (Part 3). Empty/absent = the node runs on its own prompt with no skills. Because it's a list, one node can offer many skills; because two nodes can list the same slug, one skill can serve many nodes (many-to-many). At runtime the node's single agent consults these skills, may run several, consolidates their outputs, then performs the node's write.
- **`guidance`** — human text that **completes** the node's description. **Additive, not replacement** — it's "the missing piece," not "the whole prompt." Runtime-override only (not fed back into the generator). This is your renamed `static_prompt`, now isolated in the human artifact so regenerating the graph never disturbs it.

**What moved out:** `on_fail` is **no longer in the overlay** — it moved to the graph (`nodes[id].on_fail`), because severity is defined by policy and the graph is generated from policy. The overlay now holds only human-authored augmentation (`skills`, `guidance`).

---

# Part 3: Skills (on disk) — no registry artifact

**There is no registry file and no per-skill JSON sidecar.** A skill is simply a folder of human-authored content that the node's agent may consult:

```text
skills/<policy>/<slug>/
  SKILL.md                    # the workflow / know-how the node's agent reads on demand
  references/cra_ei_caps.json # pinned, hashed reference data (anti-hallucination)
  examples/ tests/            # optional
```

- **Slug = folder name = sole identity.** The overlay binds to it; validation resolves it to this folder (`overlay_skill_resolves`).
- **`SKILL.md` is the skill.** The human-authored instructions/workflow the agent reads when it decides the skill is relevant. Its opening lines double as the "what / when to use" blurb the agent selects on.
- **`references/` holds pinned data files**, loaded **hashed** into context — never model memory. This is the biggest anti-hallucination lever: any "known value" comparison (EI caps, CPP caps, holidays) reads from a hashed file.
- **A skill declares no `reads` / `writes` / `prompt_template` / `prompt_variables`.** The node owns the data contract and the prompt; duplicating them on the skill only created a drift surface, so it's gone.

### How a skill operates at runtime

1. The node has **one executor agent**. Its prompt is `node.description` + `overlay.guidance`, with `node.reads` projected in as values (the engine does the `get`s).
2. The node's bound skills (by slug) are presented to that agent as an **available tool/workflow library**.
3. The agent decides which skill(s) to consult, reads their `SKILL.md`, uses the pinned `references`, may run several, **consolidates** their outputs, and performs the single node write (`node.writes`) — the engine does the `put`.
4. Because one agent owns the output, there is no per-skill write to keep disjoint and no per-skill prompt to assemble. The LLM returns a **structured finding**; the engine maps it to a disposition (Part 4).

### Why keep skills at all (vs. inlining into `guidance`)

Reusable, content-hashable know-how plus pinned data that many nodes/policies can share — kept in the human/machine seam so regenerating the graph never disturbs it. `guidance` is a one-node tweak; a skill is a portable capability.

### The many-to-many mapping (node ↔ skill)

- **One node → many skills:** `overlay.nodes[id].skills` is a list.
- **One skill → many nodes:** two nodes can list the same slug; both resolve to the same on-disk folder.

Nodes reference skills by slug; skills never reference nodes or each other. This keeps skills reusable and dependency-free.

---

# Part 4: Run Log / State Store Schema

**Runtime, append-only, provenance-carrying.** Split into two structures maintained by one accessor: a fast-lookup **current view** and an **audit history**.

```json
{
  "run_id": "run-2026-07-22-abc123",
  "policy": "paystub",
  "graph_hash": "sha256:...",
  "overlay_hash": "sha256:...",
  "started_at": "2026-07-22T00:00:00Z",

  "subjects": ["user1", "user2"],

  "state": {
    "current_ei": {
      "user1": {
        "1": { "value": 0, "hash": "sha256:c1" },
        "2": { "value": 0, "hash": "sha256:c1" }
      },
      "user2": {
        "1": { "value": 0, "hash": "sha256:c1" }
      }
    },
    "ytd_ei": {
      "user1": {
        "1": { "value": 950.00, "hash": "sha256:y1" }
      }
    },
    "ei_result": {
      "user2": {
        "1": {
          "value": { "valid": false, "cap": 1049.12, "pay_date": "2025-07-01" },
          "hash": "sha256:r2",
          "inputs": {
            "current_ei":       { "attempt": 1, "hash": "sha256:c1" },
            "ytd_ei":           { "attempt": 1, "hash": "sha256:y0" },
            "ei_caps_reference": { "attempt": 1, "hash": "sha256:ref" }
          }
        }
      }
    }
  },

  "history": [
    {
      "state_key": "ei_result",
      "subject": "user2",
      "attempt": 1,
      "value": { "valid": false, "cap": 1049.12, "pay_date": "2025-07-01" },
      "hash": "sha256:r2",
      "inputs": {
        "current_ei":        { "attempt": 1, "hash": "sha256:c1" },
        "ytd_ei":            { "attempt": 1, "hash": "sha256:y0" },
        "ei_caps_reference": { "attempt": 1, "hash": "sha256:ref" }
      },
      "node": "check_ei_cap",
      "skills_used": [{ "slug": "ei-cap", "hash": "sha256:skillmd" }],
      "step": 14,
      "prompt_sent_hash": "sha256:...",
      "references_used": [{ "file": "cra_ei_caps.json", "hash": "sha256:..." }],
      "produced_at": "2026-07-22T00:01:14Z",
      "tokens": { "in": 812, "out": 96 }
    }
  ],

  "dispositions": {
    "user1": {
      "final": "clear",
      "contributions": [{ "node": "check_ei_cap", "on_fail": "suspicious", "result": "pass" }]
    },
    "user2": {
      "final": "suspicious",
      "contributions": [{ "node": "check_ei_cap", "on_fail": "suspicious", "result": "fail" }]
    }
  }
}
```

### The two-axis addressing (the key design)

```text
state[state_key][subject][attempt] = { value, hash, inputs?, ... }
```

- **`state_key` outermost** — matches the key-first vocabulary everywhere else; "who has an `ei_result`?" is `state["ei_result"].keys()`; raggedness lives naturally inside each key's map.
- **`subject` = identity** (isolation boundary; user1 and user2 never collide).
- **`attempt` = recency** (re-executions; `get` returns latest by default).

**Why two axes:** they separate the two orthogonal questions **"whose data?"** and **"which execution?"** that a single `run_key` couldn't answer. The situation now *places itself*: different documents → different `subject`; re-runs of one document → different `attempt`. No classification at write time.

### `state` vs `history`

- **`state`** — the materialized "latest per (key, subject, attempt)" view. Runtime reads are O(1) indexed lookups, no scanning.
- **`history`** — append-only, never mutated, full provenance. One entry per **node execution**, not per write: the provenance fields (`node`, `step`, `prompt_sent_hash`, `produced_at`, `tokens`, `skills_used`) are always present, while the state-write fields (`state_key`, `attempt`, `value`, `hash`, `inputs`) appear only when the node wrote a key. A node that acts only on a decision (a routing choice, a pass/fail) records that in an optional **`outcome`** object and writes no key; a pure no-op records neither. `skills_used` is a **list**, since one agent may consult several skills for one execution.
- `get_history(state_key, subject)` scopes by key; **`get_node_history(node)`** scopes by node (every execution that node produced, in order) so you don't linear-scan the flat log by hand.

### Provenance & staleness (option 1, chosen)

Each derived value stores **`inputs`** = `{key: {attempt, hash}}` — what it was computed from. On `get`, the accessor re-reads each input at latest and compares hashes; a mismatch raises **`StaleValueError`** instead of silently returning a value computed from now-changed inputs. Critically, **`inputs` is built by the engine from the node's declared `reads`**, not self-reported — so the record can't forget a dependency (and couldn't include one the node didn't declare, since `reads` is what the engine projected into the agent's context).

- Check is **one level deep** (each read validates its own direct inputs; composes to full coverage).
- Check runs on `get`; **not** on `get_history` (audit wants to see stale values).
- Default-on; cost is a few dict lookups + hash compares, negligible vs. an LLM call.
- **`StaleValueError` handling is engine policy** (re-run the producer once, then hard-fail) — decided in the executor, not the accessor.

### `dispositions`

Computed by the **engine** from structured findings + the graph's `on_fail`, per subject, following the policy's 3-tier logic (any reject-fail → Reject; else any suspicious-fail → Suspicious; else Clear). Only nodes that carry `on_fail` and emit a finding contribute. **The LLM never edits the final label** — it returns a structured finding; the engine maps findings → disposition. This directly serves the less-hallucination / stable-performance goals.

---

# Part 5: The Accessor Contract (the single choke point)

Every skill touches state *only* through this. Swapping JSON → SQLite later touches no skill.

```python
class StateStore:
    def get(self, state_key, subject, attempt="latest", check=True):
        """Resolve latest attempt for (state_key, subject).
        If check and the entry has `inputs`, verify each input's current-latest
        hash matches the recorded hash; mismatch -> StaleValueError.
        Returns the value (never the wrapper)."""

    def get_history(self, state_key, subject):
        """All attempts + full metadata for one (state_key, subject). No freshness check."""

    def get_node_history(self, node):
        """Every history entry produced by `node` (writes, decisions, no-ops),
        in order. The node-scoped counterpart to get_history."""

    def put(self, state_key, subject, attempt, value, reads):
        """inputs = {k: {attempt, hash} for k in reads}  # engine-built from the node's reads
        Enforce write_policy (once -> error on duplicate (key, subject, attempt)).
        Append to history; set state[key][subject][attempt]."""

    def list_subjects(self):
        ...
```

Runtime read for a skill is unambiguous: `get("current_ei", current_subject)` → latest attempt, freshness-checked. The skill sees neither `attempt` nor `scope` — the engine owns "current subject," the accessor owns "latest attempt + staleness."

---

# Part 6: Build-Time Validator Rules

Run over `{graph, overlay}` plus the on-disk `skills/<policy>/` folder. **These rules are what keep the artifacts from drifting** — they turn every seam into a checked invariant. Rules are named for what they check (no numbers) and grouped by what they need.

**Graph-internal** (need only the graph):

- **`reads_writes_exist`** — every `node.reads` / `writes` key exists in `state_keys`.
- **`once_key_producers_match_writers`** — for every `write_policy: once` key, the set of nodes that write it equals its declared `producer` set (single id or list; no undeclared writer, no missing producer).
- **`acyclic`** — `depends_on` is acyclic (topological sort succeeds).
- **`data_available_before_read`** — for every non-seeded key a node reads, at least one of the key's producers is in the node's transitive `depends_on`.
- **`scope_declared`** — every `state_key.scope` is in the declared `scopes` list.
- **`on_fail_declared`** — every node's `on_fail` (when present) is in the graph's own `disposition_levels`.

**Overlay ↔ graph:**

- **`overlay_nodes_exist`** — every `overlay.nodes[id]` exists in `graph.nodes`.
- **`overlay_graph_hash_matches`** — `overlay_metadata.graph_hash` equals the graph's canonical hash (regenerating the graph makes stale overlays fail loudly instead of detaching silently).

**Overlay ↔ skills (filesystem):**

- **`overlay_skill_resolves`** — every bound slug resolves to `skills/<policy>/<slug>/` on disk with a non-empty `SKILL.md`.

**Removed with the registry:** `required_fields`, `status_version`, `policy_match`, `prompt_variables_subset`, `skill_contract_subset`, `multi_skill_writes_disjoint`, and the stub-skill warning (there is no `status` field anymore). Their whole job was to police the skill's duplicated data/prompt contract and lifecycle metadata — both gone.

**Emits:** a `validation` result (`errors` fail the build; `warnings` don't).

---

# Part 7: Implementation Plan

Sequenced so each phase is independently testable and later phases build on validated earlier ones.

### Phase 0 — Schema formalization & fixtures (foundation)

- Write **JSON Schema (draft 2020-12)** files for the **three artifacts** (`graph`, `overlay`, `run_log`).
- Build a **golden fixture set**: a small hand-written valid `{graph, overlay, run_log}` bundle (the EI example) plus a `skills/ei-cap/` folder (`SKILL.md`, `references/cra_ei_caps.json`). This is the regression anchor for everything downstream.
- **Exit:** golden bundle passes JSON-Schema validation.

### Phase 1 — Validator

- Load `{graph, overlay}`; discover `skills/<policy>/`; run every rule.
- Emit a `validation` result; non-zero exit on errors.
- **Tests:** golden bundle passes; a mutation suite (unknown key, duplicate/missing producer, cycle, unavailable read, undeclared scope/on_fail, unknown node, stale `graph_hash`, unresolved slug) each fails with the correct error.
- **Exit:** every rule has a passing and a failing test. **Build this before the engine — it's cheap and catches the drift class of bugs at author time.**

### Phase 2 — State store (`StateStore`)

- Implement the accessor exactly per Part 5, backed by the Part 4 JSON shape.
- Implement `write_policy` (`once` / `append` / `accumulate`) and the staleness check.
- **Tests:** two-subject isolation; `once` collision raises; re-execution creates a new attempt; `get` returns latest; **`StaleValueError`** fires when an input changes; `get_history` is unaffected.
- **Exit:** the overwrite bug and the cross-attempt staleness bug are both *impossible to reproduce silently*.

### Phase 3 — Executor (single-subject)

- Topological walk of `graph.nodes`; for each node, project `reads` into a prompt (`node.description` + `overlay.guidance`), call the LLM agent, `put` the `writes`.
- Compute `dispositions` from structured findings + the graph's `on_fail`.
- Decide **`StaleValueError` policy** here: re-run producer once, then hard-fail.
- **Exit:** deterministic disposition given mocked LLM outputs.

### Phase 4 — Skill consultation

- Resolve `overlay.skills` → on-disk folders; present them to the node's agent as a tool/workflow library; the agent consults, may run several, consolidates, and the node performs one write. Load `references/` (hashed).
- Record `skills_used`, `references_used`, `prompt_sent_hash`, `tokens` per node write.
- **Tests:** a node with skills vs. a node with none both run; consulting multiple skills yields one node write with a `skills_used` list; reference-file hashes appear in the run log.
- **Exit:** the anti-hallucination path (pinned reference data) works end-to-end.

### Phase 5 — Multi-subject & scopes

- Run the graph per subject; `run`-scoped keys (reference data, setup output) shared, `subject`-scoped keys isolated.
- Per-subject dispositions.
- **Exit:** two subjects, one clear / one suspicious, no state bleed.

### Phase 6 — Lifecycle & replay

- Skill folders are the source of truth (author `SKILL.md` + `references/`); no machine-authored skill metadata to bump.
- **Replay:** given a run log + pinned `graph_hash` / `overlay_hash` (and per-write `skills_used` / `references_used` hashes), re-execute and confirm identical dispositions (LLM mocked from `history`).
- **Exit:** a run is reproducible from its hashes; authored prose is never machine-touched.

### Cross-cutting (every phase)

- **Reference-data effective dates:** keep `cra_ei_caps.json`-style files keyed by effective date; engine selects by the relevant date; validator checks coverage. *(Prevents the "old run correct-for-its-time but new run uses stale data" trap.)*
- **Immutable versioning:** never mutate a graph/overlay in place; regeneration = new version. Old runs keep pointing at old hashes.

---

## Summary of what each artifact buys you (mapped to your goals)

| Goal | Mechanism |
|---|---|
| **Auditable** | `history` with per-step provenance (`skills_used`, `references_used`, `inputs`); `*.hash` pinning; `graph_hash` binding; engine-computed dispositions with `contributions` |
| **Less hallucination** | Pinned `references` data (not model memory); `node.reads`-bound context; LLM returns findings, engine decides |
| **Stable** | Node-owned prompt; validator-enforced contracts; two-axis store removes overwrite/staleness ambiguity |
| **Maintainable** | Human/machine seam (regenerate graph freely); one-fact-one-home; skills are plain folders with no registry to keep in sync |
| **Low token** | `reads`-scoped projection; handles for large blobs; nothing loads the whole state |
| **Less human intervention** | Overlay isolates the human edits; `guidance` completes instead of hand-editing nodes; skills are reusable |

---

## Change log (this revision)

1. **Registry artifact removed.** No `registry.json`, no per-skill JSON sidecar. Skills are on-disk folders (`skills/<policy>/<slug>/` = `SKILL.md` + `references/`); the overlay binds slugs directly to folders. The system is now **three artifacts + a skills folder**.
2. **Skill data/prompt contract removed** (`reads`, `writes`, `prompt_template`, `prompt_variables`, `output_shape`). The node owns the data contract (`reads` / `writes`) and the prompt (`node.description` + `overlay.guidance`, with `reads` projected in).
3. **Skills returned to on-demand tool/workflow library.** The node's single executor agent consults bound skills (reading their `SKILL.md`), may run several, consolidates their outputs, then performs one node write.
4. **`disposition_levels` added to the graph.** `on_fail` is validated against the graph's own declared severity vocabulary (`on_fail_declared`) instead of a hardcoded enum.
5. **`state_key.producer` may be a list of candidate producers.** Get-or-compute keeps multiple producers sound under `write_policy: once` (`once_key_producers_match_writers`; `data_available_before_read` requires at least one producer reachable).
6. **Validator rules renamed to descriptive, unnumbered names;** all registry-dependent rules and the stub warning removed.
7. **Run log:** `registry_hash` dropped (a run pins `graph_hash` + `overlay_hash`); per-write provenance records **`skills_used`** (slug + `SKILL.md` hash) instead of a single `skill` / `skill_version`.
