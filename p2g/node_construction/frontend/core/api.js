// Client for the backend. Steps 1-5 of the node construction run there; the page only sends the ruleset (plus the slider values and
// the φ checkbox edits) and displays what comes back. No DOM access.
window.Api = (() => {
  const BASE = "/api/node-construction";
  const DEBOUNCE_MS = 150;

  class ApiError extends Error {
    constructor(message, status, findings = []) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.findings = findings; // validation findings of a 422
    }
  }

  async function request(path, options) {
    let response;
    try {
      response = await fetch(BASE + path, options);
    } catch {
      throw new ApiError("Cannot reach the backend. Is backend/server.py running?", 0);
    }
    let body = null;
    try {
      body = await response.json();
    } catch {
      // non-JSON error body
    }
    if (!response.ok) throw new ApiError(body?.error || `HTTP ${response.status}`, response.status, body?.findings);
    return body;
  }

  const post = (path, body) => request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  // The dataset the page holds -> the request body the backend reads. `results: false` leaves out the earlier results
  // (unit_graph.json / node.json / params.json), which the LLM extraction must not see.
  function wire(dataset, { results = true } = {}) {
    const { rules, conditions, information, relations, issues, ontology } = dataset;
    const out = { rules, conditions, information, relations, issues, ontology };
    if (results) {
      if (dataset.unitGraph) out.unit_graph = dataset.unitGraph;
      if (dataset.nodeJson) out.node_json = dataset.nodeJson;
      if (dataset.params) out.params = dataset.params;
    }
    return out;
  }

  // Runs `task()` and tells whether a newer call started meanwhile, so only the latest answer is applied: run(task) -> {stale, value}.
  function latestOnly() {
    let current = 0;
    return async (task) => {
      const mine = ++current;
      const value = await task();
      return { stale: mine !== current, value };
    };
  }

  function debounce(fn, ms = DEBOUNCE_MS) {
    let timer = 0;
    return (...args) => {
      clearTimeout(timer);
      timer = setTimeout(() => fn(...args), ms);
    };
  }

  return {
    ApiError,
    wire,
    latestOnly,
    debounce,
    request,
    // body {dataset, params?, edits?, use_saved_partition?} -> {level, findings, result|null}
    compute: (body) => post("/compute", body),
    // body {dataset, folder?, params?} -> {findings, result, written} (no LLM: steps 1-5 with stub step 2.1 fields)
    buildGraph: (body) => post("/build-graph", body),
    startFeatures: (body) => post("/features", body),
    job: (id) => request(`/features/${encodeURIComponent(id)}`),
    listRulesets: () => request("/rulesets"),
    save: (folder, body) => request(`/rulesets/${encodeURIComponent(folder)}/result`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  };
})();
