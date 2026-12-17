// Domain logic: referential validation, cycle handling, and grouped layered layout. No DOM access.
(function () {
const ROW_HEIGHT = 150;
const COLUMN_WIDTH = 170;
const MARGIN = 40;
// Keep in sync with NODE_WIDTH / NODE_HEIGHT in render.js.
const NODE_WIDTH = 128;
const NODE_HEIGHT = 104;
const LANE_COUNT = 4;
const LANE_GAP = 130;
const BLOCK_GAP = 16;
// Information cards stack in one side column left of the rule flow; their links run through the gutter between.
const INFO_PITCH = NODE_HEIGHT + 10;
const SIDE_GUTTER = 36;
// Sibling centres in a fork are this many columns apart; MIN_GAP is the closest two nodes in one row may get.
const BRANCH_SPACING = 1.05;
const MIN_GAP = 1.05;
const SECTION_GAP = 120;
const SECTION_TITLE_HEIGHT = 34;
const SUBTITLE_HEIGHT = 26;
const SUBTITLE_GAP = 14;
const ISOLATED_ROW_HEIGHT = 130;
const ISOLATED_COLUMNS = 2;

function minLine(originalLine) {
  if (!originalLine) return Number.POSITIVE_INFINITY;
  const lines = Object.keys(originalLine)
    .map(Number)
    .filter((n) => !Number.isNaN(n));
  return lines.length ? Math.min(...lines) : Number.POSITIVE_INFINITY;
}

function originalLineText(originalLine) {
  if (!originalLine) return [];
  return Object.keys(originalLine)
    .map(Number)
    .filter((n) => !Number.isNaN(n))
    .sort((a, b) => a - b)
    .map((line) => ({ line, text: originalLine[String(line)] }));
}

// yes/no keep fixed green/red; any other branch value gets the next palette slot (c0..c5) in first-seen order.
const BRANCH_PALETTE_SIZE = 6;

function createBranchClassifier() {
  const assigned = new Map();
  return (branch) => {
    if (!branch) return null;
    const key = String(branch).trim().toLowerCase();
    if (key === "yes" || key === "no") return key;
    if (!assigned.has(key)) assigned.set(key, `c${assigned.size % BRANCH_PALETTE_SIZE}`);
    return assigned.get(key);
  };
}

function conditionSentence(condition) {
  if (!condition) return null;
  const valueText = typeof condition.value === "string" ? `"${condition.value}"` : String(condition.value);
  return `${condition.subject} ${condition.operator} ${valueText}`;
}

// A rule/relation condition is either a plain condition_id string or a compound
// {any:[...]} / {all:[...]} / {not: ...} expression that nests the same shapes.
function describeConditionExpr(expr, conditionsById) {
  if (typeof expr === "string") {
    const condition = conditionsById.get(expr);
    if (!condition) return { text: `⚠ ${expr}`, ids: [expr], brokenIds: [expr] };
    return { text: conditionSentence(condition), ids: [expr], brokenIds: [] };
  }
  if (expr && typeof expr === "object") {
    if ("not" in expr) {
      const inner = describeConditionExpr(expr.not, conditionsById);
      return { text: `NOT (${inner.text})`, ids: inner.ids, brokenIds: inner.brokenIds };
    }
    const operator = Array.isArray(expr.any) ? "OR" : Array.isArray(expr.all) ? "AND" : null;
    if (operator) {
      const parts = (expr.any ?? expr.all).map((sub) => describeConditionExpr(sub, conditionsById));
      const text = parts.length > 1 ? `(${parts.map((p) => p.text).join(` ${operator} `)})` : parts[0]?.text ?? "";
      return { text, ids: parts.flatMap((p) => p.ids), brokenIds: parts.flatMap((p) => p.brokenIds) };
    }
  }
  return { text: "⚠ unsupported condition shape", ids: [], brokenIds: ["<unsupported>"] };
}

// Structured twin of describeConditionExpr for the detail panel: groups {type: any|all|not, children} and leaves {type: "leaf", id, text, broken}.
function buildConditionTree(expr, conditionsById) {
  if (typeof expr === "string") {
    const condition = conditionsById.get(expr);
    return condition
      ? { type: "leaf", id: expr, text: conditionSentence(condition), broken: false }
      : { type: "leaf", id: expr, text: `⚠ ${expr} (unknown condition)`, broken: true };
  }
  if (expr && typeof expr === "object") {
    if ("not" in expr) return { type: "not", children: [buildConditionTree(expr.not, conditionsById)] };
    const type = Array.isArray(expr.any) ? "any" : Array.isArray(expr.all) ? "all" : null;
    if (type) return { type, children: (expr.any ?? expr.all).map((sub) => buildConditionTree(sub, conditionsById)) };
  }
  return { type: "leaf", id: null, text: "⚠ unsupported condition shape", broken: true };
}

function conditionExprContainsId(expr, conditionId) {
  if (typeof expr === "string") return expr === conditionId;
  if (expr && typeof expr === "object") {
    if ("not" in expr) return conditionExprContainsId(expr.not, conditionId);
    const list = expr.any ?? expr.all;
    if (Array.isArray(list)) return list.some((sub) => conditionExprContainsId(sub, conditionId));
  }
  return false;
}

/** Build the renderable graph + table model from a loaded dataset. */
function buildGraphModel(dataset) {
  // validation (core/validate.js) decides what is an error / warning; the model only turns its ids into marks on nodes, edges and rows
  const findings = validateDataset(dataset);
  const errorIds = new Set(findings.filter((f) => f.level === "error").flatMap((f) => f.ids));
  const rules = dataset.rules?.rules ?? [];
  const conditions = dataset.conditions?.conditions ?? [];
  const information = dataset.information?.information ?? [];
  const relations = dataset.relations?.relations ?? [];
  const issues = dataset.issues?.issues ?? [];
  const concepts = dataset.ontology?.concepts ?? [];

  const conditionsById = new Map(conditions.map((c) => [c.condition_id, c]));
  const nodes = new Map();

  for (const rule of rules) {
    nodes.set(rule.rule_id, {
      id: rule.rule_id,
      kind: "rule",
      record: rule,
      minLine: minLine(rule.original_line),
      issueIds: [],
      relationIds: [],
    });
  }
  for (const info of information) {
    nodes.set(info.information_id, {
      id: info.information_id,
      kind: "information",
      record: info,
      minLine: minLine(info.original_line),
      issueIds: [],
      relationIds: [],
    });
  }

  function ensureNode(id) {
    if (!nodes.has(id)) {
      nodes.set(id, {
        id,
        kind: "missing",
        record: null,
        minLine: Number.POSITIVE_INFINITY,
        issueIds: [],
        relationIds: [],
      });
    }
    return nodes.get(id);
  }

  const edges = [];
  const branchClassOf = createBranchClassifier();
  for (const relation of relations) {
    const fromNode = ensureNode(relation.from);
    const toNode = ensureNode(relation.to);
    fromNode.relationIds.push(relation.relation_id);
    toNode.relationIds.push(relation.relation_id);

    let conditionText = null;
    let conditionIds = [];
    let conditionBroken = false;
    if (relation.via_condition) {
      const described = describeConditionExpr(relation.via_condition, conditionsById);
      conditionText = described.text;
      conditionIds = described.ids;
      conditionBroken = described.brokenIds.length > 0;
    }

    edges.push({
      id: relation.relation_id,
      type: relation.type,
      from: relation.from,
      to: relation.to,
      conditionText,
      conditionIds,
      conditionBroken,
      conditionTree: relation.via_condition ? buildConditionTree(relation.via_condition, conditionsById) : null,
      branch: relation.branch ?? null,
      branchClass: branchClassOf(relation.branch),
      isInfo: false,
      primary: false,
      broken: fromNode.kind === "missing" || toNode.kind === "missing",
      cycle: false,
      hasError: errorIds.has(relation.relation_id),
      record: relation,
    });
  }

  // Information nodes whose every relation points at a rule are "side" nodes: they sit beside the rule flow
  // instead of taking part in layering, and their links are drawn as light info links.
  const sideCandidates = new Set([...nodes.values()].filter((n) => n.kind === "information").map((n) => n.id));
  for (const edge of edges) {
    if (nodes.get(edge.to).kind !== "rule") sideCandidates.delete(edge.from);
    sideCandidates.delete(edge.to);
  }
  for (const id of sideCandidates) nodes.get(id).side = true;
  const infoEdgesByNode = new Map();
  for (const edge of edges) {
    if (!sideCandidates.has(edge.from)) continue;
    edge.isInfo = true;
    if (!infoEdgesByNode.has(edge.from)) infoEdgesByNode.set(edge.from, []);
    infoEdgesByNode.get(edge.from).push(edge);
  }

  for (const issue of issues) {
    for (const itemId of issue.item_ids ?? []) {
      const node = nodes.get(itemId);
      if (node) node.issueIds.push(issue.issue_id);
    }
  }

  // Detect cycles with DFS; back-edges are kept on the graph but excluded from layering.
  const adjacency = new Map([...nodes.keys()].map((id) => [id, []]));
  for (const edge of edges) {
    if (!edge.isInfo) adjacency.get(edge.from).push(edge);
  }
  const UNVISITED = 0;
  const IN_PROGRESS = 1;
  const DONE = 2;
  const state = new Map([...nodes.keys()].map((id) => [id, UNVISITED]));
  const acyclicEdges = [];

  function visit(nodeId) {
    state.set(nodeId, IN_PROGRESS);
    for (const edge of adjacency.get(nodeId)) {
      const targetState = state.get(edge.to);
      if (targetState === IN_PROGRESS) {
        edge.cycle = true;
        continue;
      }
      acyclicEdges.push(edge);
      if (targetState === UNVISITED) {
        visit(edge.to);
      }
    }
    state.set(nodeId, DONE);
  }
  for (const nodeId of nodes.keys()) {
    if (state.get(nodeId) === UNVISITED) visit(nodeId);
  }

  // Longest-path layering over the acyclic edge subset via Kahn's algorithm.
  const indegree = new Map([...nodes.keys()].map((id) => [id, 0]));
  const outgoing = new Map([...nodes.keys()].map((id) => [id, []]));
  for (const edge of acyclicEdges) {
    indegree.set(edge.to, indegree.get(edge.to) + 1);
    outgoing.get(edge.from).push(edge.to);
  }
  const layer = new Map([...nodes.keys()].map((id) => [id, 0]));
  const queue = [...nodes.keys()].filter((id) => indegree.get(id) === 0);
  const workingIndegree = new Map(indegree);
  while (queue.length > 0) {
    const nodeId = queue.shift();
    for (const next of outgoing.get(nodeId)) {
      layer.set(next, Math.max(layer.get(next), layer.get(nodeId) + 1));
      workingIndegree.set(next, workingIndegree.get(next) - 1);
      if (workingIndegree.get(next) === 0) queue.push(next);
    }
  }

  for (const [id, node] of nodes) {
    node.layer = layer.get(id);
    node.hasError = errorIds.has(id);
  }

  // Connected components over all edges (cycle edges included) keep related nodes together.
  const parentOf = new Map([...nodes.keys()].map((id) => [id, id]));
  const rootOf = (id) => {
    let root = id;
    while (parentOf.get(root) !== root) root = parentOf.get(root);
    parentOf.set(id, root);
    return root;
  };
  for (const edge of edges) {
    parentOf.set(rootOf(edge.from), rootOf(edge.to));
  }
  const components = new Map();
  for (const node of nodes.values()) {
    const root = rootOf(node.id);
    if (!components.has(root)) components.set(root, []);
    components.get(root).push(node);
  }

  const byLine = (a, b) => a.minLine - b.minLine || a.id.localeCompare(b.id);
  const infoRight = COLUMN_WIDTH / 2 + NODE_WIDTH / 2;
  const ruleLeft = COLUMN_WIDTH + SIDE_GUTTER + COLUMN_WIDTH / 2 - NODE_WIDTH / 2;
  const blocks = [];
  const isolated = [];
  for (const members of components.values()) {
    if (members.length === 1) {
      isolated.push(members[0]);
      continue;
    }
    const sideNodes = members.filter((node) => node.side);
    const flowNodes = members.filter((node) => !node.side);

    // Rules form the vertical flow; each side info card sits on the row of its first (topmost) target.
    const layers = new Map();
    for (const node of flowNodes) {
      if (!layers.has(node.layer)) layers.set(node.layer, []);
      layers.get(node.layer).push(node);
    }
    let rows = 0;
    for (const layerIndex of layers.keys()) rows = Math.max(rows, layerIndex + 1);

    // Tree layout: a lone child sits straight below its parent; several children spread evenly under it.
    // Each node hangs under its deepest parent so a merge node still lands below all of its parents.
    const flowIds = new Set(flowNodes.map((node) => node.id));
    const incoming = new Map();
    for (const edge of acyclicEdges) {
      if (!flowIds.has(edge.from) || !flowIds.has(edge.to)) continue;
      if (!incoming.has(edge.to)) incoming.set(edge.to, []);
      incoming.get(edge.to).push(edge);
    }
    const branchRank = (edge) => (edge.branch === "yes" ? 0 : 1);
    const childrenOf = new Map(flowNodes.map((node) => [node.id, []]));
    const roots = [];
    for (const node of flowNodes) {
      const parents = (incoming.get(node.id) ?? []).map((edge) => ({ edge, parent: nodes.get(edge.from) }));
      if (parents.length === 0) {
        roots.push(node);
        continue;
      }
      parents.sort((x, y) => y.parent.layer - x.parent.layer || byLine(x.parent, y.parent));
      childrenOf.get(parents[0].parent.id).push({ node, edge: parents[0].edge });
    }
    roots.sort(byLine);
    // Contour tidy tree. A contour maps a row (layer) to the left/right extent of node centres, relative to the subtree root.
    // Siblings sit BRANCH_SPACING apart, and are pushed further only when a row of their subtrees would come closer than MIN_GAP.
    function placeSide(contours, minGap, minStep) {
      const merged = new Map();
      const offsets = [];
      contours.forEach((contour, index) => {
        let offset = index === 0 ? 0 : offsets[index - 1] + minStep;
        for (const [row, extent] of contour) {
          if (merged.has(row)) offset = Math.max(offset, merged.get(row).r - extent.l + minGap);
        }
        offsets.push(offset);
        for (const [row, extent] of contour) {
          const shifted = { l: extent.l + offset, r: extent.r + offset };
          const existing = merged.get(row);
          merged.set(row, existing ? { l: Math.min(existing.l, shifted.l), r: Math.max(existing.r, shifted.r) } : shifted);
        }
      });
      return { offsets, merged };
    }
    function layoutSubtree(node) {
      const kids = childrenOf.get(node.id).sort((x, y) => branchRank(x.edge) - branchRank(y.edge) || byLine(x.node, y.node));
      const contour = new Map([[node.layer, { l: 0, r: 0 }]]);
      node.kids = kids.map((kid) => kid.node);
      if (kids.length === 0) return contour;
      const childContours = kids.map((kid) => layoutSubtree(kid.node));
      const { offsets, merged } = placeSide(childContours, MIN_GAP, BRANCH_SPACING);
      const centre = (offsets[0] + offsets[offsets.length - 1]) / 2;
      kids.forEach((kid, index) => {
        kid.node.rel = offsets[index] - centre;
      });
      for (const [row, extent] of merged) contour.set(row, { l: extent.l - centre, r: extent.r - centre });
      return contour;
    }
    const rootContours = roots.map(layoutSubtree);
    const rootPlacement = placeSide(rootContours, MIN_GAP, MIN_GAP);
    roots.forEach((root, index) => {
      root.rel = rootPlacement.offsets[index];
    });
    let minCol = Number.POSITIVE_INFINITY;
    let maxCol = Number.NEGATIVE_INFINITY;
    const assignColumns = (node, parentCol) => {
      node.col = parentCol + node.rel;
      minCol = Math.min(minCol, node.col);
      maxCol = Math.max(maxCol, node.col);
      node.kids.forEach((kid) => assignColumns(kid, node.col));
    };
    roots.forEach((root) => assignColumns(root, 0));
    for (const node of flowNodes) node.col += 0.5 - minCol;
    const columns = Math.max(maxCol - minCol + 1, 1);

    const sideByRow = new Map();
    const blockInfoEdges = [];
    for (const node of sideNodes) {
      const targets = infoEdgesByNode
        .get(node.id)
        .slice()
        .sort((a, b) => {
          const left = nodes.get(a.to);
          const right = nodes.get(b.to);
          return left.layer - right.layer || byLine(left, right);
        });
      targets[0].primary = true;
      node.sideRow = nodes.get(targets[0].to).layer;
      blockInfoEdges.push(...targets);
      if (!sideByRow.has(node.sideRow)) sideByRow.set(node.sideRow, []);
      sideByRow.get(node.sideRow).push(node);
    }

    const rowTops = [];
    let height = 0;
    for (let row = 0; row < rows; row += 1) {
      const stack = sideByRow.get(row) ?? [];
      stack.sort(byLine);
      const rowHeight = Math.max(ROW_HEIGHT, stack.length * INFO_PITCH);
      rowTops.push(height);
      stack.forEach((node, index) => {
        node.localX = COLUMN_WIDTH / 2;
        node.localY = height + (rowHeight - stack.length * INFO_PITCH) / 2 + index * INFO_PITCH + INFO_PITCH / 2;
      });
      for (const node of layers.get(row) ?? []) {
        node.localX = (sideNodes.length > 0 ? COLUMN_WIDTH + SIDE_GUTTER : 0) + node.col * COLUMN_WIDTH;
        node.localY = height + rowHeight / 2;
      }
      height += rowHeight;
    }
    const width = (sideNodes.length > 0 ? COLUMN_WIDTH + SIDE_GUTTER : 0) + columns * COLUMN_WIDTH;
    blocks.push({
      members,
      width,
      height,
      infoEdges: blockInfoEdges,
      firstLine: Math.min(...members.map((node) => node.minLine)),
    });
  }
  blocks.sort((a, b) => a.firstLine - b.firstLine);
  isolated.sort(byLine);

  // Waterfall packing: each block goes into the currently shortest lane, in policy order.
  const lanes = Array.from({ length: LANE_COUNT }, () => ({ bottom: MARGIN + SECTION_TITLE_HEIGHT, width: COLUMN_WIDTH, placements: [] }));
  for (const block of blocks) {
    const lane = lanes.reduce((shortest, candidate) => (candidate.bottom < shortest.bottom ? candidate : shortest));
    lane.placements.push({ block, originY: lane.bottom });
    lane.bottom += block.height + BLOCK_GAP;
    lane.width = Math.max(lane.width, block.width);
  }
  // Each lane is only as wide as its own widest block.
  let laneX = MARGIN;
  for (const lane of lanes) {
    if (lane.placements.length === 0) continue;
    for (const { block, originY } of lane.placements) {
      for (const node of block.members) {
        node.x = laneX + node.localX;
        node.y = originY + node.localY;
      }
      // Spread parallel info links across the gutter so their vertical runs do not overlap.
      const gutterX = laneX + (infoRight + ruleLeft) / 2;
      block.infoEdges.forEach((edge, index) => {
        edge.gutterX = gutterX + ((index % 7) - 3) * 4;
      });
    }
    laneX += lane.width + LANE_GAP;
  }

  // Unconnected nodes form one more fixed-width lane to the right of the connected lanes.
  const sections = [];
  let dividerX = null;
  if (blocks.length > 0) {
    const connectedCount = blocks.reduce((total, block) => total + block.members.length, 0);
    sections.push({
      level: "title",
      title: `Connected (${connectedCount} nodes, ${blocks.length} flows)`,
      x: MARGIN,
      y: MARGIN,
    });
  }
  if (isolated.length > 0) {
    const sectionX = blocks.length > 0 ? laneX - LANE_GAP + SECTION_GAP : MARGIN;
    if (blocks.length > 0) dividerX = sectionX - SECTION_GAP / 2;
    sections.push({ level: "title", title: `Unconnected (${isolated.length} nodes)`, x: sectionX, y: MARGIN });
    const groups = [
      ["Rules", isolated.filter((node) => node.kind === "rule")],
      ["Information", isolated.filter((node) => node.kind === "information")],
      ["Missing references", isolated.filter((node) => node.kind === "missing")],
    ].filter(([, members]) => members.length > 0);
    let cursorY = MARGIN + SECTION_TITLE_HEIGHT;
    for (const [label, members] of groups) {
      sections.push({ level: "subtitle", title: `${label} (${members.length})`, x: sectionX, y: cursorY });
      cursorY += SUBTITLE_HEIGHT;
      members.forEach((node, index) => {
        node.x = sectionX + (index % ISOLATED_COLUMNS) * COLUMN_WIDTH + COLUMN_WIDTH / 2;
        node.y = cursorY + Math.floor(index / ISOLATED_COLUMNS) * ISOLATED_ROW_HEIGHT + ISOLATED_ROW_HEIGHT / 2;
      });
      cursorY += Math.ceil(members.length / ISOLATED_COLUMNS) * ISOLATED_ROW_HEIGHT + SUBTITLE_GAP;
    }
  }

  let maxX = 0;
  let maxY = 0;
  for (const node of nodes.values()) {
    maxX = Math.max(maxX, node.x + NODE_WIDTH / 2);
    maxY = Math.max(maxY, node.y + NODE_HEIGHT / 2);
  }
  const width = maxX + MARGIN;
  const height = maxY + MARGIN;
  const dividers = dividerX === null ? [] : [{ x: dividerX, y1: MARGIN, y2: maxY }];

  for (const node of nodes.values()) {
    if (node.kind === "rule") {
      const rule = node.record;
      const described = rule.condition ? describeConditionExpr(rule.condition, conditionsById) : null;
      node.label = rule.action?.do ?? rule.rule_id;
      node.actor = rule.action?.actor ?? null;
      node.modality = rule.action?.modality ?? null;
      node.conditionText = described ? described.text : null;
      node.conditionTree = rule.condition ? buildConditionTree(rule.condition, conditionsById) : null;
      node.conditionBroken = Boolean(described) && described.brokenIds.length > 0;
      node.branch = rule.branch ?? null;
      node.originalLines = originalLineText(rule.original_line);
    } else if (node.kind === "information") {
      const info = node.record;
      node.label = info.text ?? info.information_id;
      node.infoKind = info.kind ?? null;
      node.originalLines = originalLineText(info.original_line);
    } else {
      node.label = `⚠ missing: ${node.id}`;
    }
  }

  const rulesTable = rules.map((rule) => ({
    id: rule.rule_id,
    actor: rule.action?.actor ?? "",
    modality: rule.action?.modality ?? "",
    do: rule.action?.do ?? "",
    conditionText: nodes.get(rule.rule_id)?.conditionText ?? "",
    branch: rule.branch ?? "",
    line: minLine(rule.original_line),
    hasIssue: (nodes.get(rule.rule_id)?.issueIds.length ?? 0) > 0,
    hasError: errorIds.has(rule.rule_id),
  }));

  const conditionsTable = conditions.map((condition) => {
    const usedByRuleIds = rules
      .filter((r) => r.condition && conditionExprContainsId(r.condition, condition.condition_id))
      .map((r) => r.rule_id);
    const usedByRelations = relations.filter(
      (r) => r.via_condition && conditionExprContainsId(r.via_condition, condition.condition_id)
    );
    const usedByNodeIds = new Set(usedByRuleIds);
    for (const relation of usedByRelations) {
      usedByNodeIds.add(relation.from);
      usedByNodeIds.add(relation.to);
    }
    return {
      id: condition.condition_id,
      subject: condition.subject,
      operator: condition.operator,
      value: condition.value,
      usedBy: [...usedByRuleIds, ...usedByRelations.map((r) => r.relation_id)],
      usedByNodeIds: [...usedByNodeIds],
      usedByEdgeIds: usedByRelations.map((r) => r.relation_id),
      hasError: errorIds.has(condition.condition_id),
    };
  });

  const informationTable = information.map((info) => ({
    id: info.information_id,
    kind: info.kind ?? "",
    text: info.text ?? "",
    line: minLine(info.original_line),
    hasIssue: (nodes.get(info.information_id)?.issueIds.length ?? 0) > 0,
    hasError: errorIds.has(info.information_id),
  }));

  // validation findings come first, then the issues from issues.json
  const validationRows = findings.map((f, i) => ({
    id: `V${String(i + 1).padStart(3, "0")}`,
    kind: `validation ${f.level}`,
    description: f.text,
    itemIds: f.ids,
    validation: true,
    hasError: f.level === "error",
  }));
  const issuesTable = [
    ...validationRows,
    ...issues.map((issue) => ({
      id: issue.issue_id,
      kind: issue.kind ?? "",
      description: issue.description ?? "",
      itemIds: issue.item_ids ?? [],
      line: minLine(issue.original_line),
    })),
  ];

  const ontologyTable = concepts.map((concept) => ({
    id: concept.concept_id,
    label: concept.label ?? "",
    definition: concept.definition ?? "",
    subclassOf: concept.subclass_of ?? null,
    evidence: (concept.evidence ?? []).map((e) => e.information_id),
  }));

  return {
    nodes,
    edges,
    findings,
    manifest: dataset.manifest ?? null,
    width,
    height,
    sections,
    dividers,
    tables: {
      rules: rulesTable,
      conditions: conditionsTable,
      information: informationTable,
      issues: issuesTable,
      ontology: ontologyTable,
    },
  };
}

window.NCViewer = window.NCViewer || {};
window.NCViewer.graphModel = { buildGraphModel };
})();
