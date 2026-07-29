const test = require("node:test");
const assert = require("node:assert/strict");

const { analyzeGraph } = require("../graph-model.js");

function baseGraph() {
  return {
    graph_metadata: {
      graph_id: "test_graph",
    },
    policy_sources: {
      policy: {
        title: "Policy",
        version: "1",
        uri: "policy://test",
      },
    },
    entry_nodes: ["observe_input"],
    nodes: {
      observe_input: {
        title: "Observe input",
        category: "observe",
        policy_refs: [{ source_id: "policy", locator: "section 1" }],
        next: ["make_decision"],
      },
      make_decision: {
        title: "Make decision",
        category: "decide",
        policy_refs: [{ source_id: "policy", locator: "section 2" }],
        branches: {
          accepted: {
            description: "Accepted.",
            next: ["finish"],
          },
          rejected: {
            description: "Rejected.",
            next: ["finish"],
          },
        },
      },
      finish: {
        title: "Finish",
        category: "process",
        policy_refs: [{ source_id: "policy", locator: "section 3" }],
        next: [],
      },
    },
  };
}

test("builds layers and merges parallel branch edges", () => {
  const analysis = analyzeGraph(baseGraph());

  assert.deepEqual(analysis.layers, [
    ["observe_input"],
    ["make_decision"],
    ["finish"],
  ]);
  assert.equal(analysis.routeCount, 3);
  assert.equal(analysis.edges.length, 2);
  assert.deepEqual(
    analysis.edges.find((edge) => edge.source === "make_decision").labels,
    ["accepted", "rejected"],
  );
  assert.deepEqual(analysis.unreachable, []);
});

test("rejects a route to a missing node", () => {
  const graph = baseGraph();
  graph.nodes.observe_input.next = ["missing"];

  assert.throws(
    () => analyzeGraph(graph),
    /targets a missing node/,
  );
});

test("rejects cycles", () => {
  const graph = baseGraph();
  graph.nodes.finish.next = ["observe_input"];

  assert.throws(
    () => analyzeGraph(graph),
    /Routes must form a DAG/,
  );
});

test("reports nodes unreachable from entry nodes", () => {
  const graph = baseGraph();
  graph.nodes.orphan = {
    title: "Orphan",
    category: "process",
    policy_refs: [{ source_id: "policy", locator: "appendix" }],
    next: [],
  };

  assert.deepEqual(analyzeGraph(graph).unreachable, ["orphan"]);
});

test("enforces category-specific route fields", () => {
  const graph = baseGraph();
  graph.nodes.make_decision.next = [];

  assert.throws(
    () => analyzeGraph(graph),
    /must not declare top-level next/,
  );
});
