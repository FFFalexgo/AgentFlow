Policy graph Mermaid renderer

This fully local tool reads a project graph.json and writes a standalone SVG and HTML file into this directory. It does not use npm, download packages, or contact a CDN. Mermaid 11.17.0 is vendored under vendor and runs through an Edge, Chrome, or Chromium browser already installed on the machine.

From the repository root, render any current-schema graph.json with:

```powershell
.\docs\manuscript\draw_graph\draw_graph.cmd .\schema\graph.example.json
```

Observe, process, and decision nodes use different shapes. Nodes display only their titles, while IDs remain internal for routing. Decision outcome identifiers label outgoing edges. The renderer rejects missing targets, unreachable nodes, entry nodes with incoming routes, and cycles.

The two output filenames use graph_metadata.graph_id. For the example graph, the outputs are paystub_ei_validation.svg and paystub_ei_validation.html.

Run the focused tests from the repository root with:

```powershell
& '.\.venv\Scripts\python.exe' -B '.\docs\manuscript\draw_graph\test_draw_graph.py'
```
