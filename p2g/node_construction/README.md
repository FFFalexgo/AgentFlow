# rule2node

A browser app (`frontend/`) plus a small Python backend (`backend/`) for inspecting a rule-extraction run and building node.json from it. Stages 0-5 are one page (`index.html`) with one top bar, one search box and one theme toggle.

**Scope:** from one ruleset the app builds the connected nodes and the relations between them. It stops before building the policy graph. Files written into the ruleset folder:

- `unit_graph.json`: the units, edges and chains, then their features (Stages 1-2).
- `params.json`: the slider values used for scoring and merging (Stage 3 onwards).
- `node.json`: the merged nodes (Stage 5).

## Run it

1. Install the dependencies: `poetry install` in `p2g/` (`boto3`, `langchain-aws`, `langchain-core`, `python-dotenv`).
2. Set up AWS credentials: either `aws sso login` in a terminal, or keys in the repo-root `.env`.
3. (optional) Change the model in `backend/config/aws.toml` — it currently uses `us.anthropic.claude-sonnet-5-5`.
4. Start the backend and open [http://127.0.0.1:8767/](http://127.0.0.1:8767/):

   ```bash
   python p2g/node_construction/backend/server.py   # --port, --host, --aws-config, --model-id, --region, --rulesets-root
   ```

Stages 1-5 need the server (opened from `file://` only stage 0 works); the ruleset is sent to it only when you confirm.

## Stages

| # | Stage | What it does |
|---|---|---|
| 0 | [ruleset](#stage-0-load-a-ruleset) | Load and inspect the rule-extraction run: rules, conditions, information, relations, issues. |
| 1 | [unit graph](#stage-1-unit-graph) | The deterministic unit graph and chains — built right after **Confirm ruleset and build graph**, no LLM involved. |
| 2 | [features](#stage-2-features) | The LLM-extracted per-unit fields, then the 9 difficulty features φ computed from them. |
| 3 | [unit score](#stage-3-unit-score) | Per-unit difficulty/success scoring. |
| 4 | [merge units](#stage-4-merge-units) | The chain partition merged into nodes. |
| 5 | [node.json](#stage-5-nodejson) | The final merged node.json; **Save** writes it back to the folder. |

Stages 1-5 unlock step by step with the button at the top right (always visible), whose label follows how far the ruleset has got:

| Button | What it does |
|---|---|
| **Confirm ruleset and build graph** | Builds the unit graph (no LLM) and unlocks stage 1. |
| **Extract features (LLM)** | Runs the LLM and unlocks stages 2-5. |
| **Recompute** | Repeats both steps back to back; each step shows a progress popup. |

Moving a slider or φ checkbox (stage 3 onwards) sends a debounced recompute (no LLM) that updates stages 3-5.

If the ruleset folder already holds results, none of this is needed: see [Existing results and Save](#existing-results-and-save).

## Stage 0: Load a ruleset

The input is one run folder of JSON files, for example `telecom_main_L1-139_relations/`.

| File | Required |
|---|---|
| `atomic-rules.json` | yes |
| `conditions.json` | yes |
| `information.json` | yes |
| `relations.json` | yes |
| `issues.json` | yes |
| `ontology.json` | yes |
| `run-manifest.json` | no (adds a summary bar in the header) |
| `unit_graph.json` | no (stage 1 + 2 result, format in [Stage 1](#stage-1-unit-graph)) |
| `node.json` | no (stage 5 result) |
| `params.json` | no (slider values written by Save) |

Load it in one of three ways:

1. Drag the run folder onto the drop zone (Chrome and Edge).
2. Click **Choose a folder** and pick the run folder (works in all browsers).
3. Click **Choose files** and select the JSON files (multi-select).

If a required file is missing or contains invalid JSON, an error message names the file. Click **Load another ruleset** in the header to go back to the drop zone.


## Stage 1: Unit graph

Turns the rule graph into the **unit graph** and its **chains**. Deterministic, no LLM; runs right after **Confirm ruleset and build graph** (`backend/construction/graph_builder.py`). Output: `unit_graph.json`.

A **unit** is either a **Rule unit** (one rule, id = `rule_id`) or a **Decide unit** (one condition expression; purple in the graph). Information never becomes a unit; it is attached to the rules it points to.

What the step assumes about the ruleset (otherwise the ruleset is rejected, see [Validation](#validation-errors-block-the-compute)):

- Only a Decide fans out; every other rule has one successor and every rule one predecessor.
- A `conditional` relation starts at the rule **after which the decision is made** (not necessarily the rule that produces the tested value) and ends at the first rule of a branch. `branch` is usually `yes` / `no`.
- Every condition has two or more branches. If the policy states nothing for one side, the ruleset has an inferred `R_L…_inf` rule with `action.do = "do nothing"` there.
- A condition is a `condition_id` or a nested `{any}` / `{all}` / `{not}` expression over condition ids.

Steps:

1. **Unconnected rules**: rules with no condition and no relation are excluded. They are global, so they are not units and never end up in a node; they go to `graph_guidance` in `overlay.json`.
2. **Decide units**: each distinct `via_condition` expression becomes one Decide. Its id is the `condition_id` of an atomic condition, or the leaf ids joined by `+`, deduplicated in order of first appearance (`C_0042_01+C_0042_02`). Two different expressions with the same id are an error.
3. **Edges**: `sequential` relations are kept. A `conditional` relation `src → dst via C, branch b` becomes `src → Decide(C)` and `Decide(C) → dst [b]`; relations with the same `src` and expression share one Decide.
4. **Maximal chains**: an edge `u → v` is contracted when `u` has one successor and `v` one predecessor. A Decide has several branches, so a chain ends at a Decide and each branch starts a new chain. Chains are ordered by (source line, id) of their first unit.
5. **Groups**: weakly connected components of the unit graph; groups are never linked to each other and are built independently. They are ordered by their smallest source line, where the line of a Decide is the smallest line among its leaf conditions (the `C_{line}_{seq}` in the id).

Structure errors (a non-Decide unit with several successors, a unit with several predecessors, a Decide id collision) are listed in the side panel.

The result is a `unit_graph.json` that only has the structure. A Decide already has `category: "decide"`; a Rule's `category` is `null` until [Stage 2: Features](#stage-2-features) decides it as `observe` or `process`, and the other unit fields also arrive there:

```json
{
  "schema_version": "1.1",
  "units": [
    {"id": "R_L0106_01", "category": null},
    {"id": "R_L0107_01", "category": null},
    {"id": "C_0105_01", "category": "decide"}
  ],
  "edges": [
    {"from": "R_L0106_01", "to": "C_0105_01"},
    {"from": "C_0105_01", "to": "R_L0107_01", "branch": "yes"}
  ],
  "chains": [["R_L0105_01", "R_L0106_01", "C_0105_01"], ["R_L0107_01"]]
}
```

`branch` appears only on edges out of a Decide. The graph-only preview the app shows right after **Confirm ruleset and build graph** (before the LLM has run) is this structure with placeholder values for the Stage 2 fields and `features_extracted: false`; stages 2-5 stay locked until **Extract features (LLM)** has run.

## Stage 2: Features

Adds the facts that cannot be read off the ruleset to every unit (2.1, LLM), then derives the 9 difficulty features φ from them (2.2, deterministic). Both are written into the units of the same `unit_graph.json`.

### 2.1 Unit fields

Every field below is extracted by the LLM except the skeleton of a Decide's `expr`, which comes from the ruleset (column **Source**).

The LLM is called once per connected group (`backend/llm/features.py`), plus one repair call if the answer fails validation. The prompt contains the rule text, `modality`, original policy line and linked information of each rule, and the condition texts of each Decide. Missing or invalid answers fall back to `category = "process"`, `llm_required = true`, `speak_to_user = false`, `tools = []` and `memory_fields = []`; the operands of a Decide fall back to `subject = {origin: "memory", ref: ""}` and `value = {origin: "constant", ref: ""}`.

| Field | On | Type | Source | Meaning |
|---|---|---|---|---|
| `category` | Rule | `string` (`"observe"` / `"process"`) | LLM | `observe`: acquires facts or evidence (reads a document, system or tool, asks the user). `process`: transforms, calculates, changes external state through a tool, tells the user a result, or records a pass/fail finding. A rule that both reads and transforms is `process`. |
| `tools` | Rule | `list[string]` | LLM | Names of the tools the rule calls; empty if none. |
| `speak_to_user` | Rule | `boolean` | LLM | The rule sends a message to the user. |
| `llm_required` | both | `boolean` | LLM | The unit needs natural-language understanding, judging free text, phrasing a message or reasoning about tool arguments. False for a comparison, reading a field from memory, a tool call whose arguments come straight from memory or constants, or a fixed message. |
| `memory_fields` | both | `list[object]` | LLM | Runtime values this unit produces that later units need (a Decide may write memory too). Item: `name`, `type` (`dict` / `list` / `str` / `int` / `float` / `bool`), `definition`, `scope`, `scope_kind` (`Execution` / `Document` / `Subject`), `consumers` (ids of the units that read it). Kept only if it is a discrete named value, is read by another unit and is not a case input or document handle; items without consumers are dropped. |
| `expr` | Decide | `object` | ruleset skeleton, LLM operands | The condition as a tree. The skeleton comes from `via_condition` (stage 1): inner nodes `{type: any / all / not, children}`, leaves `{condition_id, subject, value}` (the operator is read from `conditions.json`). The LLM only fills in `subject` and `value`, each `{origin, ref}`: `memory` (`ref` = a `memory_fields` name of an upstream unit), `env` (a free-text environment value such as `current date`) or `constant` (the literal). A subject is never a constant. An operand is never an expression: a sum or `a + b` is extracted as its own rule first. |

Checked after extraction (the app reports what it cannot fix): every `memory` operand must be a `memory_fields` name of an ancestor unit whose `consumers` list the Decide, and every Decide in `consumers` must have such an operand; `not` has exactly one child. Mechanical problems (unknown or duplicate consumers, missing back-references, items left without consumers) are repaired automatically; the rest goes back to the model once.

Derived from these fields and not stored: `tool_count` (`len(tools)`), `update_memory` (`len(memory_fields) > 0`), `memory_sources` (the units whose `memory_fields` the `memory` operands point to), `condition_count` (leaves in `expr`), `memory_operand_count` / `env_operand_count` (operands per `origin`), `nesting_depth` (levels of `any` / `all` / `not`; a single leaf is 0) and the number of branches.

### 2.2 φ vector

For every unit the 9 features below are computed from the fields above, `conditions.json` and `relations.json` and written as raw values (flags 0/1, counts as integers) into the unit's `features` object; normalization by the ruleset maximum happens in [Stage 3](#stage-3-unit-score). A feature that does not apply to the unit kind (Rule: 1-2 and 8-9, Decide: 1-7) is 0.

| # | Feature | How to get it | Why it matters |
|---|---|---|---|
| 1 | `llm_required` (boolean) | unit field `llm_required` | A unit that needs an LLM is less reliable than one a script can do. It also decides which units can sit in a node's hooks ([4.1](#41-hooks-and-llm-span)). |
| 2 | `update_memory` (boolean) | `len(memory_fields) > 0` | Writing memory makes the unit harder (the value must be recorded correctly) and puts the downstream units that read it at risk. |
| 3 | `env_operand_count` (integer) | operands in `expr` with `origin = env` | An environment value (date, time, ...) must be fetched before comparing. |
| 4 | `memory_operand_count` (integer) | operands in `expr` with `origin = memory` | The check depends on the output of earlier steps. |
| 5 | `condition_count` (integer) | leaves (single comparisons) in `expr` | More comparisons to evaluate make the decision harder. |
| 6 | `branches` (integer) | `conditional` relations with the same `via_condition` | More branches make the decision harder. |
| 7 | `nesting_depth` (integer) | nesting levels of `any` / `all` / `not` in `expr` (single leaf 0; `(a AND b) OR c` is 2) | Deeper nesting is harder to judge than a flat list of comparisons. |
| 8 | `speak_to_user` (boolean) | unit field `speak_to_user` | It involves wording and interaction. |
| 9 | `tool_count` (integer) | `len(tools)` | The agent must pick tools and fill in their arguments; more choices make a wrong pick more likely. |

`features` is derived data: edit the unit fields instead, never `features`. If it disagrees with the fields (for example after a manual edit), the app reports a warning, uses the recomputed values and rewrites them on **Save**; see [Existing results and Save](#existing-results-and-save) for how a saved file is validated on load.

### Result

After stage 2 the same `unit_graph.json` has every unit filled in (`features_extracted` is `true`, `generator` records the model that ran 2.1):

```json
{
  "schema_version": "1.1",
  "generator": {"model": "us.anthropic.claude-sonnet-5-5", "prompt_version": "2"},
  "units": [
    {"id": "R_L0107_01", "category": "process", "memory_fields": [], "llm_required": false,
     "tools": ["send_payment_request"], "speak_to_user": false,
     "features": {"llm_required": 0, "update_memory": 0, "env_operand_count": 0, "memory_operand_count": 0, "condition_count": 0,
                  "branches": 0, "nesting_depth": 0, "speak_to_user": 0, "tool_count": 1}},
    {"id": "C_0105_01", "category": "decide", "memory_fields": [], "llm_required": false,
     "expr": {"condition_id": "C_0105_01", "subject": {"origin": "memory", "ref": "bill_status"}, "value": {"origin": "constant", "ref": "Overdue"}},
     "features": {"llm_required": 0, "update_memory": 0, "env_operand_count": 0, "memory_operand_count": 1, "condition_count": 1,
                  "branches": 2, "nesting_depth": 0, "speak_to_user": 0, "tool_count": 0}}
  ],
  "edges": [
    {"from": "R_L0106_01", "to": "C_0105_01"},
    {"from": "C_0105_01", "to": "R_L0107_01", "branch": "yes"}
  ],
  "chains": [["R_L0105_01", "R_L0106_01", "C_0105_01"], ["R_L0107_01"]],
  "features_extracted": true
}
```

## Stage 3: Unit score

Scores every unit in two steps; the tab shows both when you click a unit.

- Only `a_M`, `c` and `k` apply here; `τ`, `λ` and `μ` belong to [Stage 4](#stage-4-merge-units).
- The defaults are uncalibrated, subjective settings.

### 3.1 Unit difficulty

```text
b_r = w · φ̃(r) = Σᵢ wᵢ · φ̃ᵢ(r)
```

- `φ̃` is the **normalized** φ vector from [2.2](#22-φ-vector), so every `φ̃ᵢ` lies in [0, 1].
- Count features are divided by their maximum over the ruleset (0 if the maximum is 0): Decide counts over the Decide units, `tool_count` over the Rule units.
- The 0/1 flags stay as they are.

| Symbol | Meaning | Default | Note |
|---|---|---|---|
| `w` | Weight of each of the 9 features in the difficulty score. Fixed in `scoring.py`: not a slider and not in `params.json`. | equal, `1/9` each | Every feature contributes equally. Could be fitted from benchmark outcomes (together with `c` and `k`). |

In the unit details you can tick `llm_required`, `update_memory` and `speak_to_user`; `b_r`, `p` and the later stages are recomputed, and reset restores the extracted values.

### 3.2 Unit node success probability p

The probability that the LLM gets the unit right when it is a **node on its own**:

```text
p    = σ(a_M − c · b_r − g(L))
g(L) = k · (u · L)
```

- `σ` is the sigmoid.
- A unit with `llm_required = false` is run as a script, so `p = 1`.
- `L` is the load of the node, defined below.

#### Load L

`L` measures the **load** a node puts on the LLM: the more it has to read and do in one prompt, the more likely it is to fail. It enters `p` as a penalty `g(L)` (the size penalty `k · (u · L)`), next to the difficulty penalty `c · b_r` of the unit itself; unlike `φ`, which describes one unit, `L` describes the whole node.

`L` has 5 dimensions, computed for the **LLM span** of a node: the node without its leading and trailing units that need no LLM (those run as scripts). Each dimension is divided by the value for the whole ruleset (0 if that value is 0), so it lies in [0, 1]. For `char_count` the whole ruleset is rendered with the same function, so the total is over every unit.

| # | Load | How to get it | Note |
|---|---|---|---|
| 1 | `char_count` | Render the LLM span into a prompt with a deterministic function (fixed frame, rule texts, Decide condition, branch descriptions, information deduplicated within the node) and count characters. | A longer prompt is harder to follow and costs more tokens. Information shared by merged rules is counted once, so merging can shorten the prompt. |
| 2 | `unit_count` | Number of units in the LLM span. | More steps make a joint error more likely. |
| 3 | `code_units_in_prompt` | Number of units in the LLM span with `llm_required = false` (sandwiched between units that need the LLM). | A step a script could do now has to be done by the LLM, inside the prompt. |
| 4 | `update_memory_units` | Number of units in the LLM span with `update_memory = 1`. | Several memory writes in one prompt are easier to order or fill in wrongly. |
| 5 | `internal_dependencies` | Number of `memory` operands of Decides in the LLM span whose producing unit is also in the LLM span (one per operand). | The intermediate result must be passed inside the prompt; `memory_operand_count` cannot tell whether the upstream step is in the same node. |

For a single unit that needs the LLM, `L` reduces to its own characters, one unit and (if it writes memory) one memory write, each over the ruleset total; `code_units_in_prompt` and `internal_dependencies` are 0.

#### Parameters

| Symbol | Meaning | Default | `params.json` key | Note |
|---|---|---|---|---|
| `a_M` | Base LLM reliability: the logit of `p` for a unit with zero difficulty and zero load. Higher = the model is trusted more by default. | `5.0` | `a_M` | `σ(5) ≈ 0.993`: a zero-difficulty, zero-load unit is almost always right. Merging n such units gives `0.993ⁿ`, which stays above `τ` = 0.8 up to 33 units. A small `a_M` makes `p` low even for easy units, so few units can be merged; a large `a_M` makes `p` almost 1 for every unit, so difficulty and load barely matter. See the table below. |
| `c` | Penalty for unit difficulty `b_r`. Higher = hard units are punished harder; 0 = difficulty ignored. | `4.0` | `difficulty_scale` | `c = 0`: no difficulty penalty, `p` stays 0.99 for every unit. With `c = 4` the hardest possible Decide (`b_r` = 7/9) drops to 0.87 and the hardest Rule (`b_r` = 4/9) to 0.96. With `c = 10` they drop to 0.06 and 0.64, so a hard Decide could hardly be merged with anything (two of them give 0.003, far below `τ`). |
| `u` | Weight of each of the 5 load dimensions in `g`. Fixed in `scoring.py`, not a slider. | equal, `1/5` each | none | Every dimension contributes equally. Could be fitted from benchmark outcomes (together with `c` and `k`). |
| `k` | Penalty for node size (load `L`), linear in `L`: `g(L) = k · (u · L)`. Higher = bigger nodes are punished harder; 0 = size ignored. | `5.0` | `load_degradation.k` | Set equal to `a_M`: a node with 100% load loses all of `a_M`, so `p` = 0.5 even at zero difficulty. See the table below. |

Effect of `a_M` (zero load, `τ` = 0.8, other parameters at their defaults):

| `a_M` | `p` of a zero-difficulty unit | Most zero-difficulty units that can be merged | `p` of the hardest Decide (`c` = 4) |
|---|---|---|---|
| 2 | 0.88 | 1 (two give 0.78 < `τ`) | 0.25 |
| 3 | 0.95 | 4 | 0.47 |
| 5 (default) | 0.993 | 33 | 0.87 |
| 8 | 0.9997 | 665 | 0.993 |

Effect of `k` (`a_M` = 5, zero difficulty): `p` of a node whose load is 10% / 50% / 100% of the whole ruleset on every dimension.

| `k` | `p` of a node with 10% load | `p` of a node with 50% load | `p` of a node with 100% load |
|---|---|---|---|
| 0 | 0.993 | 0.993 | 0.993 |
| 2.5 | 0.991 | 0.977 | 0.924 |
| 5 (default) | 0.989 | 0.924 | 0.5 |
| 10 | 0.982 | 0.5 | 0.007 |

## Stage 4: Merge units

Merges the units of each chain into nodes, starting from "one node per unit" (always valid, the most accurate and the slowest partition).

- Each chain is merged on its own; a node is a contiguous run of units and never crosses a chain boundary.
- The new parameters are `τ`, `λ` and `μ`; `a_M`, `c` and `k` from [Stage 3](#stage-3-unit-score) still apply.

### 4.1 Hooks and LLM span

A node runs a pre hook, then the LLM, then a post hook.

- The **hooks** are the leading and trailing units of the node with `llm_required = false`. A script runs them, so `p = 1` and they are not in the prompt. A post hook can update memory directly, and a Decide in it gives its branch directly.
- The units between the hooks are the **LLM span**. A `llm_required = false` unit sandwiched inside it cannot move out and is done by the LLM.
- If every unit of the node has `llm_required = false`, the node is `no_llm`: `p = 1` and there is no prompt. Any other node is a `deepagent` node. This is the node's `agent_type` in [node.json](#52-nodejson).
- Only the LLM span is rendered into the prompt and counted in `L` (see [3.2](#32-unit-node-success-probability-p)).

```text
P_node = ∏ p_r    over the units r of the LLM span
```

Each `p_r` is the formula of 3.2, with `L` taken from the whole node.

### 4.2 Merge rules

- A rule that calls a tool (`tool_count > 0`) and a Decide must be the **last** unit of its node. The branches of a Decide start new chains, so nothing can be merged after it.
- A node with 2 or more units must satisfy `P_node ≥ τ`.
- A single unit is never checked against `τ`; if its `P_node` is below `τ` the graph and the node table only flag it for review.

### 4.3 Cost and dp

```text
cost(node) = −log P_node + λ + μ · ρ
ρ          = info_chars / info_total
```

The dp minimizes the sum of `cost` over all nodes of a chain, among the partitions that satisfy the rules in 4.2. A partition always exists (every unit alone), and the dp is exact because the cost is a sum over nodes.

**Information (`ρ`).** Information is attached to Rule units only, and every node that renders a rule carries its own copy. The same information in several nodes costs tokens and clutters each prompt.

- `info_chars`: characters of the information of the rules in the node's LLM span, deduplicated within the node (hooks do not count; a `no_llm` node is 0).
- `info_total`: characters of all information, each piece counted once.
- It differs from `char_count` in `L`: `char_count` lowers the `p` of one node, `ρ` is the token and clutter cost across the graph.
- Information stays out of `φ` and `b_r`, because whether it is rendered depends on how units are merged.
- Repetition across chains cannot be merged away, so it is only reported.

### Parameters

| Symbol | Meaning | Default | `params.json` key | Note |
|---|---|---|---|---|
| `τ` | Minimum success probability `P_node` for a node of 2 or more units. Higher = fewer and smaller nodes. | `0.8` | `tau` | Each merged node is predicted to succeed at least 80% of the time. |
| `λ` | Fixed cost of one more node, in `−log P` units. Higher = fewer, bigger nodes; lower = more, smaller nodes. | `0.1` | `lambda` | One extra node costs about as much as a 10% drop in `P_node` (`−log 0.9 ≈ 0.105`). |
| `μ` | Penalty for repeated information, in `−log P` units. Higher = information-heavy nodes are split smaller; 0 = duplication ignored. | `0.3` | `mu` | Carrying all information once more in another node costs about as much as a 26% drop in `P_node` (`−log 0.74 ≈ 0.3`). Only the share `ρ` is paid: a node with a quarter of the information costs about 0.075. |

### What the tab shows

Click a node in the graph or the table to see:

- `L`: the raw value and the value divided by the whole ruleset for each of the 5 dimensions, and `g(L)`.
- The information characters of the node and their share of all information.
- The split into pre hook, LLM span and post hook.
- The `p` of each unit and `P_node`.
- The prompt rendered for the LLM span.

## Stage 5: node.json

Checks that the merge result is still a valid partition, then writes `node.json`.

### 5.1 Validation

- Every unit is in exactly one node.
- Adjacent units inside a node are connected by a chain edge.
- A unit that is not the head of its node has in-degree 1; a unit that is not the tail has out-degree 1.
- An edge between two nodes goes from the tail of one to the head of the other.
- The node graph has no cycle.

The **Validation** chip in the header shows `passed` or `failed n`; the panel above the node table lists the violations.

### 5.2 node.json

Excerpt from `data/telecom_main_L1-139_relations/node.json`:

```json
{
  "schema_version": "1.0",
  "nodes": [
    {
      "node_id": "N_05",
      "category": "decide",
      "agent_type": "no_llm",
      "rule_ids": ["R_L0105_01", "R_L0106_01"],
      "decide": "C_0105_01",
      "p_node": 1.0,
      "next": ["N_06", "N_07"]
    },
    {
      "node_id": "N_06",
      "category": "process",
      "agent_type": "no_llm",
      "rule_ids": ["R_L0107_01"],
      "decide": null,
      "p_node": 1.0,
      "next": ["N_08"]
    }
  ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `node_id` | `string` | `N_` plus a zero-padded number, global across groups. Groups are ordered as in [Stage 1](#stage-1-unit-graph); within a group the nodes are numbered in topological order. |
| `category` | `string` (`"decide"` / `"process"` / `"observe"`) | `decide` if the node holds a Decide; otherwise `process` if any of its rules is `process`; otherwise `observe`. Derived from the unit categories; it does not affect merging or `P_node`. |
| `agent_type` | `string` (`"no_llm"` / `"deepagent"`) | `no_llm` if every unit of the node has `llm_required = false` (a script runs it: `p_node = 1`, no prompt); otherwise `deepagent`. Hooks do not change it. |
| `rule_ids` | `list[string]` | The rules of the node, head → tail. Never includes a Decide; a node that holds only a Decide has `[]`. |
| `decide` | `string` or `null` | The Decide id of the node, or `null`. A Decide is always the last unit of its node. |
| `p_node` | `number` | `P_node` rounded to 4 decimals (1 for a `no_llm` node). |
| `next` | `list[string]` | Successors in the same group. A non-decide node has at most one; a decide node lists the first node of each of its branches (a `no` branch with nothing to do points to a "do nothing" rule node). `[]` = terminal node. There is no `next` between groups. |

**Save** writes `node.json` back to the ruleset folder; see [Existing results and Save](#existing-results-and-save) for how a saved file is reused.


## Validation (errors block the compute)

Every loaded ruleset is checked by `core/validate.js` for the instant markers, and again by the backend (`backend/ruleset/validate.py`, the authority), which answers 422 with the same findings. Problems that would crash stages 1-5 or silently compute a wrong result are **errors**:

- `rules` empty or not a list; a rule or condition without an id; a duplicate id (including a rule/information id clash).
- A rule `condition` or a relation `via_condition` that names an unknown condition, is empty (`any` / `all`), or is malformed.
- A relation without `type`, `from` or `to`, with an unknown type, or whose sequential/conditional endpoint is not an existing rule; a conditional relation without `via_condition`.
- A cycle in the rule flow (including a self loop); a rule with more than one successor (outside a Decide) or more than one predecessor.

With errors, the top bar shows a red **⛔ n issues** chip (click it to jump to the list), the banner turns red, the faulty rules and edges get a red outline, and the Issues tab starts with `V001…` rows (click one to highlight the items). The top-right button is disabled and a `unit_graph.json` / `node.json` in the folder is not opened; there is no override. Fix the files and load the ruleset again. Warnings (rule without modality, information link to an unknown rule or target, unknown id in `issues.json`) never block.

The bundled `data/demo_invalid_condition/` deliberately references an unknown condition id (`C_0001_99`), so it shows these markers and cannot be confirmed. `data/demo_nested_condition/` is a valid example with deeply nested conditions. Both are used by `backend/tests/ruleset/test_validate.py`.


## Existing results and Save

When the folder contains `unit_graph.json` and/or `node.json`, the backend validates them against the ruleset right after loading (no LLM) and the confirm step is skipped:

| Folder holds | Result |
|---|---|
| nothing extra | normal flow: **Confirm ruleset and build graph**, then **Extract features (LLM)** |
| a valid `unit_graph.json` | stages 1-5 open at once; `features` and stages 3-5 are recomputed |
| plus a valid `node.json` | its partition is reused as-is |
| `node.json` only, or an invalid `unit_graph.json` | ignored; normal flow stays, findings shown under the **⚠ n** badge |

A `unit_graph.json` is valid when its units/edges/chains match what stage 1 builds from the ruleset and every unit has its stage 2 fields; softer mismatches (stale `features`, `p_node`, node ids) are recomputed and shown as warnings instead. **Recompute** always reruns the LLM and replaces what was loaded.

On stage 5, **Save** writes `unit_graph.json` (with the page's edits and fresh `features`), `node.json` and `params.json` back to the folder, keeping the previous files as `.bak`. It needs a folder loaded from disk (drag or **Choose a folder**) that lives under the backend's `--rulesets-root`.

## Layout

Organised by responsibility:

```
README.md                   this file
data/                        example ruleset folders
backend/                    server.py (thin entry point), config/aws.toml, tests/
  construction/             graph_builder.py, unit_graph_file.py, scoring.py, nodes.py, run.py   -- pure computation (stages 1-5)
  ruleset/                  validate.py, folder.py, resume.py, save.py             -- operates on one ruleset folder
  llm/                      features.py, jobs.py, bedrock.py, aws_settings.py, aws_errors.py
  api/                      app.py, handler.py                                     -- HTTP layer
frontend/
  index.html         the page: top bar, #stage-ruleset, #stage-construction, loading overlay
  app/               app.js (stage tabs, confirm flow, loading, search routing, theme), app.css, theme-init.js
  ruleset/           stage 0: ruleset.js (page logic), data-loader.js, graph-model.js, render.js, ruleset.css
  construction/      stages 1-5: construction.js (page logic), stages.js (stage table), draw.js (SVG primitives),
                     graph.js (graph pane), panels.js (side panel), layout.js, construction.css
  core/              no DOM: api.js (backend client: compute, features job, save; debounce, latest-wins),
                     format.js (display helpers), validate.js (stage-0 markers and confirm gating)
```

All scripts are classic (non-module) files loaded in the order listed in `index.html`. Each stage's CSS is scoped under its section (`#stage-ruleset`, `#stage-construction`), and the construction ids that would collide with stage 0 (`cn-app-main`, `cn-graph-pane`, `cn-graph-svg`, `cn-zoom-*`, `cn-detail-*`, `cn-tab-panels`) carry a `cn-` prefix, so the two stages can share one document. The stages talk to `app/app.js` directly: stage 0 fires `ruleset:loaded` / `ruleset:cleared` on `document`, and the app calls `Construction.init` / `setStage` / `setQuery` and `NCViewer.ruleset.search`. There is no scoring or merge code in the page: `core/api.js` is its only way to get results.
