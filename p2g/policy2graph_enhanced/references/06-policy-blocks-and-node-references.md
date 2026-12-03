# 06 — Policy Block Registration and Node Block References

> Registers the source policy as atomic, hash-locked blocks and ties every graph node to the exact blocks it implements. Register after `prepare` (step 3), author `block_refs` in the plan (step 4), and let `compile --block-registry` validate and emit them (step 5).

Block references go into `graph.json` at compile time, before the overlay's `graph_hash` is computed. Do not label the compiled package afterwards by running `scripts/label_node_blocks.py` on it: that changes the graph hash and makes `overlay.json` stale.

## Part A — Register the policy blocks

### Identity

The registry identity must match the graph, or compile fails:

| Registration plan field | Must equal |
| --- | --- |
| `policy_id` | `metadata.policy_id` in `prepare-context.json` (and `plan_metadata.policy_id`) |
| `source_uri` | `metadata.source_uri` in `prepare-context.json` (`policy.md`), which is also the plan's `policy_sources.<id>.uri` |
| `version` | the version you will put in the plan's `policy_sources.<id>.version`. Use the version the policy states. If it states none, use `metadata.policy_version` (`unversioned`) |

Register the same file you passed to `prepare --policy`. Compile compares the registry's `content_hash` with that file's bytes.

### Registration plan

Write the registration plan **outside** `<output_root>`, for example in a temporary directory. It is a temporary authoring input, not a delivered artifact.

```json
{
  "policy_id": "sample_policy",
  "version": "unversioned",
  "source_uri": "policy.md",
  "status": "ready",
  "review_reasons": [],
  "blocks": [
    {"heading": "4. Dispute Handling", "section_path": ["4. Dispute Handling"], "start_line": 40, "end_line": 43, "classification": "info"},
    {"heading": "1. Retrieve the transaction record", "section_path": ["4. Dispute Handling", "Step 1"], "start_line": 44, "end_line": 45},
    {"heading": "2. Verify the customer's identity", "section_path": ["4. Dispute Handling", "Step 2"], "start_line": 46, "end_line": 46},
    {"heading": "3. Confirm the disputed amount", "section_path": ["4. Dispute Handling", "Step 3"], "start_line": 47, "end_line": 49}
  ]
}
```

That example registers this source:

```markdown
40 ## 4. Dispute Handling
41
42 Complete the following steps in order:
43
44 1. Retrieve the transaction record.
45    - Use the transaction ID from the request.
46 2. Verify the customer's identity.
47 3. Confirm the disputed amount does not exceed the posted amount.
48    - If it does, reject the dispute.
49
```

Line numbers are 1-based and inclusive. Blocks must cover every source line exactly once, in source order, with no gaps or overlaps. Leave `classification` out for task blocks and set it to `"info"` for non-executable content. No other classifications are allowed. Block IDs (`PB-0001`, `PB-0002`, …) are assigned in source order by the script.

### Run

```bash
../.venv/bin/python scripts/register_blocks.py \
  --policy <policy.md> \
  --plan <tmp>/registration-plan.json \
  --output-root <output_root>/artifacts/block-registration
```

This writes `policy.md` (a byte-for-byte copy), `block-registry.json`, and `registration-report.md`. Continue only if the command exits `0` and the report status is `ready`. Compile rejects a registry with any other status.

### Step granularity (one step per block)

A step is the smallest ordered or independently identifiable unit of work. Each of these is a step:

- one item of an ordered (numbered or lettered) procedural list;
- an explicitly labeled step, such as a `Step 3:` paragraph or a `#### Step 3 – …` heading;
- a lowest-level heading section that defines one check, rule, or action and has no steps beneath it;
- a standalone imperative paragraph that is a sibling of other steps.

Split rules:

- Start a block at a step's first line and end it on the line before the next step, sibling heading, or parent-level content. Never merge two steps into one block, even short, adjacent, or dependent ones.
- Keep a step's own heading or label, nested sub-bullets, continuation lines, attribute bullets (requirements, conditions, exceptions, thresholds, examples, failure behavior), and any table or code fence used only by that step inside its block. Do not split below the step level.
- When a heading section lists steps, the heading and its lead-in text form an `info` block, and each step gets its own block.
- For nested steps, use the innermost level that is still an actionable step. Register the parent step's own text, before its first sub-step, as a separate block.
- Content between or after steps that is not a step (notes, rationale, shared definitions) gets its own `info` block, unless it clearly applies only to the step just before it.
- Text under a parent heading and before its first child task is parent-section context. Register it as a separate `info` block with only the parent's `section_path`. Do not attach it to the first child.
- Mark metadata, introductions, scope, definitions, background, references, and section context as `info`.
- Assign blank lines, separators, and empty headings to an adjacent block so line coverage stays continuous.
- `heading` is the step's heading text, or its label plus a short leading phrase copied from the source. `section_path` is the enclosing heading path. When the step is not itself a heading, append the step label (for example `["4. Dispute Handling", "Step 2"]`). `section_path` must tell nested and repeated headings apart.
- Never rewrite, normalize, or summarize source text. Registration blocks are source units, not graph nodes. Do not add task IDs, routing, or memory metadata.

The script checks extraction, hashes, coverage, ordering, and classifications. It does **not** check step granularity, so confirm that before you run it.

### Registration review conditions

Set `status` to `needs_review` with specific `review_reasons` and stop the workflow if any of these hold:

- the policy identity or version is uncertain;
- step boundaries are ambiguous, or content cannot be confidently assigned to a task or `info` block;
- it is ambiguous whether parent-section information applies to its child tasks;
- exact source lines cannot be resolved, or repeated headings cannot be told apart.

## Part B — Author `block_refs` on every node

Every `policy_refs` entry in the authoring plan carries `block_refs`, a list of registry block IDs:

```json
"policy_refs": [
  { "source_id": "policy", "segment_id": "dispute_handling", "block_refs": ["PB-0012", "PB-0014"] }
]
```

Selection rules:

- Read the node's `prompt` and `result_requirement` against the block text. Pick the **smallest defensible set** of blocks that fully governs the node. A shared term or field name is not evidence.
- Justify every block: point to the clause, sentence, or list item in the node's prompt or result requirement that the block supports. If you cannot, drop the block.
- A list is not all-or-nothing. Cite a list-item block (one in-scope product, one out-of-scope condition, one procedural step) only if the node names, paraphrases, or depends on that item. Do not cite its siblings because they share a parent section.
- Each `block_refs` list must contain at least one task (non-`info`) block. Add an ancestor `info` block only when the node's text depends on it, for example a definition or threshold stated in section context.
- When you split a step across several nodes (for example a Decide and its branch Process nodes), each node cites only the block or blocks for its own part. Several nodes may cite the same block.
- Treat the count as a signal, not a target. If a list grows past about five or six blocks, re-justify each entry and move entries that belong to another node's decision.
- Decide each node against the current registry from scratch. Never copy or mechanically expand an earlier or coarser reference set.
- List IDs in registry source order with no duplicates.

Bad: a scope Decide's prompt names eight out-of-scope conditions, but the node also cites the ticket-intake and work-filter procedure blocks from the same section. Good: the node cites the eight condition blocks plus the manual-review override block its prompt depends on, and nothing else.

### Node reference review conditions

Set the plan's `review_status` to `needs_review` and record a warning when any of these hold:

- a node cannot be tied to a task block;
- only `info` blocks apply;
- competing blocks cannot be told apart;
- the governing set is unjustifiably broad.

## Part C — What compile enforces

`compile --block-registry <output_root>/artifacts/block-registration/block-registry.json` reuses the `scripts/label_node_blocks.py` checks and fails, writing nothing to `package/`, when:

- the registry is malformed, is not `ready`, or its `content_hash` does not match the source policy;
- the registry `policy_id`, `source_uri`, or `version` does not match the graph;
- any `policy_refs` entry lacks `block_refs`, or cites unknown, duplicate, out-of-order, or only `info` blocks;
- the plan carries `block_refs` but no `--block-registry` was supplied.

On success, `generation-report.json` records `block_registry.unreferenced_task_blocks`: task blocks that no node cites. Review each one. It must be covered by a node or be deliberately excluded by a source item with a non-`node` disposition. An unexplained entry is a coverage gap.
