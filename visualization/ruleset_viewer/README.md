# Rule Relations Viewer

A static, client-only page for inspecting a rule-extraction run: the rules, the conditions and information they use, the relations between them, and the issues found during extraction. Everything runs in the browser; no data is uploaded or sent anywhere.

## Open it

No build step and no server are required. Open `visualization/ruleset_viewer/index.html` directly in a browser.

This page is separate from the AgentFlow app in `visualization/server.py`, which does not serve it.

## Load a ruleset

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

Load it in one of three ways:

1. Drag the run folder onto the drop zone (Chrome and Edge).
2. Click **Choose a folder** and pick the run folder (works in all browsers).
3. Click **Choose files** and select the JSON files (multi-select).

If a required file is missing or contains invalid JSON, an error message names the file. Click **Load another ruleset** in the header to go back to the drop zone.

## Read the graph

- Boxes are **rules** and **information** items. A separately colored "Missing reference" box marks an id that is referenced but not defined. A `!` badge means an issue flags that item.
- Rules carry a modality pill: `must` / `should` / `will` (required), `may` (optional), `not` (prohibited).
- Edges are relations: sequential, conditional, defines, and (marked separately) a relation that closes a cycle or points to a missing endpoint. Conditional edges show their condition text.
- Open the **Legend** (bottom left of the graph) for the exact styling.
- If the data has inconsistencies, a **Validation warnings** banner appears at the top; click it to expand the list (unknown ids, cycles, and similar).

## Navigate

- **Pan:** drag the background. **Zoom:** mouse wheel or trackpad pinch.
- **Fit / + / −:** buttons at the bottom right of the graph.
- **Search** (header): dims graph nodes and table rows that do not match; matching ones stay highlighted. Graph nodes match on id and label; table rows match on their row text.
- **Theme:** the moon/sun button in the header switches dark and light; the choice is remembered.

## Explore details

The right-hand panel has five tabs: **Rules**, **Conditions**, **Information**, **Issues**, **Ontology**.

- Click a table row to highlight the related nodes (and edges, for a condition) in the graph and open its details.
- Click a graph node to select its row and open its details.
- Click a condition label on an edge to jump to that condition.
- Click the same item again, the background, the **×** button, or press `Esc` to clear the selection.
