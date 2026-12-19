// Entry point: loaded as a classic script (not type=module) so file:// works without CORS errors.
(function () {
const { filesFromDataTransfer, loadDataset, DatasetLoadError } = window.NCViewer.dataLoader;
const { buildGraphModel } = window.NCViewer.graphModel;
const {
  renderGraph,
  renderTables,
  renderManifestSummary,
  renderWarnings,
  highlightGraph,
  filterGraph,
  filterTables,
  showNodeDetail,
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
const headerActions = document.getElementById("header-actions");
const manifestSummaryEl = document.getElementById("manifest-summary");
const loadErrorEl = document.getElementById("load-error");
const folderInput = document.getElementById("folder-input");
const filesInput = document.getElementById("files-input");
const resetButton = document.getElementById("reset-button");
const searchInput = document.getElementById("search-input");
const svgEl = document.getElementById("graph-svg");
const graphPane = document.querySelector(".graph-pane");
const themeToggle = document.getElementById("theme-toggle");

const warningsEls = {
  banner: document.getElementById("warnings-banner"),
  toggle: document.getElementById("warnings-toggle"),
  countEl: document.getElementById("warnings-count"),
  list: document.getElementById("warnings-list"),
};

const panelEls = {
  rules: document.querySelector('[data-panel="rules"]'),
  conditions: document.querySelector('[data-panel="conditions"]'),
  information: document.querySelector('[data-panel="information"]'),
  issues: document.querySelector('[data-panel="issues"]'),
  ontology: document.querySelector('[data-panel="ontology"]'),
};

const detailEls = {
  panel: document.getElementById("detail-panel"),
  content: document.getElementById("detail-content"),
};

let currentModel = null;
const panZoom = createPanZoom(graphPane, svgEl);
// The single selected entity (graph node or table row); null when nothing is selected.
let selection = null;

function isSelected(kind, id) {
  return selection?.kind === kind && selection.id === id;
}

function applySearch() {
  if (!currentModel) return;
  const query = searchInput.value.trim().toLowerCase();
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
  document.querySelectorAll('[role="tab"]').forEach((tab) => {
    tab.setAttribute("aria-selected", String(tab.dataset.tab === kind));
  });
  for (const [panelKind, panel] of Object.entries(panelEls)) {
    panel.hidden = panelKind !== kind;
  }
}

function relatedNodeIdsFor(kind, row) {
  if (kind === "rules" || kind === "information") return new Set([row.id]);
  if (kind === "conditions") return new Set(row.usedByNodeIds);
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
  highlightGraph(svgEl, currentModel, relatedIds, kind === "conditions" ? new Set(row.usedByEdgeIds) : null);
  selectTableRow(panelEls, kind, row.id, "nearest");
  if (kind === "rules" || kind === "information") {
    showNodeDetail(detailEls, currentModel.nodes.get(row.id));
  } else {
    showRowDetail(detailEls, kind, row);
  }
  const [firstRelated] = relatedIds;
  const [firstEdge] = kind === "conditions" ? row.usedByEdgeIds : [];
  if (firstEdge) scrollEdgeIntoView(svgEl, firstEdge);
  else if (firstRelated) scrollNodeIntoView(svgEl, firstRelated);
}

function onSelectCondition(conditionId) {
  const row = currentModel.tables.conditions.find((entry) => entry.id === conditionId);
  if (!row) return;
  selectTab("conditions");
  onRowSelect("conditions", row);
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
  showNodeDetail(detailEls, node);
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
  headerActions.hidden = false;
  hideDetail(detailEls);
  searchInput.value = "";

  renderManifestSummary(manifestSummaryEl, currentModel.manifest);
  renderWarnings(warningsEls, currentModel.warnings);
  renderGraph(svgEl, currentModel, { onSelectNode, onSelectCondition });
  panZoom.setContent(currentModel);
  panZoom.fit(false);
  renderTables(panelEls, currentModel, { onRowSelect });
  selectTab("rules");
}

function resetToDropZone() {
  currentModel = null;
  selection = null;
  hideDetail(detailEls);
  viewer.hidden = true;
  headerActions.hidden = true;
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

document.querySelectorAll('[role="tab"]').forEach((tab) => {
  tab.addEventListener("click", () => selectTab(tab.dataset.tab));
});

document.getElementById("detail-close").addEventListener("click", clearSelection);

graphPane.addEventListener("click", (event) => {
  if (event.target === svgEl || event.target === graphPane) clearSelection();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && selection) clearSelection();
});

searchInput.addEventListener("input", applySearch);

document.getElementById("zoom-fit").addEventListener("click", () => panZoom.fit());
document.getElementById("zoom-in").addEventListener("click", () => panZoom.zoomBy(1.25));
document.getElementById("zoom-out").addEventListener("click", () => panZoom.zoomBy(0.8));

function syncThemeToggle() {
  const isDark = document.documentElement.classList.contains("dark");
  themeToggle.textContent = isDark ? "\u2600" : "\u263E";
  themeToggle.setAttribute("aria-label", isDark ? "Switch to light theme" : "Switch to dark theme");
}

themeToggle.addEventListener("click", () => {
  const isDark = document.documentElement.classList.toggle("dark");
  try {
    localStorage.setItem("ncv-theme-v2", isDark ? "dark" : "light");
  } catch {
    // Storage may be blocked; the theme still applies for this session.
  }
  syncThemeToggle();
});
syncThemeToggle();
})();
