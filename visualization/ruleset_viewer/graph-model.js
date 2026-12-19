// Domain logic: referential validation, cycle handling, and grouped layered layout. No DOM access.
(function () {
const ROW_HEIGHT = 150;
const COLUMN_WIDTH = 170;
const MARGIN = 40;
// Keep in sync with NODE_WIDTH / NODE_HEIGHT in render.js.
const NODE_WIDTH = 128;
const NODE_HEIGHT = 104;
const LANE_COUNT = 4;
const LANE_GAP = 24;
const BLOCK_GAP = 16;
const SECTION_GAP = 24;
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
  const warnings = [];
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
      warnings.push(`Relation references unknown id "${id}" — rendered as a missing placeholder.`);
    }
    return nodes.get(id);
  }

  for (const rule of rules) {
    if (rule.condition) {
      const described = describeConditionExpr(rule.condition, conditionsById);
      for (const brokenId of described.brokenIds) {
        warnings.push(`Rule ${rule.rule_id} references unknown condition "${brokenId}".`);
      }
    }
  }

  const edges = [];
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
      for (const brokenId of described.brokenIds) {
        warnings.push(`Relation ${relation.relation_id} references unknown condition "${brokenId}".`);
      }
    }

    edges.push({
      id: relation.relation_id,
      type: relation.type,
      from: relation.from,
      to: relation.to,
      conditionText,
      conditionIds,
      conditionBroken,
      broken: fromNode.kind === "missing" || toNode.kind === "missing",
      cycle: false,
      record: relation,
    });
  }

  for (const issue of issues) {
    for (const itemId of issue.item_ids ?? []) {
      const node = nodes.get(itemId);
      if (node) {
        node.issueIds.push(issue.issue_id);
      } else {
        warnings.push(`Issue ${issue.issue_id} references unknown id "${itemId}".`);
      }
    }
  }

  // Detect cycles with DFS; back-edges are kept on the graph but excluded from layering.
  const adjacency = new Map([...nodes.keys()].map((id) => [id, []]));
  for (const edge of edges) {
    adjacency.get(edge.from).push(edge);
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
        warnings.push(`Relation ${edge.id} (${edge.from} -> ${edge.to}) closes a cycle; excluded from layout ranking.`);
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
  const blocks = [];
  const isolated = [];
  for (const members of components.values()) {
    if (members.length === 1) {
      isolated.push(members[0]);
      continue;
    }
    const layers = new Map();
    for (const node of members) {
      if (!layers.has(node.layer)) layers.set(node.layer, []);
      layers.get(node.layer).push(node);
    }
    let columns = 0;
    let rows = 0;
    for (const [layerIndex, group] of layers) {
      columns = Math.max(columns, group.length);
      rows = Math.max(rows, layerIndex + 1);
    }
    for (const group of layers.values()) {
      group.sort(byLine);
      // Centre short layers under the widest one.
      group.forEach((node, order) => {
        node.order = order + (columns - group.length) / 2;
      });
    }
    blocks.push({ members, columns, rows, firstLine: Math.min(...members.map((node) => node.minLine)) });
  }
  blocks.sort((a, b) => (a.firstLine - b.firstLine) || 0);
  isolated.sort(byLine);

  // Waterfall packing: each block goes into the currently shortest lane, in policy order.
  const lanes = Array.from({ length: LANE_COUNT }, () => ({ bottom: MARGIN + SECTION_TITLE_HEIGHT, columns: 1, placements: [] }));
  for (const block of blocks) {
    const lane = lanes.reduce((shortest, candidate) => (candidate.bottom < shortest.bottom ? candidate : shortest));
    lane.placements.push({ block, originY: lane.bottom });
    lane.bottom += block.rows * ROW_HEIGHT + BLOCK_GAP;
    lane.columns = Math.max(lane.columns, block.columns);
  }
  // Each lane is only as wide as its own widest block.
  let laneX = MARGIN;
  for (const lane of lanes) {
    if (lane.placements.length === 0) continue;
    for (const { block, originY } of lane.placements) {
      for (const node of block.members) {
        node.x = laneX + node.order * COLUMN_WIDTH + COLUMN_WIDTH / 2;
        node.y = originY + node.layer * ROW_HEIGHT + ROW_HEIGHT / 2;
      }
    }
    laneX += lane.columns * COLUMN_WIDTH + LANE_GAP;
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
      node.conditionBroken = Boolean(described) && described.brokenIds.length > 0;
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
    line: minLine(rule.original_line),
    hasIssue: (nodes.get(rule.rule_id)?.issueIds.length ?? 0) > 0,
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
    };
  });

  const informationTable = information.map((info) => ({
    id: info.information_id,
    kind: info.kind ?? "",
    text: info.text ?? "",
    line: minLine(info.original_line),
    hasIssue: (nodes.get(info.information_id)?.issueIds.length ?? 0) > 0,
  }));

  const issuesTable = issues.map((issue) => ({
    id: issue.issue_id,
    kind: issue.kind ?? "",
    description: issue.description ?? "",
    itemIds: issue.item_ids ?? [],
    line: minLine(issue.original_line),
  }));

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
    warnings,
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
