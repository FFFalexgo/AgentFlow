// Presentation layer: draws the SVG graph and side tables from a pre-computed model.
// No graph algorithms live here — graph-model.js already produced coordinates and labels.
(function () {
const SVG_NS = "http://www.w3.org/2000/svg";
const NODE_WIDTH = 128;
const NODE_HEIGHT = 104;
const TITLE_MAX_CHARS = 18;
const TITLE_MAX_LINES = 4;
const EDGE_LABEL_MAX_CHARS = 22;
const EDGE_LABEL_MAX_LINES = 2;
const EDGE_LABEL_LINE_HEIGHT = 11;
const BRANCH_MAX_CHARS = 10;

const REQUIRED_MODALITIES = new Set(["must", "should"]);
const PROHIBITED_MODALITIES = new Set(["should_not", "must_not"]);
const EDGE_TYPES = new Set(["sequential", "conditional"]);

function el(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    node.setAttribute(key, value);
  }
  return node;
}

function truncateText(text, maxChars) {
  return text.length > maxChars ? `${text.slice(0, maxChars - 1)}…` : text;
}

function wrapLines(text, maxChars, maxLines) {
  // Tokens longer than a line (e.g. snake_case identifiers) are hard-split so they stay inside the node.
  const words = String(text)
    .split(/\s+/)
    .filter(Boolean)
    .flatMap((word) => word.match(new RegExp(`.{1,${maxChars}}`, "g")) ?? []);
  const lines = [];
  let current = "";
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length > maxChars && current) {
      lines.push(current);
      current = word;
    } else {
      current = candidate;
    }
  }
  if (current) lines.push(current);
  if (lines.length <= maxLines) return lines;
  const visible = lines.slice(0, maxLines);
  visible[maxLines - 1] = truncateText(`${visible[maxLines - 1]}…`, maxChars);
  return visible;
}

function rectBoundaryPoint(cx, cy, halfW, halfH, towardX, towardY) {
  const dx = towardX - cx;
  const dy = towardY - cy;
  if (dx === 0 && dy === 0) return { x: cx, y: cy };
  const scaleX = dx !== 0 ? halfW / Math.abs(dx) : Number.POSITIVE_INFINITY;
  const scaleY = dy !== 0 ? halfH / Math.abs(dy) : Number.POSITIVE_INFINITY;
  const scale = Math.min(scaleX, scaleY);
  return { x: cx + dx * scale, y: cy + dy * scale };
}

function defineMarker(defs, name) {
  const marker = el("marker", {
    id: `arrow-${name}`,
    class: `arrow-${name}`,
    markerWidth: 10,
    markerHeight: 10,
    refX: 8,
    refY: 3,
    orient: "auto",
    markerUnits: "strokeWidth",
  });
  marker.appendChild(el("path", { d: "M0,0 L0,6 L9,3 z" }));
  defs.appendChild(marker);
}

function buildDefs() {
  const defs = el("defs");
  for (const name of [...EDGE_TYPES, "cycle", "broken"]) defineMarker(defs, name);
  // Information links end in a small dot rather than an arrowhead so they read as annotations, not flow.
  const dot = el("marker", {
    id: "arrow-info",
    class: "arrow-info",
    markerWidth: 6,
    markerHeight: 6,
    refX: 3,
    refY: 3,
    orient: "auto",
    markerUnits: "userSpaceOnUse",
  });
  dot.appendChild(el("circle", { cx: 3, cy: 3, r: 2.2 }));
  defs.appendChild(dot);
  return defs;
}

function nodeKindClass(node) {
  if (node.kind === "information") return "kind-info";
  if (node.kind === "missing") return "kind-missing";
  return "kind-rule";
}

function pillClass(modality) {
  if (REQUIRED_MODALITIES.has(modality)) return "pill-required";
  if (modality === "may") return "pill-optional";
  if (PROHIBITED_MODALITIES.has(modality)) return "pill-prohibited";
  return "pill-neutral";
}

function nodeCategory(node) {
  if (node.kind === "information") return node.infoKind ?? "info";
  return "missing";
}

function pillWidth(label) {
  return Math.min(90, Math.round(label.length * 5.4 + 12));
}

function renderPill(className, label, x, y, height = 14) {
  const width = pillWidth(label);
  const group = el("g", { class: `pill ${className}` });
  group.appendChild(el("rect", { class: "pill-bg", x, y, width, height, rx: height / 2 }));
  const text = el("text", { class: "pill-text", x: x + width / 2, y: y + height / 2 + 3, "text-anchor": "middle" });
  text.textContent = label;
  group.appendChild(text);
  return group;
}

// Pill at the top-left of a rule node; the colour encodes whether the action is required, optional or prohibited.
function renderRulePills(node, left, top) {
  const label = (node.modality ?? "rule").replaceAll("_", " ");
  return renderPill(pillClass(node.modality), label, left + 8, top + 8);
}

function edgeMarkerName(edge) {
  if (edge.broken) return "broken";
  if (edge.cycle) return "cycle";
  return EDGE_TYPES.has(edge.type) ? edge.type : "sequential";
}

function boxesOverlap(a, b) {
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

// Estimated label box; 4.9px is the average glyph width at the 9px label size. prefixWidth reserves room for the branch pill.
function labelBox(x, y, anchor, lines, prefixWidth) {
  const width = prefixWidth + Math.max(...lines.map((line) => line.length)) * 4.9;
  const left = anchor === "start" ? x : anchor === "end" ? x - width : x - width / 2;
  return { left, right: left + width, top: y - 8, bottom: y - 8 + lines.length * EDGE_LABEL_LINE_HEIGHT };
}

// Try positions near the arrowhead (both sides, then further back) and take the first that avoids nodes and earlier labels.
function placeEdgeLabel(start, end, lines, obstacles, prefixWidth) {
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const length = Math.hypot(dx, dy) || 1;
  const ux = dx / length;
  const uy = dy / length;
  let nx = -uy;
  let ny = ux;
  if (nx < 0 || (nx === 0 && ny < 0)) {
    nx = -nx;
    ny = -ny;
  }
  const sideways = nx > 0.35;
  const candidates = [];
  for (let step = 0; step < 4; step += 1) {
    const back = 18 + step * (lines.length * EDGE_LABEL_LINE_HEIGHT + 4);
    for (const side of [1, -1]) {
      const anchor = sideways ? (side === 1 ? "start" : "end") : "middle";
      candidates.push({
        x: end.x - ux * back + side * nx * 8,
        y: end.y - uy * back + side * ny * (sideways ? 8 : 14),
        anchor,
      });
    }
  }
  // Near-horizontal arrows land in the narrow gap between siblings, so fall back to rings around the arrowhead.
  for (const radius of [30, 50, 70]) {
    for (const [dirX, dirY] of [[0, -1], [0, 1], [1, 0], [-1, 0], [1, -1], [-1, -1], [1, 1], [-1, 1]]) {
      const norm = Math.hypot(dirX, dirY);
      candidates.push({
        x: end.x + (dirX / norm) * radius,
        y: end.y + (dirY / norm) * radius,
        anchor: dirX > 0 ? "start" : dirX < 0 ? "end" : "middle",
      });
    }
  }
  for (const candidate of candidates) {
    candidate.box = labelBox(candidate.x, candidate.y, candidate.anchor, lines, prefixWidth);
    if (!obstacles.some((obstacle) => boxesOverlap(candidate.box, obstacle))) return candidate;
  }
  return candidates[0];
}

// Short orthogonal link from an information card (left column) to a rule, routed through the gutter between them.
function renderInfoEdge(edge, nodes) {
  const from = nodes.get(edge.from);
  const to = nodes.get(edge.to);
  if (!from || !to) return null;
  const startX = from.x + NODE_WIDTH / 2;
  const endX = to.x - NODE_WIDTH / 2;
  const gutterX = Math.min(Math.max(edge.gutterX ?? (startX + endX) / 2, startX + 8), endX - 8);
  const radius = 6;
  const dir = to.y > from.y ? 1 : -1;
  // A sibling rule sitting between the gutter and the target would hide the link, so run along the gap above the row and drop in from the top.
  const blocked = [...nodes.values()].some(
    (other) => other !== to && other.kind !== "information" && Math.abs(other.y - to.y) < 1 && other.x < to.x
  );
  const topY = to.y - NODE_HEIGHT / 2;
  const laneY = topY - 14;
  const dropX = to.x - NODE_WIDTH / 2 + 16;
  let d;
  if (blocked && Math.abs(laneY - from.y) > radius * 2) {
    const lead = laneY > from.y ? 1 : -1;
    d =
      `M${startX},${from.y} H${gutterX - radius} Q${gutterX},${from.y} ${gutterX},${from.y + lead * radius} ` +
      `V${laneY - lead * radius} Q${gutterX},${laneY} ${gutterX + radius},${laneY} H${dropX - radius} ` +
      `Q${dropX},${laneY} ${dropX},${laneY + radius} V${topY}`;
  } else if (Math.abs(to.y - from.y) < 1) {
    d = `M${startX},${from.y} H${endX}`;
  } else {
    d =
      `M${startX},${from.y} H${gutterX - radius} Q${gutterX},${from.y} ${gutterX},${from.y + dir * radius} ` +
      `V${to.y - dir * radius} Q${gutterX},${to.y} ${gutterX + radius},${to.y} H${endX}`;
  }
  const group = el("g", {
    class: `edge-group edge-info${edge.primary ? "" : " edge-info-secondary"}${edge.hasError ? " has-error" : ""}`,
    "data-edge-id": edge.id,
    "data-from": edge.from,
    "data-to": edge.to,
  });
  group.appendChild(el("path", { class: "edge-path", d, "marker-end": "url(#arrow-info)" }));
  return group;
}

function renderEdge(edge, nodes, obstacles, onSelectCondition, onSelectEdge) {
  const from = nodes.get(edge.from);
  const to = nodes.get(edge.to);
  if (!from || !to) return null;
  const start = rectBoundaryPoint(from.x, from.y, NODE_WIDTH / 2, NODE_HEIGHT / 2, to.x, to.y);
  const end = rectBoundaryPoint(to.x, to.y, NODE_WIDTH / 2, NODE_HEIGHT / 2, from.x, from.y);

  const classes = ["edge-group", `edge-${EDGE_TYPES.has(edge.type) ? edge.type : "sequential"}`];
  if (edge.cycle) classes.push("edge-cycle");
  if (edge.broken) classes.push("edge-broken");
  if (edge.hasError) classes.push("has-error");
  const group = el("g", {
    class: classes.join(" "),
    "data-edge-id": edge.id,
    "data-from": edge.from,
    "data-to": edge.to,
  });
  group.appendChild(
    el("path", {
      class: "edge-path",
      d: `M${start.x},${start.y} L${end.x},${end.y}`,
      "marker-end": `url(#arrow-${edgeMarkerName(edge)})`,
    })
  );

  if (edge.conditionText || edge.branch) {
    // Judgement value (pill) on the left, condition text on the right.
    const branchLabel = edge.branch ? truncateText(edge.branch, BRANCH_MAX_CHARS) : null;
    const prefixWidth = branchLabel ? pillWidth(branchLabel) + 5 : 0;
    const lines = edge.conditionText ? wrapLines(edge.conditionText, EDGE_LABEL_MAX_CHARS, EDGE_LABEL_MAX_LINES) : [""];
    const placement = placeEdgeLabel(start, end, lines, obstacles, prefixWidth);
    obstacles.push(placement.box);
    const labelGroup = el("g", { class: "edge-label-group" });
    const { box } = placement;
    labelGroup.appendChild(
      el("rect", {
        class: "edge-label-bg",
        x: box.left - 3,
        y: box.top - 2,
        width: box.right - box.left + 6,
        height: box.bottom - box.top + 4,
        rx: 3,
      })
    );
    const textX = box.left + prefixWidth;
    const baselineY = box.top + 8;
    if (branchLabel) {
      const pill = renderPill(`pill-branch pill-branch-${edge.branchClass}`, branchLabel, box.left, baselineY - 11, 14);
      labelGroup.appendChild(pill);
    }
    const text = el("text", { class: "edge-label", x: textX, y: baselineY, "text-anchor": "start" });
    lines.forEach((line, index) => {
      const tspan = el("tspan", { x: textX, dy: index === 0 ? 0 : EDGE_LABEL_LINE_HEIGHT });
      tspan.textContent = line;
      text.appendChild(tspan);
    });
    const title = el("title");
    title.textContent = [edge.branch ? `Branch: ${edge.branch}` : null, edge.conditionText].filter(Boolean).join(" — ");
    text.appendChild(title);
    labelGroup.appendChild(text);
    if (edge.conditionIds.length > 0) {
      const isCompound = edge.conditionTree && edge.conditionTree.type !== "leaf";
      const activate = () => (isCompound ? onSelectEdge(edge.id) : onSelectCondition(edge.conditionIds[0]));
      labelGroup.setAttribute("tabindex", "0");
      labelGroup.setAttribute("role", "button");
      labelGroup.setAttribute("aria-label", `Condition ${edge.conditionText}`);
      labelGroup.addEventListener("click", activate);
      labelGroup.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          activate();
        }
      });
    }
    group.appendChild(labelGroup);
  }
  return group;
}

function renderNode(node, { onSelect }) {
  const group = el("g", {
    class: `node-group ${nodeKindClass(node)}${node.hasError ? " has-error" : ""}`,
    "data-node-id": node.id,
    tabindex: "0",
    role: "button",
    "aria-label": `${node.kind} ${node.id}`,
  });
  const left = node.x - NODE_WIDTH / 2;
  const top = node.y - NODE_HEIGHT / 2;
  group.appendChild(el("rect", { class: "node-shape", x: left, y: top, width: NODE_WIDTH, height: NODE_HEIGHT, rx: 12 }));

  const addText = (className, y, content) => {
    const text = el("text", { class: className, x: node.x, y, "text-anchor": "middle" });
    text.textContent = content;
    group.appendChild(text);
  };
  if (node.kind === "rule") {
    group.appendChild(renderRulePills(node, left, top));
  } else {
    addText("node-category", top + 16, nodeCategory(node));
  }
  wrapLines(node.label, TITLE_MAX_CHARS, TITLE_MAX_LINES).forEach((line, index) => {
    addText("node-title", top + 35 + index * 13, line);
  });
  addText("node-id", top + NODE_HEIGHT - 8, node.id);

  if (node.issueIds.length > 0) {
    const badgeX = left + NODE_WIDTH - 10;
    const badgeY = top + 10;
    group.appendChild(el("circle", { class: "node-badge", cx: badgeX, cy: badgeY, r: 6 }));
    const mark = el("text", { class: "node-badge-mark", x: badgeX, y: badgeY + 3, "text-anchor": "middle" });
    mark.textContent = "!";
    group.appendChild(mark);
  }

  const activate = () => onSelect(node.id);
  group.addEventListener("click", activate);
  group.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      activate();
    }
  });
  return group;
}

/** Draw the full graph into the given <svg> element. */
function renderGraph(svgEl, model, { onSelectNode, onSelectCondition, onSelectEdge }) {
  svgEl.innerHTML = "";
  svgEl.appendChild(buildDefs());
  const viewport = el("g", { class: "viewport" });
  svgEl.appendChild(viewport);

  model.dividers.forEach((divider, index) => {
    // Gradient is in user space because a vertical line has no bounding-box width to map onto.
    const gradient = el("linearGradient", {
      id: `divider-fade-${index}`,
      gradientUnits: "userSpaceOnUse",
      x1: divider.x,
      y1: divider.y1,
      x2: divider.x,
      y2: divider.y2,
    });
    for (const [offset, opacity] of [[0, 0], [0.1, 0.55], [0.9, 0.55], [1, 0]]) {
      gradient.appendChild(el("stop", { class: "divider-stop", offset, "stop-opacity": opacity }));
    }
    svgEl.querySelector("defs").appendChild(gradient);
    viewport.appendChild(
      el("line", { class: "section-divider", x1: divider.x, y1: divider.y1, x2: divider.x, y2: divider.y2, stroke: `url(#divider-fade-${index})` })
    );
  });
  for (const section of model.sections) {
    const isTitle = section.level === "title";
    const text = el("text", { class: isTitle ? "section-title" : "section-subtitle", x: section.x, y: section.y + (isTitle ? 14 : 12) });
    text.textContent = section.title;
    viewport.appendChild(text);
  }

  // Information links go underneath so they never compete with the rule flow edges.
  const infoEdgeLayer = el("g", { class: "info-edge-layer" });
  const edgeLayer = el("g", { class: "edge-layer" });
  const obstacles = [...model.nodes.values()].map((node) => ({
    left: node.x - NODE_WIDTH / 2 - 2,
    right: node.x + NODE_WIDTH / 2 + 2,
    top: node.y - NODE_HEIGHT / 2 - 2,
    bottom: node.y + NODE_HEIGHT / 2 + 2,
  }));
  for (const edge of model.edges) {
    if (edge.isInfo) {
      const infoEl = renderInfoEdge(edge, model.nodes);
      if (infoEl) infoEdgeLayer.appendChild(infoEl);
      continue;
    }
    const edgeEl = renderEdge(edge, model.nodes, obstacles, onSelectCondition, onSelectEdge);
    if (edgeEl) edgeLayer.appendChild(edgeEl);
  }
  viewport.appendChild(infoEdgeLayer);
  viewport.appendChild(edgeLayer);

  const nodeLayer = el("g", { class: "node-layer" });
  for (const node of model.nodes.values()) {
    nodeLayer.appendChild(renderNode(node, { onSelect: onSelectNode }));
  }
  viewport.appendChild(nodeLayer);
}

/** Highlight a set of nodes and either the given edges or their incident edges; dim everything else. Pass null/empty to clear. */
function highlightGraph(svgEl, model, nodeIds, edgeIds = null) {
  const ids = nodeIds && nodeIds.size > 0 ? nodeIds : null;
  const litEdgeIds = new Set(edgeIds ?? []);
  if (ids && !edgeIds) {
    for (const edge of model.edges) {
      if (ids.has(edge.from) || ids.has(edge.to)) litEdgeIds.add(edge.id);
    }
  }
  svgEl.querySelectorAll(".node-group").forEach((group) => {
    const isMatch = !ids || ids.has(group.dataset.nodeId);
    group.classList.toggle("is-dimmed", Boolean(ids) && !isMatch);
    group.classList.toggle("is-highlighted", Boolean(ids) && isMatch);
  });
  svgEl.querySelectorAll(".edge-group").forEach((group) => {
    const isMatch = !ids || litEdgeIds.has(group.dataset.edgeId);
    group.classList.toggle("is-dimmed", Boolean(ids) && !isMatch);
    group.classList.toggle("is-highlighted", Boolean(ids) && isMatch);
  });
}

/** Dim graph nodes/edges that are not in the given id set. Pass null to clear dimming. */
function filterGraph(svgEl, matchNodeIds) {
  svgEl.querySelectorAll(".node-group").forEach((group) => {
    const matches = !matchNodeIds || matchNodeIds.has(group.dataset.nodeId);
    group.classList.toggle("is-dimmed", !matches);
  });
  svgEl.querySelectorAll(".edge-group").forEach((group) => {
    if (!matchNodeIds) {
      group.classList.remove("is-dimmed");
      return;
    }
    const matches = matchNodeIds.has(group.dataset.from) || matchNodeIds.has(group.dataset.to);
    group.classList.toggle("is-dimmed", !matches);
  });
}

function truncateMiddle(text, max = 24) {
  if (text.length <= max) return text;
  const keep = Math.floor((max - 1) / 2);
  return `${text.slice(0, keep)}…${text.slice(text.length - keep)}`;
}

// Bedrock model ids look like "global.anthropic.claude-sonnet-5" or "us.anthropic.claude-3-haiku-...";
// the geo/vendor prefix isn't informative in a compact chip, so keep only the model name itself.
function shortModelId(id) {
  const parts = id.split(".");
  return parts.length > 2 ? parts.slice(2).join(".") : id;
}

function makeChip(className, label, value, extra = {}) {
  const chip = document.createElement("span");
  chip.className = `chip ${className}`;
  if (extra.title) chip.title = extra.title;
  if (extra.dot) {
    const dot = document.createElement("span");
    dot.className = "chip-dot";
    chip.appendChild(dot);
  }
  const labelEl = document.createElement("span");
  labelEl.className = "chip-label";
  labelEl.textContent = label;
  const valueEl = document.createElement("span");
  valueEl.className = "chip-value";
  valueEl.textContent = value;
  chip.append(labelEl, valueEl);
  return chip;
}

function renderManifestSummary(container, manifest) {
  container.replaceChildren();
  if (!manifest) {
    container.hidden = true;
    return;
  }
  if (manifest.source?.path) {
    const filename = manifest.source.path.split("/").pop();
    container.appendChild(makeChip("chip-source", "source", truncateMiddle(filename), { title: filename }));
  }
  if (manifest.model) {
    container.appendChild(makeChip("chip-model", "model", shortModelId(manifest.model), { title: manifest.model }));
  }
  for (const [key, value] of Object.entries(manifest.counts ?? {})) {
    const chip = makeChip("chip-count", key, String(value), { dot: true });
    chip.dataset.count = key;
    if (key === "issues" && Number(value) > 0) chip.classList.add("is-alert");
    container.appendChild(chip);
  }
  if (typeof manifest.cost_usd === "number") {
    container.appendChild(makeChip("chip-cost", "cost", `$${manifest.cost_usd.toFixed(4)}`));
  }
  container.hidden = false;
}

/** Validation banner: red with the error count when there are errors (the computation is blocked), else amber with the warning count. */
function renderFindings(elements, findings) {
  const { banner, titleEl, countEl, list } = elements;
  if (!findings.length) {
    banner.hidden = true;
    return;
  }
  const errors = findings.filter((f) => f.level === "error");
  const shown = errors.length ? errors : findings;
  banner.hidden = false;
  banner.classList.toggle("has-errors", errors.length > 0);
  titleEl.textContent = errors.length ? "⛔ Validation errors" : "⚠ Validation warnings";
  countEl.textContent = String(shown.length);
  list.innerHTML = "";
  for (const finding of shown) {
    const item = document.createElement("li");
    item.className = `vf-${finding.level}`;
    item.textContent = finding.text;
    list.appendChild(item);
  }
}

function makeCell(content, wraps) {
  const td = document.createElement("td");
  td.textContent = content ?? "";
  if (wraps) td.className = "cell-wrap";
  return td;
}

function makeViewButton(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "row-view-button";
  button.textContent = "View";
  button.setAttribute("aria-label", `View ${label}`);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    onClick();
  });
  return button;
}

const TABLE_COLUMNS = {
  rules: ["ID", "Actor", "Modality", "Do", "Condition", "Branch", "Line"],
  conditions: ["ID", "Subject", "Operator", "Value", "Used by"],
  information: ["ID", "Kind", "Text", "Line"],
  issues: ["ID", "Kind", "Description", "Items"],
  ontology: ["ID", "Label", "Definition", "Evidence"],
};

// Column indexes holding long free text; every other column stays on one line.
const WRAP_COLUMNS = {
  rules: [3, 4],
  conditions: [1, 3, 4],
  information: [2],
  issues: [2, 3],
  ontology: [2, 3],
};

function rowSearchText(kind, row) {
  switch (kind) {
    case "rules":
      return [row.id, row.actor, row.modality, row.do, row.conditionText, row.branch].join(" ");
    case "conditions":
      return [row.id, row.subject, row.operator, String(row.value), ...row.usedBy].join(" ");
    case "information":
      return [row.id, row.kind, row.text].join(" ");
    case "issues":
      return [row.id, row.kind, row.description, ...row.itemIds].join(" ");
    case "ontology":
      return [row.id, row.label, row.definition, ...row.evidence].join(" ");
    default:
      return row.id ?? "";
  }
}

function buildRowCells(kind, row) {
  switch (kind) {
    case "rules":
      return [row.id, row.actor, row.modality, row.do, row.conditionText, row.branch, Number.isFinite(row.line) ? row.line : ""];
    case "conditions":
      return [row.id, row.subject, row.operator, String(row.value), row.usedBy.join(", ")];
    case "information":
      return [row.id, row.kind, row.text, Number.isFinite(row.line) ? row.line : ""];
    case "issues":
      return [row.id, row.kind, row.description, row.itemIds.join(", ")];
    case "ontology":
      return [row.id, row.label, row.definition, row.evidence.join(", ")];
    default:
      return [];
  }
}

/** Render all five side tables. onRowSelect(kind, row) is called from the per-row View button. */
function renderTables(panelEls, model, { onRowSelect }) {
  for (const [kind, columns] of Object.entries(TABLE_COLUMNS)) {
    const panel = panelEls[kind];
    panel.innerHTML = "";
    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    for (const column of columns) {
      const th = document.createElement("th");
      th.textContent = column;
      headRow.appendChild(th);
    }
    headRow.appendChild(document.createElement("th"));
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (const row of model.tables[kind]) {
      const tr = document.createElement("tr");
      tr.dataset.id = row.id;
      tr.dataset.search = rowSearchText(kind, row).toLowerCase();
      if (row.hasIssue) tr.classList.add("has-issue");
      if (row.hasError) tr.classList.add("has-error");
      buildRowCells(kind, row).forEach((value, index) => {
        tr.appendChild(makeCell(value, WRAP_COLUMNS[kind].includes(index)));
      });
      const actionCell = document.createElement("td");
      actionCell.appendChild(makeViewButton(row.id, () => onRowSelect(kind, row)));
      tr.appendChild(actionCell);
      tr.addEventListener("click", () => onRowSelect(kind, row));
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    panel.appendChild(table);
  }
}

/** Dim table rows whose precomputed search text does not contain the query. */
function filterTables(panelEls, query) {
  const normalized = query.trim().toLowerCase();
  for (const panel of Object.values(panelEls)) {
    panel.querySelectorAll("tbody tr").forEach((row) => {
      const matches = !normalized || row.dataset.search.includes(normalized);
      row.classList.toggle("is-dimmed", !matches);
    });
  }
}

const TREE_OP_LABELS = { any: "ANY of", all: "ALL of", not: "NOT" };

/** Nested, collapsible tree for a condition expression of any depth; leaves select the condition row. */
function renderConditionTree(tree, onSelectCondition) {
  const list = document.createElement("ul");
  list.className = "cond-tree";
  const build = (node) => {
    const item = document.createElement("li");
    if (node.type === "leaf") {
      const leaf = document.createElement(node.id && !node.broken ? "button" : "span");
      leaf.className = `cond-leaf${node.broken ? " is-broken" : ""}`;
      leaf.textContent = node.text;
      if (leaf.tagName === "BUTTON") {
        leaf.type = "button";
        leaf.title = node.id;
        leaf.addEventListener("click", () => onSelectCondition?.(node.id));
      }
      item.appendChild(leaf);
      return item;
    }
    const details = document.createElement("details");
    details.open = true;
    const summary = document.createElement("summary");
    const badge = document.createElement("span");
    badge.className = `cond-op cond-op-${node.type}`;
    badge.textContent = TREE_OP_LABELS[node.type];
    summary.appendChild(badge);
    if (node.type !== "not") {
      const count = document.createElement("span");
      count.className = "cond-count";
      count.textContent = `${node.children.length}`;
      summary.appendChild(count);
    }
    details.appendChild(summary);
    const children = document.createElement("ul");
    for (const child of node.children) children.appendChild(build(child));
    details.appendChild(children);
    item.appendChild(details);
    return item;
  };
  list.appendChild(build(tree));
  return list;
}

// Appends a <dt>/<dd> pair to a definition list, skipping falsy values; `value` may be a string or a DOM Node (e.g. the rendered condition tree).
function appendDlEntry(dl, term, value) {
  if (!value) return;
  const dt = document.createElement("dt");
  dt.textContent = term;
  const dd = document.createElement("dd");
  if (value instanceof Node) dd.appendChild(value);
  else dd.textContent = value;
  dl.appendChild(dt);
  dl.appendChild(dd);
}

function describeNodeDetail(node, handlers = {}) {
  const dl = document.createElement("dl");
  const addEntry = (term, value) => appendDlEntry(dl, term, value);
  addEntry("ID", node.id);
  addEntry("Kind", node.kind);
  if (node.kind === "rule") {
    addEntry("Actor", node.actor);
    addEntry("Modality", node.modality);
    addEntry("Do", node.record.action?.do);
    addEntry(
      "Condition",
      node.conditionTree && node.conditionTree.type !== "leaf"
        ? renderConditionTree(node.conditionTree, handlers.onSelectCondition)
        : node.conditionText
    );
    addEntry("Branch", node.branch);
  } else if (node.kind === "information") {
    addEntry("Information kind", node.infoKind);
    addEntry("Text", node.record.text);
  }
  if (node.originalLines?.length) {
    addEntry("Original line(s)", node.originalLines.map((l) => `${l.line}: ${l.text}`).join("\n"));
  }
  if (node.issueIds.length) addEntry("Flagged by issues", node.issueIds.join(", "));
  if (node.relationIds.length) addEntry("Relations", node.relationIds.join(", "));
  return dl;
}

function showNodeDetail(detailEls, node, handlers) {
  detailEls.content.innerHTML = "";
  detailEls.content.appendChild(describeNodeDetail(node, handlers));
  detailEls.panel.hidden = false;
}

/** Detail for a conditional edge (opened from its label): endpoints, branch and the full condition tree. */
function showEdgeDetail(detailEls, edge, handlers) {
  const dl = document.createElement("dl");
  const addEntry = (term, value) => appendDlEntry(dl, term, value);
  addEntry("Relation", edge.id);
  addEntry("From → To", `${edge.from} → ${edge.to}`);
  addEntry("Branch", edge.branch);
  if (edge.conditionTree) addEntry("Condition", renderConditionTree(edge.conditionTree, handlers?.onSelectCondition));
  detailEls.content.innerHTML = "";
  detailEls.content.appendChild(dl);
  detailEls.panel.hidden = false;
}

function describeRowDetail(kind, row) {
  const dl = document.createElement("dl");
  const addEntry = (term, value) => appendDlEntry(dl, term, value);
  addEntry("ID", row.id);
  switch (kind) {
    case "conditions":
      addEntry("Subject", row.subject);
      addEntry("Operator", row.operator);
      addEntry("Value", String(row.value));
      addEntry("Used by", row.usedBy.join(", "));
      break;
    case "issues":
      addEntry("Kind", row.kind);
      addEntry("Description", row.description);
      addEntry("Linked items", row.itemIds.join(", "));
      break;
    case "ontology":
      addEntry("Label", row.label);
      addEntry("Definition", row.definition);
      addEntry("Subclass of", row.subclassOf);
      addEntry("Evidence (information ids)", row.evidence.join(", "));
      break;
    default:
      break;
  }
  return dl;
}

/** Show detail for a table row that is not itself a graph node (condition/issue/ontology). */
function showRowDetail(detailEls, kind, row) {
  detailEls.content.innerHTML = "";
  detailEls.content.appendChild(describeRowDetail(kind, row));
  detailEls.panel.hidden = false;
}

function hideDetail(detailEls) {
  detailEls.panel.hidden = true;
  detailEls.content.innerHTML = "";
}

/** Pan the graph so the given node is centred. */
function scrollNodeIntoView(svgEl, nodeId) {
  const group = svgEl.querySelector(`.node-group[data-node-id="${CSS.escape(nodeId)}"]`);
  if (group) activePanZoom?.centerOnElement(group);
}

/** Pan the graph so the given edge (its condition label when it has one) is centred. */
function scrollEdgeIntoView(svgEl, edgeId) {
  const group = svgEl.querySelector(`.edge-group[data-edge-id="${CSS.escape(edgeId)}"]`);
  const target = group?.querySelector(".edge-label-group") ?? group;
  if (target) activePanZoom?.centerOnElement(target);
}

const MIN_ZOOM = 0.15;
const MAX_ZOOM = 2;
const VIEW_PADDING = 24;
const DRAG_THRESHOLD = 4;
const DOT_SPACING = 24;
let activePanZoom = null;

/** Drag-to-pan and wheel-to-zoom for the graph pane; content lives in the svg's .viewport group. */
function createPanZoom(paneEl, svgEl) {
  const view = { x: VIEW_PADDING, y: VIEW_PADDING, k: 1 };
  let content = { width: 0, height: 0 };
  let animationFrame = null;
  let press = null;
  let dragging = false;
  let suppressClick = false;

  const clampZoom = (k) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, k));

  function apply() {
    svgEl.querySelector(".viewport")?.setAttribute("transform", `translate(${view.x},${view.y}) scale(${view.k})`);
    paneEl.style.backgroundPosition = `${view.x}px ${view.y}px, 0 0`;
    paneEl.style.backgroundSize = `${DOT_SPACING * view.k}px ${DOT_SPACING * view.k}px, auto`;
  }

  function stopAnimation() {
    if (animationFrame !== null) cancelAnimationFrame(animationFrame);
    animationFrame = null;
  }

  function animateTo(target) {
    stopAnimation();
    const from = { ...view };
    const started = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - started) / 250);
      const eased = 1 - (1 - t) ** 3;
      view.x = from.x + (target.x - from.x) * eased;
      view.y = from.y + (target.y - from.y) * eased;
      view.k = from.k + (target.k - from.k) * eased;
      apply();
      animationFrame = t < 1 ? requestAnimationFrame(step) : null;
    };
    animationFrame = requestAnimationFrame(step);
  }

  function zoomAt(factor, cx, cy) {
    const k = clampZoom(view.k * factor);
    view.x = cx - ((cx - view.x) * k) / view.k;
    view.y = cy - ((cy - view.y) * k) / view.k;
    view.k = k;
    apply();
  }

  paneEl.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    stopAnimation();
    press = { x: event.clientX, y: event.clientY, viewX: view.x, viewY: view.y, pointerId: event.pointerId };
  });

  paneEl.addEventListener("pointermove", (event) => {
    if (!press || event.pointerId !== press.pointerId) return;
    const dx = event.clientX - press.x;
    const dy = event.clientY - press.y;
    if (!dragging) {
      if (Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
      dragging = true;
      // Capturing only after the threshold keeps plain clicks targeted at the node under the cursor.
      paneEl.setPointerCapture(event.pointerId);
      paneEl.classList.add("is-panning");
    }
    view.x = press.viewX + dx;
    view.y = press.viewY + dy;
    apply();
  });

  const endPress = (event) => {
    if (!press || event.pointerId !== press.pointerId) return;
    if (dragging) {
      suppressClick = true;
      setTimeout(() => {
        suppressClick = false;
      }, 0);
      paneEl.classList.remove("is-panning");
    }
    dragging = false;
    press = null;
  };
  paneEl.addEventListener("pointerup", endPress);
  paneEl.addEventListener("pointercancel", endPress);

  paneEl.addEventListener(
    "click",
    (event) => {
      if (!suppressClick) return;
      event.stopImmediatePropagation();
      event.preventDefault();
    },
    true
  );

  paneEl.addEventListener(
    "wheel",
    (event) => {
      event.preventDefault();
      stopAnimation();
      const rect = paneEl.getBoundingClientRect();
      const sensitivity = event.ctrlKey ? 0.01 : 0.0015;
      zoomAt(Math.exp(-event.deltaY * sensitivity), event.clientX - rect.left, event.clientY - rect.top);
    },
    { passive: false }
  );

  const controller = {
    setContent(size) {
      content = size;
    },
    reset() {
      stopAnimation();
      Object.assign(view, { x: VIEW_PADDING, y: VIEW_PADDING, k: 1 });
      apply();
    },
    fit(animate = true) {
      const width = paneEl.clientWidth;
      const height = paneEl.clientHeight;
      if (!content.width || !content.height || !width || !height) return;
      const k = clampZoom(Math.min(1, (width - 2 * VIEW_PADDING) / content.width, (height - 2 * VIEW_PADDING) / content.height));
      const target = { k, x: (width - content.width * k) / 2, y: Math.max(VIEW_PADDING, (height - content.height * k) / 2) };
      if (animate) {
        animateTo(target);
        return;
      }
      stopAnimation();
      Object.assign(view, target);
      apply();
    },
    zoomBy(factor) {
      stopAnimation();
      zoomAt(factor, paneEl.clientWidth / 2, paneEl.clientHeight / 2);
    },
    centerOnElement(element) {
      const box = element.getBBox();
      animateTo({
        k: view.k,
        x: paneEl.clientWidth / 2 - (box.x + box.width / 2) * view.k,
        y: paneEl.clientHeight / 2 - (box.y + box.height / 2) * view.k,
      });
    },
  };
  activePanZoom = controller;
  return controller;
}

/** Remove the selected-row marker from every table. */
function clearTableSelection(panelEls) {
  for (const panel of Object.values(panelEls)) {
    panel.querySelectorAll("tr.is-selected").forEach((row) => {
      row.classList.remove("is-selected");
      row.removeAttribute("aria-selected");
    });
  }
}

/** Mark one row as selected and scroll it into view; its tab must already be visible. */
function selectTableRow(panelEls, kind, id, block = "center") {
  clearTableSelection(panelEls);
  const row = panelEls[kind]?.querySelector(`tr[data-id="${CSS.escape(id)}"]`);
  if (!row) return;
  row.classList.add("is-selected");
  row.setAttribute("aria-selected", "true");
  row.scrollIntoView({ behavior: "smooth", block });
}

window.NCViewer = window.NCViewer || {};
window.NCViewer.render = {
  renderGraph,
  highlightGraph,
  filterGraph,
  renderManifestSummary,
  renderFindings,
  renderTables,
  filterTables,
  showNodeDetail,
  showEdgeDetail,
  showRowDetail,
  hideDetail,
  scrollNodeIntoView,
  scrollEdgeIntoView,
  createPanZoom,
  selectTableRow,
  clearTableSelection,
};
})();
