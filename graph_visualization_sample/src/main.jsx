import React, { useCallback, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import dagre from "@dagrejs/dagre";
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import exampleGraph from "../../data/paystub/adapted-graph.json";
import "../graph-model.js";
import "./styles.css";

const NODE_WIDTH = 282;
const NODE_HEIGHT = 94;

const nodeTypes = {
  contract: ContractNode,
};

function humanizeIdentifier(value) {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function buildFlowElements(graph, analysis, selectedNodeId) {
  const layout = new dagre.graphlib.Graph().setDefaultEdgeLabel(() => ({}));
  layout.setGraph({
    rankdir: "TB",
    ranksep: 82,
    nodesep: 76,
    marginx: 36,
    marginy: 36,
  });

  for (const nodeId of analysis.nodeIds) {
    layout.setNode(nodeId, { width: NODE_WIDTH, height: NODE_HEIGHT });
  }
  for (const edge of analysis.edges) {
    layout.setEdge(edge.source, edge.target);
  }
  dagre.layout(layout);

  const entryNodes = new Set(graph.entry_nodes);
  const nodes = analysis.nodeIds.map((nodeId) => {
    const position = layout.node(nodeId);
    const node = graph.nodes[nodeId];
    return {
      id: nodeId,
      type: "contract",
      position: {
        x: position.x - NODE_WIDTH / 2,
        y: position.y - NODE_HEIGHT / 2,
      },
      data: {
        category: node.category,
        id: nodeId,
        isEntry: entryNodes.has(nodeId),
        title: node.title,
      },
      selected: nodeId === selectedNodeId,
      draggable: false,
      connectable: false,
    };
  });

  const edges = analysis.edges.map((edge) => {
    const label = edge.labels.join(" · ");
    return {
      id: `${edge.source}--${edge.target}`,
      source: edge.source,
      target: edge.target,
      type: "smoothstep",
      label: label === "next" ? undefined : label,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: "#aeb8c7",
        width: 14,
        height: 14,
      },
      style: {
        stroke: "#aeb8c7",
        strokeWidth: 1.4,
      },
      labelStyle: {
        fill: "#5d6a7f",
        fontFamily: '"Cascadia Code", Consolas, monospace',
        fontSize: 9,
        fontWeight: 650,
      },
      labelBgPadding: [5, 3],
      labelBgBorderRadius: 3,
      labelBgStyle: {
        fill: "#f6f7f9",
        fillOpacity: 0.94,
      },
    };
  });

  return { edges, nodes };
}

function ContractNode({ data, selected }) {
  return (
    <>
      <Handle className="flow-handle" type="target" position={Position.Top} />
      <article className={`flow-node-card ${data.category}${selected ? " selected" : ""}`}>
        <span className={`flow-node-rail ${data.category}`} aria-hidden="true" />
        <span className="flow-node-type">{data.category}</span>
        {data.isEntry && <span className="flow-entry-pin">IN</span>}
        <strong>{data.title}</strong>
        <code>{data.id}</code>
      </article>
      <Handle className="flow-handle" type="source" position={Position.Bottom} />
    </>
  );
}

function ContractSection({ title, children }) {
  return (
    <section className="contract-section">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function TextSection({ title, value }) {
  return (
    <ContractSection title={title}>
      <p className={value ? undefined : "empty-value"}>{value || "Not provided."}</p>
    </ContractSection>
  );
}

function ReferenceSection({ title, values, formatValue }) {
  return (
    <ContractSection title={title}>
      {values.length === 0 ? (
        <p className="empty-value">None declared</p>
      ) : (
        <ul className="reference-list">
          {values.map((value, index) => (
            <li key={`${title}-${index}`}>{formatValue(value)}</li>
          ))}
        </ul>
      )}
    </ContractSection>
  );
}

function RouteSection({ node }) {
  const routes = node.category === "decide"
    ? Object.entries(node.branches).map(([outcome, branch]) => ({
      description: branch.description,
      name: outcome,
      targets: branch.next,
    }))
    : [{
      description: "",
      name: "next",
      targets: node.next,
    }];

  return (
    <ContractSection title="Successful routes">
      <div className="route-list">
        {routes.map((route) => (
          <div className="route-item" key={route.name}>
            <strong>{route.name}</strong>
            {route.description && <p>{route.description}</p>}
            <span className="route-target">
              → {route.targets.length > 0 ? route.targets.join(", ") : "terminates"}
            </span>
          </div>
        ))}
      </div>
    </ContractSection>
  );
}

function ControlSection({ control }) {
  const fields = [
    ["Missing input", control.on_missing_input],
    ["Invalid output", control.on_invalid_output],
    ["Runtime error", control.on_error],
    ["Max attempts", String(control.max_attempts)],
  ];

  return (
    <ContractSection title="Operational controls">
      <dl className="control-grid">
        {fields.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </ContractSection>
  );
}

function Inspector({ node, nodeId }) {
  if (!node) {
    return (
      <aside className="inspector" aria-labelledby="details-title">
        <header className="inspector-header">
          <p className="section-label">Selected contract</p>
          <h2 id="details-title">Select a node</h2>
        </header>
        <div className="inspector-empty">
          <span className="empty-glyph" aria-hidden="true">
            <i /><i /><i />
          </span>
          <p>Choose a node in the map to read its execution instructions, routing, evidence, and controls.</p>
        </div>
      </aside>
    );
  }

  return (
    <aside className="inspector" aria-labelledby="details-title">
      <header className="inspector-header">
        <div className="inspector-heading">
          <p className="section-label">Selected contract</p>
          <span className={`category-label ${node.category}`}>{node.category}</span>
        </div>
        <h2 id="details-title">{node.title}</h2>
        <p className="node-key">{nodeId}</p>
      </header>
      <div className="inspector-content">
        <TextSection title="Execution prompt" value={node.prompt} />
        <TextSection title="Required result" value={node.result_requirement} />
        <RouteSection node={node} />
        <ReferenceSection
          title="Policy evidence"
          values={node.policy_refs}
          formatValue={(reference) => `${reference.source_id} — ${reference.locator}`}
        />
        <ReferenceSection
          title="Knowledge"
          values={node.knowledge_refs}
          formatValue={(reference) => (
            reference.locator
              ? `${reference.ref} — ${reference.locator}`
              : reference.ref
          )}
        />
        <ReferenceSection
          title="Skills"
          values={node.skills}
          formatValue={(skill) => skill.ref}
        />
        <ControlSection control={node.control} />
      </div>
    </aside>
  );
}

function App() {
  const initialAnalysis = useMemo(
    () => window.GraphModel.analyzeGraph(exampleGraph),
    [],
  );
  const [graph, setGraph] = useState(exampleGraph);
  const [analysis, setAnalysis] = useState(initialAnalysis);
  const [sourceLabel, setSourceLabel] = useState("data/paystub/adapted-graph.json");
  const [selectedNodeId, setSelectedNodeId] = useState(exampleGraph.entry_nodes[0]);
  const [notice, setNotice] = useState(null);
  const [revision, setRevision] = useState(0);
  const canvasRef = useRef(null);

  const flowElements = useMemo(
    () => buildFlowElements(graph, analysis, selectedNodeId),
    [analysis, graph, selectedNodeId],
  );
  const selectedNode = graph.nodes[selectedNodeId] || null;
  const metadata = graph.graph_metadata;

  const loadGraph = useCallback((nextGraph, nextSourceLabel) => {
    try {
      const nextAnalysis = window.GraphModel.analyzeGraph(nextGraph);
      setGraph(nextGraph);
      setAnalysis(nextAnalysis);
      setSourceLabel(nextSourceLabel);
      setSelectedNodeId(nextGraph.entry_nodes[0]);
      setRevision((value) => value + 1);
      setNotice(
        nextAnalysis.unreachable.length > 0
          ? {
            error: false,
            message: `${nextAnalysis.unreachable.length} unreachable node(s): ${nextAnalysis.unreachable.join(", ")}`,
          }
          : null,
      );
    } catch (error) {
      setNotice({
        error: true,
        message: error instanceof Error ? error.message : String(error),
      });
    }
  }, []);

  const handleFile = useCallback(async (event) => {
    const [file] = event.target.files;
    if (!file) {
      return;
    }
    try {
      loadGraph(JSON.parse(await file.text()), file.name);
    } catch (error) {
      setNotice({
        error: true,
        message: `Could not read ${file.name}: ${error instanceof Error ? error.message : String(error)}`,
      });
    } finally {
      event.target.value = "";
    }
  }, [loadGraph]);

  const centerOnEntry = useCallback((instance) => {
    const canvasWidth = canvasRef.current?.clientWidth || 800;
    instance.setViewport({
      x: Math.max(28, (canvasWidth - NODE_WIDTH) / 2),
      y: 34,
      zoom: 1,
    });
  }, []);

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="./" aria-label="Policy Graph Studio home">
          <span className="brand-mark" aria-hidden="true">
            <i /><i /><i />
          </span>
          <span className="brand-copy">
            <strong>Policy Graph</strong>
            <span>Studio / schema 2.0</span>
          </span>
        </a>
        <div className="topbar-actions">
          <button
            className="button button-quiet"
            type="button"
            onClick={() => loadGraph(exampleGraph, "data/paystub/adapted-graph.json")}
          >
            Reload example
          </button>
          <label className="button button-primary" htmlFor="graph-file">
            Open graph
          </label>
          <input
            id="graph-file"
            type="file"
            accept=".json,application/json"
            onChange={handleFile}
          />
        </div>
      </header>

      <main className="workspace">
        <section className="graph-panel" aria-labelledby="graph-title">
          <header className="graph-header">
            <div className="graph-identity">
              <p className="section-label">Workflow topology</p>
              <h1 id="graph-title">{humanizeIdentifier(metadata.graph_id)}</h1>
              <p>Version {metadata.graph_version} · {sourceLabel}</p>
            </div>
            <dl className="graph-summary" aria-label="Graph summary">
              <div><dt>Status</dt><dd id="summary-status">{metadata.lifecycle_status}</dd></div>
              <div><dt>Nodes</dt><dd>{analysis.nodeIds.length}</dd></div>
              <div><dt>Routes</dt><dd>{analysis.routeCount}</dd></div>
              <div><dt>Schema</dt><dd>{metadata.schema_version}</dd></div>
            </dl>
          </header>

          <div className="graph-subbar">
            <div className="legend" aria-label="Node category legend">
              <span><i className="legend-shape observe" />Observe</span>
              <span><i className="legend-shape process" />Process</span>
              <span><i className="legend-shape decide" />Decide</span>
            </div>
            <p className="canvas-instruction">Scroll to zoom · Drag to pan · Select to inspect</p>
          </div>

          {notice && (
            <div className={`notice${notice.error ? " error" : ""}`} role="status">
              <span className="notice-mark" aria-hidden="true" />
              <span>{notice.message}</span>
            </div>
          )}

          <div className="flow-viewport" ref={canvasRef}>
            <ReactFlow
              key={revision}
              nodes={flowElements.nodes}
              edges={flowElements.edges}
              nodeTypes={nodeTypes}
              onNodeClick={(_, node) => setSelectedNodeId(node.id)}
              onInit={centerOnEntry}
              nodesDraggable={false}
              nodesConnectable={false}
              edgesFocusable={false}
              zoomOnDoubleClick={false}
              minZoom={0.06}
              maxZoom={2.2}
              fitViewOptions={{ padding: 0.18, minZoom: 0.06, maxZoom: 1 }}
              aria-label={`${metadata.graph_id} policy workflow`}
            >
              <Background
                variant={BackgroundVariant.Dots}
                gap={22}
                size={1}
                color="#c8d0db"
              />
              <Controls
                aria-label="Graph viewport controls"
                position="bottom-left"
                showInteractive={false}
              />
            </ReactFlow>
          </div>

          <footer className="graph-footer">
            <span>{graph.entry_nodes.length} {graph.entry_nodes.length === 1 ? "entry" : "entries"} · {analysis.layers.length} layers</span>
            <span>React Flow viewport · Dagre layout</span>
          </footer>
        </section>

        <Inspector node={selectedNode} nodeId={selectedNodeId} />
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
