// Stage 0 (ruleset): load a ruleset folder, draw the rule graph and tables. Classic script wrapped in an IIFE; it talks to
// the app (app/app.js) through DOM events: `ruleset:loaded {dataset, findings}` / `ruleset:cleared`, and window.NCViewer.ruleset.search() / showValidation().
(function () {
const { filesFromDataTransfer, loadDataset, DatasetLoadError } = window.NCViewer.dataLoader;
const { buildGraphModel } = window.NCViewer.graphModel;
const {
  renderGraph,
  renderTables,
  renderManifestSummary,
  renderFindings,
  highlightGraph,
  filterGraph,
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
} = window.NCViewer.render;

const dropZone = document.getElementById("drop-zone");
const viewer = document.getElementById("viewer");
const stageEl = document.getElementById("stage-ruleset");
const ruleBar = document.getElementById("ruleset-bar");
const manifestSummaryEl = document.getElementById("manifest-summary");
const loadErrorEl = document.getElementById("load-error");
const folderInput = document.getElementById("folder-input");
const filesInput = document.getElementById("files-input");
const resetButton = document.getElementById("reset-button");
const svgEl = document.getElementById("graph-svg");
const graphPane = document.getElementById("graph-pane");

const warningsEls = {
  banner: document.getElementById("warnings-banner"),
  toggle: document.getElementById("warnings-toggle"),
  titleEl: document.getElementById("warnings-title"),
  countEl: document.getElementById("warnings-count"),
  list: document.getElementById("warnings-list"),
};

const panelEls = {
  rules: stageEl.querySelector('[data-panel="rules"]'),
  conditions: stageEl.querySelector('[data-panel="conditions"]'),
  information: stageEl.querySelector('[data-panel="information"]'),
  issues: stageEl.querySelector('[data-panel="issues"]'),
  ontology: stageEl.querySelector('[data-panel="ontology"]'),
};

const detailEls = {
  panel: document.getElementById("detail-panel"),
  content: document.getElementById("detail-content"),
};

let currentModel = null;
let searchQuery = "";
const panZoom = createPanZoom(graphPane, svgEl);
// The single selected entity (graph node or table row); null when nothing is selected.
let selection = null;

function isSelected(kind, id) {
  return selection?.kind === kind && selection.id === id;
}

function applySearch(rawQuery = searchQuery) {
  searchQuery = rawQuery;
  if (!currentModel) return;
  const query = rawQuery.trim().toLowerCase();
  if (!query) {
    filterGraph(svgEl, null);
    filterTables(panelEls, "");
    return;
  }
  const matchNodeIds = new Set();
  for (const node of currentModel.nodes.values()) {
    const haystack = `${node.id} ${node.label ?? ""}`.toLowerCase();
    if (haystack.includes(query)) matchNodeIds.add(node.id);
  }
  filterGraph(svgEl, matchNodeIds);
  filterTables(panelEls, query);
}

function clearSelection() {
  selection = null;
  clearTableSelection(panelEls);
  hideDetail(detailEls);
  if (currentModel) {
    highlightGraph(svgEl, currentModel, null);
    applySearch();
  }
}

function selectTab(kind) {
  stageEl.querySelectorAll('[role="tab"]').forEach((tab) => {
    tab.setAttribute("aria-selected", String(tab.dataset.tab === kind));
  });
  for (const [panelKind, panel] of Object.entries(panelEls)) {
    panel.hidden = panelKind !== kind;
  }
}

function relatedNodeIdsFor(kind, row) {
  if (kind === "rules" || kind === "information") return new Set([row.id]);
  if (kind === "conditions") return new Set(row.usedByNodeIds);
  if (kind === "issues" && row.validation) {
    // a finding names rules and relations: light up the rules plus the endpoints of the relations
    const ids = new Set(row.itemIds.filter((id) => currentModel.nodes.has(id)));
    for (const edge of currentModel.edges) {
      if (row.itemIds.includes(edge.id)) [edge.from, edge.to].forEach((id) => ids.add(id));
    }
    return ids;
  }
  if (kind === "issues") return new Set(row.itemIds);
  if (kind === "ontology") return new Set(row.evidence);
  return new Set();
}

function onRowSelect(kind, row) {
  if (isSelected(kind, row.id)) {
    clearSelection();
    return;
  }
  selection = { kind, id: row.id };
  const relatedIds = relatedNodeIdsFor(kind, row);
  let litEdgeIds = null;
  if (kind === "conditions") litEdgeIds = new Set(row.usedByEdgeIds);
  else if (row.validation) litEdgeIds = new Set(row.itemIds);
  highlightGraph(svgEl, currentModel, relatedIds, litEdgeIds);
  selectTableRow(panelEls, kind, row.id, "nearest");
  if (kind === "rules" || kind === "information") {
    showNodeDetail(detailEls, currentModel.nodes.get(row.id), detailHandlers);
  } else {
    showRowDetail(detailEls, kind, row);
  }
  const [firstRelated] = relatedIds;
  const [firstEdge] = kind === "conditions" ? row.usedByEdgeIds : row.validation ? row.itemIds.filter((id) => currentModel.edges.some((e) => e.id === id)) : [];
  if (firstEdge) scrollEdgeIntoView(svgEl, firstEdge);
  else if (firstRelated) scrollNodeIntoView(svgEl, firstRelated);
}

function onSelectCondition(conditionId) {
  const row = currentModel.tables.conditions.find((entry) => entry.id === conditionId);
  if (!row) return;
  selectTab("conditions");
  onRowSelect("conditions", row);
}

const detailHandlers = { onSelectCondition };

// A compound (any/all/not) edge label opens the edge detail and lights up everything that uses any of its conditions.
function onSelectEdge(edgeId) {
  const edge = currentModel.edges.find((entry) => entry.id === edgeId);
  if (!edge) return;
  if (isSelected("edge", edgeId)) {
    clearSelection();
    return;
  }
  selection = { kind: "edge", id: edgeId };
  clearTableSelection(panelEls);
  const nodeIds = new Set([edge.from, edge.to]);
  const edgeIds = new Set([edgeId]);
  for (const row of currentModel.tables.conditions) {
    if (!edge.conditionIds.includes(row.id)) continue;
    row.usedByNodeIds.forEach((id) => nodeIds.add(id));
    row.usedByEdgeIds.forEach((id) => edgeIds.add(id));
  }
  highlightGraph(svgEl, currentModel, nodeIds, edgeIds);
  showEdgeDetail(detailEls, edge, detailHandlers);
}

function onSelectNode(nodeId) {
  const node = currentModel.nodes.get(nodeId);
  if (!node) return;
  const kind = node.kind === "rule" ? "rules" : node.kind === "information" ? "information" : "missing";
  if (isSelected(kind, nodeId)) {
    clearSelection();
    return;
  }
  selection = { kind, id: nodeId };
  highlightGraph(svgEl, currentModel, new Set([nodeId]));
  showNodeDetail(detailEls, node, detailHandlers);
  if (kind === "missing") {
    clearTableSelection(panelEls);
    return;
  }
  selectTab(kind);
  selectTableRow(panelEls, kind, nodeId, "center");
}

function showLoadError(message) {
  loadErrorEl.textContent = message;
  loadErrorEl.hidden = false;
}

function clearLoadError() {
  loadErrorEl.hidden = true;
  loadErrorEl.textContent = "";
}

function emit(type, detail) {
  document.dispatchEvent(new CustomEvent(type, { detail }));
}

async function handleFiles(files) {
  clearLoadError();
  if (!files.length) return;
  let dataset;
  try {
    dataset = await loadDataset(files);
  } catch (error) {
    if (error instanceof DatasetLoadError) {
      showLoadError(error.message);
      return;
    }
    showLoadError(`Unexpected error while loading files: ${error.message}`);
    return;
  }

  currentModel = buildGraphModel(dataset);
  selection = null;
  dropZone.hidden = true;
  viewer.hidden = false;
  ruleBar.hidden = false;
  resetButton.hidden = false;
  hideDetail(detailEls);
  searchQuery = "";

  renderManifestSummary(manifestSummaryEl, currentModel.manifest);
  renderFindings(warningsEls, currentModel.findings);
  renderGraph(svgEl, currentModel, { onSelectNode, onSelectCondition, onSelectEdge });
  panZoom.setContent(currentModel);
  panZoom.fit(false);
  renderTables(panelEls, currentModel, { onRowSelect });
  selectTab("rules");
  emit("ruleset:loaded", { dataset, findings: currentModel.findings });
}

function resetToDropZone() {
  searchQuery = "";
  emit("ruleset:cleared");
  currentModel = null;
  selection = null;
  hideDetail(detailEls);
  viewer.hidden = true;
  ruleBar.hidden = true;
  resetButton.hidden = true;
  dropZone.hidden = false;
  clearLoadError();
  folderInput.value = "";
  filesInput.value = "";
}

dropZone.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropZone.classList.add("drag-active");
});
dropZone.addEventListener("dragleave", () => {
  dropZone.classList.remove("drag-active");
});
dropZone.addEventListener("drop", async (event) => {
  event.preventDefault();
  dropZone.classList.remove("drag-active");
  const files = await filesFromDataTransfer(event.dataTransfer);
  await handleFiles(files);
});

folderInput.addEventListener("change", async () => {
  await handleFiles(Array.from(folderInput.files));
});
filesInput.addEventListener("change", async () => {
  await handleFiles(Array.from(filesInput.files));
});

resetButton.addEventListener("click", resetToDropZone);

warningsEls.toggle.addEventListener("click", () => {
  const expanded = warningsEls.toggle.getAttribute("aria-expanded") === "true";
  warningsEls.toggle.setAttribute("aria-expanded", String(!expanded));
  warningsEls.list.hidden = expanded;
});

stageEl.querySelectorAll('[role="tab"]').forEach((tab) => {
  tab.addEventListener("click", () => selectTab(tab.dataset.tab));
});

document.getElementById("detail-close").addEventListener("click", clearSelection);

graphPane.addEventListener("click", (event) => {
  if (event.target === svgEl || event.target === graphPane) clearSelection();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && selection && !stageEl.hidden) clearSelection();
});

document.getElementById("zoom-fit").addEventListener("click", () => panZoom.fit());
document.getElementById("zoom-in").addEventListener("click", () => panZoom.zoomBy(1.25));
document.getElementById("zoom-out").addEventListener("click", () => panZoom.zoomBy(0.8));

// Opens the validation banner and the Issues tab (the top bar's issue chip calls this).
function showValidation() {
  warningsEls.toggle.setAttribute("aria-expanded", "true");
  warningsEls.list.hidden = false;
  selectTab("issues");
  warningsEls.banner.scrollIntoView({ block: "nearest" });
}

window.NCViewer.ruleset = { search: applySearch, showValidation };
})();
