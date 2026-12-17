// App shell: one page, stages 0-5. Stage 0 (ruleset/) loads and shows the ruleset; stages 1-5 (construction/) show the
// node-construction flow. The backend computes steps 1-5 (core/api.js); this page only sends the ruleset and shows the result.
// This file owns what is shared: the stage tabs, the confirm flow, the loading overlay, the search box and the theme.
//
// Stage 0 -> app   DOM events on document: `ruleset:loaded {dataset, findings}` | `ruleset:cleared`
// stages -> app    DOM events on document: `construction:rendered` (stage 1-5 redrew; the Save button's dirty marker follows),
//                  `construction:status {state: computing|ready|error, ...}` (a slider or checkbox change asked the backend again)
// app -> stages    window.NCViewer.ruleset.search(q) | window.Construction.init / setStage(n) / setQuery(q) / getResult() / rebase()
//
// Errors from the ruleset pre-check (core/validate.js, passed in `ruleset:loaded`) block everything: no confirm, no loading of
// unit_graph.json / node.json. The backend validates again and answers 422 with the same kind of findings.
// The red issue chip in the top bar opens the stage 0 validation banner and Issues tab.
//
// `graphBuilt` gates stage 1 (the view-only unit graph), `confirmed` gates stages 2-5 (a real LLM result exists); any
// ruleset change resets both. The topbar button does one of three things depending on how far the ruleset already got:
//   - not graphBuilt: POST build-graph (no LLM, stub step 2.1 fields) -> shows stage 1, writes unit_graph.json;
//   - graphBuilt and not confirmed: POST features -> poll the job -> its result (it writes the same unit_graph.json,
//     this time with real fields) and unlocks stages 2-5;
//   - confirmed (button reads "Recompute"): redoes both of the above back to back (build-graph, then features),
//     so it repeats the whole flow rather than stopping at stage 1.
// Re-loading a folder that already holds unit_graph.json goes through POST compute instead (no LLM, no button click);
// `unit_graph.features_extracted` tells whether that file is the no-LLM preview or a real result, so the same locking
// applies whether the result just came from a click or was found on disk.
// On stage 5 the Save button makes the backend rewrite unit_graph.json, node.json and params.json from the reviewed state.
(() => {
  const POLL_MS = 700;
  const SEARCH_PLACEHOLDER = ["Search rules, conditions, information…", "Search rules / units…"];
  const THEME_KEY = "ncv-theme-v2";
  const $ = (id) => document.getElementById(id);
  const rulesetEl = $("stage-ruleset");
  const constructionEl = $("stage-construction");
  const rulesetSearchSlot = $("ruleset-search-slot");
  const constructionSearchSlot = $("construction-search-slot");
  const tabs = [...document.querySelectorAll(".stage-tab")];
  const confirmButton = $("confirm-button");
  const statusEl = $("topbar-status");
  const searchInput = $("search-input");
  const themeToggle = $("theme-toggle");
  const loading = $("loading");
  const saveButton = $("save-button");
  const issuesChip = $("issues-chip");
  const findingsBadge = $("findings-badge");
  const findingsPopover = $("findings-popover");

  let dataset = null;
  let graphBuilt = false; // stage 1 has a view-only deterministic graph to show (no LLM yet)
  let confirmed = false; // the LLM extraction ran: a real result exists and stages 2-5 unlock
  let run = null; // {cancelled, timer}
  let retryAction = null; // what the loading overlay "retry" button repeats
  let stage = 0;
  let findings = [];
  let blockers = []; // validation errors of the loaded ruleset
  let saving = false;
  let savable = null; // does the backend's rulesets root contain the loaded folder? null = not known yet

  function setStatus(text, error = false) {
    statusEl.textContent = text || "";
    statusEl.title = text || "";
    statusEl.classList.toggle("error", error);
  }

  function updateTabs() {
    tabs.forEach((tab) => {
      const n = Number(tab.dataset.stage);
      const unlocked = n === 0 || (n === 1 && (graphBuilt || confirmed)) || (n > 1 && confirmed);
      tab.disabled = !unlocked;
      tab.title = unlocked ? "" : n === 1 ? 'First confirm the ruleset in stage 0 and build the unit graph' : "First extract features (LLM) in stage 1";
      tab.classList.toggle("active", n === stage);
    });
    confirmButton.disabled = !dataset || Boolean(run) || blockers.length > 0;
    confirmButton.title = blockers.length ? `The ruleset has ${blockers.length} error(s); fix them and reload it before computing:\n${blockers.slice(0, 3).map((b) => b.text).join("\n")}` : "";
    issuesChip.hidden = blockers.length === 0;
    issuesChip.textContent = `⛔ ${blockers.length} issue${blockers.length > 1 ? "s" : ""}`;
    issuesChip.title = "Show ruleset validation errors";
    confirmButton.textContent = confirmed ? "Recompute" : graphBuilt ? "Extract features (LLM)" : "Confirm ruleset and build graph";
    searchInput.hidden = stage === 0 && !dataset;
    searchInput.placeholder = SEARCH_PLACEHOLDER[stage === 0 ? 0 : 1];
    updateSave();
  }

  function updateSave() {
    saveButton.hidden = !(stage === 5 && confirmed);
    if (saveButton.hidden) return;
    const slot = document.getElementById("json-save-slot");
    if (slot && slot !== saveButton.parentElement) slot.appendChild(saveButton);
    const dirty = window.Construction.getResult()?.dirty;
    let blocked = "";
    if (location.protocol === "file:") blocked = "Open the page through backend/server.py to save";
    else if (!dataset.folderName) blocked = "Load the ruleset as a folder (drop it or use Choose a folder) to save";
    else if (savable === false) blocked = `${dataset.folderName} is not under the backend rulesets root (see --rulesets-root)`;
    else if (savable === null) blocked = "Checking whether saving is possible…";
    saveButton.textContent = dirty ? "Save (edited)" : "Save";
    saveButton.disabled = Boolean(blocked) || saving;
    saveButton.title = blocked || (dirty ? "Unsaved changes" : "Same as the folder contents");
  }

  function setFindings(list) {
    findings = list || [];
    findingsPopover.hidden = true;
    findingsBadge.setAttribute("aria-expanded", "false");
    findingsBadge.hidden = findings.length === 0;
    const problems = findings.filter((f) => f.level !== "info").length;
    findingsBadge.textContent = problems ? `⚠ ${problems}` : `ⓘ ${findings.length}`;
    findingsBadge.classList.toggle("has-problems", problems > 0);
    findingsPopover.replaceChildren(
      ...findings.map((f) => {
        const row = document.createElement("div");
        row.className = `finding finding-${f.level}`;
        row.textContent = f.text;
        return row;
      }),
    );
  }

  function showStage(n) {
    stage = n;
    rulesetEl.hidden = n !== 0;
    constructionEl.hidden = n === 0;
    const slot = n === 0 ? rulesetSearchSlot : constructionSearchSlot;
    slot.append(statusEl, searchInput);
    searchInput.value = "";
    window.NCViewer.ruleset.search("");
    if (n > 0) {
      window.Construction.setQuery("");
      window.Construction.setStage(n);
    }
    updateTabs();
  }

  function syncThemeToggle() {
    const dark = document.documentElement.classList.contains("dark");
    themeToggle.textContent = dark ? "\u2600" : "\u263E";
    themeToggle.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  }

  function resetResults() {
    cancelRun();
    graphBuilt = false;
    confirmed = false;
    setStatus("");
    setFindings([]);
    showStage(0);
  }

  function cancelRun() {
    if (run) {
      run.cancelled = true;
      clearTimeout(run.timer);
      run = null;
    }
    loading.hidden = true;
  }

  function showLoading(title, step, groupInfo) {
    loading.hidden = false;
    loading.querySelector(".loading-card").classList.remove("failed");
    $("loading-error").hidden = true;
    $("loading-retry").hidden = true;
    $("loading-title").textContent = title;
    $("loading-step").textContent = step || "";
    $("loading-bar").parentElement.hidden = !!groupInfo; // the dots replace the bar once there's per-group progress to show
    renderGroupDots(groupInfo);
  }

  // Draws one dot per group (a connected component of the unit graph; one LLM call each) so "2/4" is visible
  // at a glance, not just read off the step text. Reuses existing dot elements when the count matches.
  function renderGroupDots(groupInfo) {
    const container = $("loading-groups");
    if (!groupInfo) {
      container.hidden = true;
      container.innerHTML = "";
      return;
    }
    const { done, total } = groupInfo;
    if (container.childElementCount !== total) {
      container.innerHTML = "";
      for (let i = 0; i < total; i++) container.appendChild(document.createElement("span"));
    }
    [...container.children].forEach((dot, i) => {
      dot.className = `dot${i < done ? " is-done" : i === done ? " is-current" : ""}`;
    });
    container.hidden = false;
  }

  function fail(message) {
    clearTimeout(run?.timer);
    run = null;
    loading.hidden = false;
    loading.querySelector(".loading-card").classList.add("failed");
    $("loading-title").textContent = "Computation failed";
    $("loading-step").textContent = "";
    $("loading-bar").parentElement.hidden = false;
    renderGroupDots(null);
    $("loading-error").hidden = false;
    $("loading-error").textContent = message;
    $("loading-retry").hidden = false;
    setStatus("Computation failed", true);
    updateTabs();
  }

  const sleep = (ms, current) => new Promise((resolve) => { current.timer = setTimeout(resolve, ms); });

  async function extractFeatures(current) {
    let job = await Api.startFeatures({ dataset: Api.wire(dataset, { results: false }), folder: dataset.folderName });
    while (job.status === "running") {
      if (current.cancelled) return null;
      const { done, total, message } = job.progress;
      showLoading("Extracting features (LLM)", message, { done, total });
      await sleep(POLL_MS, current);
      if (current.cancelled) return null;
      job = await Api.job(job.job_id);
    }
    if (job.status === "error") throw new Error(job.error || "feature extraction failed");
    return job;
  }

  const errorText = (error) => {
    const errors = (error.findings || []).filter((f) => f.level === "error");
    return errors.length ? `Ruleset validation failed (${errors.length} error(s)):\n${errors.slice(0, 5).map((f) => f.text).join("\n")}` : error.message || String(error);
  };

  // Hands a result to stages 1-5 (state only; the stage is drawn when its tab is opened).
  // `saved`: node.json / params.json on disk are what the result shows, so nothing is unsaved.
  function adopt(result, saved) {
    window.Construction.init({ dataset: () => Api.wire(dataset), result, saved });
  }

  // The folder holds unit_graph.json and/or node.json: the backend checks them and uses what is usable, without the LLM step.
  function presentResultFiles(current) {
    return [current?.unitGraph && "unit_graph.json", current?.nodeJson && "node.json"].filter(Boolean).join(" / ");
  }

  // The folder holds unit_graph.json and/or node.json: the backend checks them and uses what is usable, without the LLM step.
  async function loadExistingResults() {
    retryAction = loadExistingResults;
    if (blockers.length) return;
    const files = presentResultFiles(dataset);
    if (location.protocol === "file:") {
      setStatus(`Found ${files}, but the page must be opened through backend/server.py to load them`, true);
      return;
    }
    const current = { cancelled: false, timer: null };
    run = current;
    updateTabs();
    showLoading("Loading existing results", `Checking ${files}…`);
    try {
      const reply = await Api.compute({ dataset: Api.wire(dataset), use_saved_partition: true });
      if (current.cancelled) return;
      run = null;
      loading.hidden = true;
      setFindings(reply.findings);
      if (reply.level === 0 || !reply.result) {
        setStatus(`${files} not used; confirm the ruleset and click "Confirm ruleset and build graph"`);
      } else {
        // features_extracted is absent on files saved before this flag existed: treat those as already-extracted real results.
        graphBuilt = true;
        confirmed = reply.result.features_extracted !== false;
        const fromFile = reply.result.partition_source === "node.json";
        adopt(reply.result, fromFile && confirmed);
        if (confirmed) setStatus(`Loaded from ${fromFile ? files : "unit_graph.json (nodes recomputed)"}`);
        else setStatus(`Loaded the unit graph from ${files} (no LLM yet); click "Extract features (LLM)" to continue`);
      }
      updateTabs();
    } catch (error) {
      if (!current.cancelled) fail(errorText(error));
    }
  }

  // Shared guard for both halves of the confirm button; returns false when a run cannot start right now.
  function canStartRun() {
    if (!dataset || run || blockers.length) return false;
    if (confirmed && window.Construction.getResult()?.dirty && !confirm("The current result has unsaved changes; recomputing will discard them. Continue?")) return false;
    if (location.protocol === "file:") {
      setStatus("Stages 1-5 need the page to be opened through backend/server.py (the computation and the LLM API run there)", true);
      return false;
    }
    return true;
  }

  // Stage 0 -> 1: build the deterministic unit graph (no LLM) and write unit_graph.json so it can be reviewed before extraction.
  // `thenExtract`: Recompute (already confirmed) rebuilds the graph and immediately re-runs extraction, instead of stopping at stage 1.
  async function buildGraph(thenExtract = false) {
    retryAction = thenExtract ? recomputeAll : buildGraph;
    if (!canStartRun()) return;
    const current = { cancelled: false, timer: null };
    run = current;
    updateTabs();
    setStatus("Building the unit graph…");
    showLoading("Building the unit graph", "No LLM call needed for this step…");
    try {
      const reply = await Api.buildGraph({ dataset: Api.wire(dataset, { results: false }), folder: dataset.folderName });
      if (current.cancelled) return;
      const { unit_graph: unitGraph, ...result } = reply.result;
      run = null;
      loading.hidden = true;
      graphBuilt = true;
      dataset.unitGraph = unitGraph;
      dataset.nodeJson = null;
      dataset.params = null;
      const written = reply.written?.length ? ` · wrote ${reply.written.join(", ")}` : "";
      setStatus(written ? `Built the graph${written}` : "Built the graph");
      setFindings(reply.findings);
      adopt(result, false);
      if (thenExtract) await runExtraction();
      else showStage(1);
    } catch (error) {
      if (!current.cancelled) fail(errorText(error));
    }
  }

  // Stage 1 -> 2: run the LLM extraction, then steps 3-5, and unlock stages 2-5.
  async function runExtraction() {
    retryAction = runExtraction;
    if (!canStartRun()) return;
    const current = { cancelled: false, timer: null };
    run = current;
    updateTabs();
    setStatus("Computing…");
    showLoading("Extracting features (LLM)", "Starting the job…", { done: 0, total: 1 });
    try {
      const job = await extractFeatures(current);
      if (!job || current.cancelled) return;
      const { unit_graph: unitGraph, ...result } = job.result;
      run = null;
      loading.hidden = true;
      graphBuilt = true;
      confirmed = true;
      // the new unit_graph.json replaces the loaded one; node.json and params.json no longer describe it
      dataset.unitGraph = unitGraph;
      dataset.nodeJson = null;
      dataset.params = null;
      const warnings = job.warnings?.length ? `, ${job.warnings.length} warning(s)` : "";
      const written = job.written?.length ? ` · wrote ${job.written.join(", ")}` : "";
      setStatus(`Extracted features${warnings}${written}`);
      setFindings([]);
      adopt(result, false);
      showStage(2);
    } catch (error) {
      if (!current.cancelled) fail(errorText(error));
    }
  }

  // Recompute (already confirmed): redo step 1, then immediately re-run extraction (steps 2-5) — the whole flow again.
  function recomputeAll() {
    buildGraph(true);
  }

  // The topbar button does one of the steps above, depending on how far the current ruleset already got.
  function confirmAndCompute() {
    if (confirmed) recomputeAll();
    else if (graphBuilt) runExtraction();
    else buildGraph(false);
  }

  tabs.forEach((tab) => tab.addEventListener("click", () => {
    if (!tab.disabled) showStage(Number(tab.dataset.stage));
  }));
  confirmButton.addEventListener("click", confirmAndCompute);
  issuesChip.addEventListener("click", () => {
    showStage(0);
    window.NCViewer.ruleset.showValidation();
  });
  $("loading-retry").addEventListener("click", () => { loading.hidden = true; (retryAction || confirmAndCompute)(); });
  $("loading-cancel").addEventListener("click", () => {
    cancelRun();
    setStatus("");
    updateTabs();
  });
  searchInput.addEventListener("input", () => {
    if (stage === 0) window.NCViewer.ruleset.search(searchInput.value);
    else window.Construction.setQuery(searchInput.value);
  });
  themeToggle.addEventListener("click", () => {
    const dark = document.documentElement.classList.toggle("dark");
    try {
      localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
    } catch {
      // Storage may be blocked; the theme still applies for this session.
    }
    syncThemeToggle();
  });
  async function save() {
    const result = window.Construction.getResult();
    const folder = dataset?.folderName;
    if (!result || !folder || saving) return;
    if (!confirm(`Overwrite unit_graph.json, node.json and params.json in ${folder} (the old versions are kept as .bak)?`)) return;
    saving = true;
    updateSave();
    try {
      const saved = await Api.save(folder, { params: result.params, edits: result.edits, rule_ids: result.ruleIds, use_saved_partition: result.useSavedPartition });
      dataset.unitGraph = saved.unit_graph;
      dataset.nodeJson = saved.node_json;
      dataset.params = saved.params;
      window.Construction.rebase();
      setStatus(`Saved ${new Date().toLocaleTimeString("en-GB", { hour12: false })}`);
    } catch (error) {
      setStatus(`Save failed: ${error.message || error}`, true);
    }
    saving = false;
    updateSave();
  }

  // Save needs the folder to be one the backend may write to.
  async function checkSavable(current) {
    savable = null;
    if (location.protocol !== "file:" && current.folderName) {
      try {
        const { rulesets } = await Api.listRulesets();
        savable = rulesets.includes(current.folderName);
      } catch {
        savable = false;
      }
    } else {
      savable = false;
    }
    if (dataset === current) updateSave();
  }

  saveButton.addEventListener("click", save);
  document.addEventListener("construction:rendered", updateSave);
  document.addEventListener("construction:status", (event) => {
    const { state, message } = event.detail;
    if (state === "computing") setStatus("Computing…");
    else if (state === "ready") setStatus("");
    else setStatus(`Compute failed: ${message}`, true);
  });
  findingsBadge.addEventListener("click", (event) => {
    event.stopPropagation();
    const open = findingsPopover.hidden;
    findingsPopover.hidden = !open;
    findingsBadge.setAttribute("aria-expanded", String(open));
  });
  document.addEventListener("click", (event) => {
    if (!findingsPopover.contains(event.target)) findingsPopover.hidden = true;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !findingsPopover.hidden) findingsPopover.hidden = true;
  });
  document.addEventListener("ruleset:loaded", (event) => {
    dataset = event.detail.dataset;
    blockers = event.detail.findings.filter((f) => f.level === "error");
    resetResults();
    checkSavable(dataset);
    if (blockers.length) {
      const results = presentResultFiles(dataset);
      setStatus(`The ruleset has ${blockers.length} error(s), so it cannot be computed${results ? ` and ${results} is not loaded` : ""}`, true);
    } else if (dataset.unitGraph || dataset.nodeJson) loadExistingResults();
  });
  document.addEventListener("ruleset:cleared", () => {
    dataset = null;
    blockers = [];
    resetResults();
  });

  syncThemeToggle();
  updateTabs();
})();
