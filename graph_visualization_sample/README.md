# Policy workflow graph explorer

A React Flow viewer for policy workflow graphs that follow
`schema/graph.schema.json` (schema version 2.0.0).

## Quick start

Open PowerShell in the repository root and run:

```powershell
cd graph_visualization_sample
npm install
npm run dev -- --host 127.0.0.1 --port 4178
```

Then open:

<http://127.0.0.1:4178>

`npm install` is only required the first time, or after dependencies change.

## Shut down

Return to the PowerShell window running the studio and press:

```text
Ctrl+C
```

Wait until the command prompt returns. The local URL will then stop responding.

The viewer automatically loads `data/paystub/adapted-graph.json`. You can also
open any compatible local JSON file with **Open graph**. The file is read only
in the browser and is not uploaded.

## Behavior

- Lays out the directed graph from entry nodes at the top to terminal nodes at
  the bottom with Dagre.
- Uses React Flow's built-in viewport controls for zoom in, zoom out, and
  fit-view, plus its native wheel zoom and drag pan behavior.
- Combines parallel branch routes between the same two nodes into one visible
  edge while preserving all branch labels.
- Shows the full node contract in the side panel when a node is clicked or
  selected with the keyboard.
- Checks core schema shape, category-specific routing, route targets, policy
  source references, and acyclicity before rendering.
- Warns when valid nodes are unreachable from the declared entry nodes.

This sample performs focused graph-aware validation, not full JSON Schema
validation. Use `schema/graph.schema.json` with the repository's Python
validation tooling when a complete contract check is required.
