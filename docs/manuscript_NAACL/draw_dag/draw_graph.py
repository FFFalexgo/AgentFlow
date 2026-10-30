"""Render a policy graph as standalone Mermaid SVG and HTML files."""

import argparse
from collections import deque
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any


TOOL_DIRECTORY = Path(__file__).resolve().parent
MERMAID_SCRIPT = TOOL_DIRECTORY / "vendor" / "mermaid-11.17.0.min.js"
CATEGORIES = {"observe", "process", "decide"}
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")
Route = tuple[str, str | None, str | None]
PAYSTUB_NODE_TITLES = {
    "current_total_deductions_calc": "Calculation action",
    "current_total_deductions_skip": "Bypass action, verification and audit",
    "ytd_total_deductions_calc": "Calculation action",
    "ytd_total_deductions_skip": "Bypass action, verification and audit",
    "ytd_net_pay_calc": "Calculation action",
    "ytd_net_pay_skip": "Bypass action, verification and audit",
}


def _invalid_graph(message: str) -> None:
    raise ValueError(f"Invalid graph.json: {message}")


def _routes_for(
    node_id: str,
    node: dict[str, Any],
) -> list[tuple[str | None, str | None]]:
    if node["category"] != "decide":
        targets = node.get("next")
        if not isinstance(targets, list):
            _invalid_graph(f"node {node_id} must have a next array")
        return [(target, None) for target in targets]

    branches = node.get("branches")
    if not isinstance(branches, dict) or not branches:
        _invalid_graph(f"decision node {node_id} must have branches")

    routes: list[tuple[str | None, str | None]] = []
    for branch_id, branch in branches.items():
        if not isinstance(branch_id, str) or not IDENTIFIER.fullmatch(
            branch_id
        ):
            _invalid_graph(
                f"decision node {node_id} has invalid branch id {branch_id}"
            )
        if not isinstance(branch, dict) or not isinstance(
            branch.get("next"), list
        ):
            _invalid_graph(
                f"branch {node_id}.{branch_id} must have a next array"
            )
        label = branch_id.replace("_", " ")
        targets = branch["next"]
        routes.extend((target, label) for target in targets)
        if not targets:
            routes.append((None, label))
    return routes


def validate_graph(graph: dict[str, Any]) -> list[Route]:
    """Validate the graph topology and return its normalized routes."""

    if not isinstance(graph, dict):
        _invalid_graph("the root value must be an object")
    metadata = graph.get("graph_metadata")
    if not isinstance(metadata, dict):
        _invalid_graph("graph_metadata must be an object")
    graph_id = metadata.get("graph_id")
    if not isinstance(graph_id, str) or not IDENTIFIER.fullmatch(graph_id):
        _invalid_graph("graph_metadata.graph_id is missing or invalid")
    for field in ("graph_version", "schema_version"):
        if not isinstance(metadata.get(field), str):
            _invalid_graph(f"graph_metadata.{field} is missing or invalid")

    nodes = graph.get("nodes")
    entries = graph.get("entry_nodes")
    if not isinstance(nodes, dict) or not nodes:
        _invalid_graph("nodes must be a non-empty object")
    if not isinstance(entries, list) or not entries:
        _invalid_graph("entry_nodes must be a non-empty array")
    if any(
        not isinstance(entry, str) or not IDENTIFIER.fullmatch(entry)
        for entry in entries
    ):
        _invalid_graph("entry_nodes contains an invalid node id")
    if len(entries) != len(set(entries)):
        _invalid_graph("entry_nodes must be unique")

    node_ids = list(nodes)
    adjacency: dict[str, list[str]] = {
        node_id: [] for node_id in node_ids
    }
    routes: list[Route] = []
    for node_id, node in nodes.items():
        if not isinstance(node_id, str) or not IDENTIFIER.fullmatch(node_id):
            _invalid_graph(f"invalid node id {node_id}")
        if not isinstance(node, dict):
            _invalid_graph(f"node {node_id} must be an object")
        if not isinstance(node.get("title"), str) or not node["title"]:
            _invalid_graph(f"node {node_id} must have a title")
        if node.get("category") not in CATEGORIES:
            _invalid_graph(
                f"node {node_id} has invalid category {node.get('category')}"
            )

        for target, label in _routes_for(node_id, node):
            if target is not None and (
                not isinstance(target, str)
                or not IDENTIFIER.fullmatch(target)
            ):
                _invalid_graph(f"node {node_id} has invalid target {target}")
            if target is not None and target not in nodes:
                _invalid_graph(
                    f"node {node_id} targets missing node {target}"
                )
            if target is not None:
                adjacency[node_id].append(target)
            routes.append((node_id, target, label))

    for entry in entries:
        if entry not in nodes:
            _invalid_graph(f"entry node {entry} does not exist")

    reachable: set[str] = set()
    pending = list(entries)
    while pending:
        node_id = pending.pop()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        pending.extend(adjacency[node_id])
    unreachable = [
        node_id for node_id in node_ids if node_id not in reachable
    ]
    if unreachable:
        _invalid_graph(f"unreachable nodes: {', '.join(unreachable)}")

    indegree = {node_id: 0 for node_id in node_ids}
    for targets in adjacency.values():
        for target in set(targets):
            indegree[target] += 1
    for entry in entries:
        if indegree[entry] > 0:
            _invalid_graph(f"entry node {entry} has an incoming route")

    ready = deque(
        node_id for node_id, degree in indegree.items() if degree == 0
    )
    visited = 0
    while ready:
        node_id = ready.popleft()
        visited += 1
        for target in set(adjacency[node_id]):
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    if visited != len(node_ids):
        _invalid_graph("the graph contains a cycle")
    return routes


def _escape_mermaid(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "¦")
    )


def _node_definition(node_id: str, node: dict[str, Any]) -> str:
    label = _escape_mermaid(node["title"])
    if node["category"] == "observe":
        return f'  {node_id}(["{label}"])'
    if node["category"] == "decide":
        return f'  {node_id}{{"{label}"}}'
    return f'  {node_id}["{label}"]'


def build_mermaid(graph: dict[str, Any]) -> str:
    """Build Mermaid with publication titles for the six Paystub actions."""

    routes = validate_graph(graph)
    lines = ["flowchart TD"]
    used_ids = set(graph["nodes"])

    for node_id, node in graph["nodes"].items():
        if (
            graph["graph_metadata"]["graph_id"] == "paystub_standard"
            and node_id in PAYSTUB_NODE_TITLES
        ):
            node = {**node, "title": PAYSTUB_NODE_TITLES[node_id]}
        lines.append(_node_definition(node_id, node))
        lines.append(f"  class {node_id} {node['category']}")

    terminal_number = 0
    for source, target, label in routes:
        edge_label = f"|{_escape_mermaid(label)}|" if label else ""
        if target is None:
            while True:
                terminal_number += 1
                terminal_id = f"generated_terminal_{terminal_number}"
                if terminal_id not in used_ids:
                    used_ids.add(terminal_id)
                    break
            lines.append(f'  {terminal_id}(["End"])')
            lines.append(f"  class {terminal_id} terminal")
            lines.append(f"  {source} -->{edge_label} {terminal_id}")
        else:
            lines.append(f"  {source} -->{edge_label} {target}")

    for entry in graph["entry_nodes"]:
        lines.append(f"  class {entry} entry")
    lines.extend(
        [
            "  classDef observe fill:aliceblue,stroke:steelblue,color:midnightblue",
            "  classDef process fill:whitesmoke,stroke:slategray,color:midnightblue",
            "  classDef decide fill:cornsilk,stroke:darkgoldenrod,color:midnightblue",
            "  classDef terminal fill:white,stroke:gray,color:dimgray,stroke-dasharray:4 3",
            "  classDef entry stroke-width:4px",
        ]
    )
    return "\n".join(lines) + "\n"


def _find_browser() -> Path:
    commands = (
        "msedge",
        "chrome",
        "google-chrome",
        "chromium",
        "chromium-browser",
    )
    for command in commands:
        executable = shutil.which(command)
        if executable:
            return Path(executable)

    candidates: list[Path] = []
    locations = (
        ("PROGRAMFILES(X86)", "Microsoft/Edge/Application/msedge.exe"),
        ("PROGRAMFILES", "Microsoft/Edge/Application/msedge.exe"),
        ("LOCALAPPDATA", "Microsoft/Edge/Application/msedge.exe"),
        ("PROGRAMFILES", "Google/Chrome/Application/chrome.exe"),
        ("PROGRAMFILES(X86)", "Google/Chrome/Application/chrome.exe"),
        ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
    )
    for environment_name, relative_path in locations:
        root = os.environ.get(environment_name)
        if root:
            candidates.append(Path(root) / relative_path)
    candidates.extend(
        [
            Path(
                "/Applications/Microsoft Edge.app/Contents/MacOS/"
                "Microsoft Edge"
            ),
            Path(
                "/Applications/Google Chrome.app/Contents/MacOS/"
                "Google Chrome"
            ),
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError(
        "No local Edge, Chrome, or Chromium executable was found"
    )


def _renderer_html(mermaid_source: str) -> str:
    script_uri = html.escape(MERMAID_SCRIPT.as_uri(), quote=True)
    escaped_source = html.escape(mermaid_source)
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Local Mermaid renderer</title></head>
<body>
  <pre id="source" hidden>{escaped_source}</pre>
  <div id="diagram"></div>
  <script src="{script_uri}"></script>
  <script>
    const source = document.getElementById("source").textContent;
    mermaid.initialize({{
      startOnLoad: false,
      securityLevel: "strict",
      theme: "neutral",
      flowchart: {{ curve: "basis", htmlLabels: false }}
    }});
    mermaid.render("policy-dag", source).then((result) => {{
      document.getElementById("diagram").innerHTML = result.svg;
      document.documentElement.dataset.rendered = "true";
    }}).catch((error) => {{
      document.documentElement.dataset.renderError = String(error);
    }});
  </script>
</body>
</html>
"""


def _render_svg(mermaid_source: str) -> str:
    if not MERMAID_SCRIPT.is_file():
        raise RuntimeError(
            f"Vendored Mermaid bundle is missing: {MERMAID_SCRIPT}"
        )
    browser = _find_browser()
    with tempfile.TemporaryDirectory(prefix="policy-graph-") as temporary:
        temporary_directory = Path(temporary)
        renderer_path = temporary_directory / "renderer.html"
        profile_path = temporary_directory / "browser-profile"
        renderer_path.write_text(
            _renderer_html(mermaid_source),
            encoding="utf-8",
        )
        command = [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-extensions",
            "--disable-sync",
            "--no-default-browser-check",
            "--no-first-run",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--allow-file-access-from-files",
            f"--user-data-dir={profile_path}",
            "--virtual-time-budget=5000",
            "--dump-dom",
            renderer_path.as_uri(),
        ]
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                "The local browser timed out while rendering Mermaid"
            ) from error
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit code {result.returncode}"
        raise RuntimeError(
            f"The local browser could not render Mermaid: {detail}"
        )
    start = result.stdout.find("<svg")
    end = result.stdout.rfind("</svg>")
    if start < 0 or end < start:
        error_match = re.search(
            r'data-render-error="([^"]+)"',
            result.stdout,
        )
        detail = (
            html.unescape(error_match.group(1))
            if error_match
            else "no SVG was produced"
        )
        raise RuntimeError(f"Mermaid rendering failed: {detail}")
    return result.stdout[start : end + len("</svg>")]


def _escape_html(value: object) -> str:
    return html.escape(str(value), quote=True)


def _output_html(graph: dict[str, Any], svg: str) -> str:
    metadata = graph["graph_metadata"]
    title = metadata["graph_id"].replace("_", " ")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_escape_html(title)} DAG</title>
  <style>
    :root {{ color-scheme: light; font-family: Arial, sans-serif; color: hsl(215 28% 17%); background: hsl(210 40% 98%); }}
    body {{ margin: 0; }}
    main {{ max-width: 1400px; margin: 0 auto; padding: 32px; }}
    header {{ display: flex; align-items: end; justify-content: space-between; gap: 24px; margin-bottom: 24px; }}
    h1 {{ margin: 4px 0 0; font-size: clamp(24px, 4vw, 40px); font-weight: 600; text-transform: capitalize; }}
    p {{ margin: 0; color: hsl(215 16% 45%); }}
    dl {{ display: grid; grid-template-columns: auto auto; gap: 4px 16px; margin: 0; font-size: 14px; }}
    dt {{ color: hsl(215 16% 45%); }}
    dd {{ margin: 0; font-weight: 600; }}
    .legend {{ display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 16px; font-size: 14px; }}
    .legend span {{ display: inline-flex; align-items: center; gap: 7px; }}
    .key {{ width: 13px; height: 13px; border: 2px solid; }}
    .key.observe {{ border-radius: 8px; background: aliceblue; border-color: steelblue; }}
    .key.process {{ background: whitesmoke; border-color: slategray; }}
    .key.decide {{ width: 11px; height: 11px; transform: rotate(45deg); background: cornsilk; border-color: darkgoldenrod; }}
    .key.entry {{ border-width: 4px; border-color: midnightblue; }}
    .diagram {{ overflow-x: auto; padding: 24px; background: white; box-shadow: 0 14px 40px hsl(215 28% 17% / 0.08); }}
    .diagram svg {{ display: block; width: 100%; min-width: min(720px, 100%); height: auto; margin: 0 auto; }}
    @media (max-width: 700px) {{ main {{ padding: 20px; }} header {{ align-items: start; flex-direction: column; }} .diagram {{ padding: 12px; }} }}
    @media print {{ :root {{ background: white; }} main {{ max-width: none; padding: 0; }} .diagram {{ overflow: visible; padding: 0; box-shadow: none; }} }}
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <p>Policy workflow DAG</p>
        <h1>{_escape_html(title)}</h1>
      </div>
      <dl>
        <dt>Graph version</dt><dd>{_escape_html(metadata['graph_version'])}</dd>
        <dt>Schema version</dt><dd>{_escape_html(metadata['schema_version'])}</dd>
        <dt>Nodes</dt><dd>{len(graph['nodes'])}</dd>
      </dl>
    </header>
    <div class="legend" aria-label="Node legend">
      <span><i class="key observe"></i>Observe</span>
      <span><i class="key process"></i>Process</span>
      <span><i class="key decide"></i>Decision</span>
      <span><i class="key entry"></i>Entry node</span>
    </div>
    <section class="diagram" aria-label="{_escape_html(title)} directed acyclic graph">
      {svg}
    </section>
  </main>
</body>
</html>
"""


def render_graph(graph_path: Path) -> tuple[Path, Path]:
    """Render one graph.json to SVG and standalone HTML."""

    try:
        graph = json.loads(
            graph_path.resolve().read_text(encoding="utf-8")
        )
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in {graph_path}: {error}") from error
    if not isinstance(graph, dict):
        _invalid_graph("the root value must be an object")
    mermaid_source = build_mermaid(graph)
    svg = _render_svg(mermaid_source)
    output_base = TOOL_DIRECTORY / graph["graph_metadata"]["graph_id"]
    svg_path = output_base.with_suffix(".svg")
    html_path = output_base.with_suffix(".html")
    svg_path.write_text(svg, encoding="utf-8")
    html_path.write_text(_output_html(graph, svg), encoding="utf-8")
    return svg_path, html_path


def main() -> None:
    """Run the command-line renderer."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "graph_json",
        type=Path,
        help="path to a project graph.json",
    )
    arguments = parser.parse_args()
    try:
        svg_path, html_path = render_graph(arguments.graph_json)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(f"Generated {svg_path}")
    print(f"Generated {html_path}")


if __name__ == "__main__":
    main()
