(function exposeGraphModel(root, factory) {
  const api = factory();
  root.GraphModel = api;
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function createGraphModel() {
  "use strict";

  const VALID_CATEGORIES = new Set(["observe", "process", "decide"]);

  function requireObject(value, label) {
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new Error(`${label} must be an object.`);
    }
  }

  function requireString(value, label) {
    if (typeof value !== "string" || value.trim() === "") {
      throw new Error(`${label} must be a non-empty string.`);
    }
  }

  function requireArray(value, label) {
    if (!Array.isArray(value)) {
      throw new Error(`${label} must be an array.`);
    }
  }

  function collectRoutes(nodeId, node) {
    const routes = [];

    if (node.category === "decide") {
      requireObject(node.branches, `nodes.${nodeId}.branches`);
      const branches = Object.entries(node.branches);
      if (branches.length === 0) {
        throw new Error(`Decide node "${nodeId}" must declare at least one branch.`);
      }
      if (Object.hasOwn(node, "next")) {
        throw new Error(`Decide node "${nodeId}" must not declare top-level next.`);
      }

      for (const [outcome, branch] of branches) {
        requireObject(branch, `nodes.${nodeId}.branches.${outcome}`);
        requireString(branch.description, `nodes.${nodeId}.branches.${outcome}.description`);
        requireArray(branch.next, `nodes.${nodeId}.branches.${outcome}.next`);
        for (const target of branch.next) {
          requireString(target, `Route target from "${nodeId}"`);
          routes.push({ source: nodeId, target, label: outcome });
        }
      }
      return routes;
    }

    requireArray(node.next, `nodes.${nodeId}.next`);
    if (Object.hasOwn(node, "branches")) {
      throw new Error(`${node.category} node "${nodeId}" must not declare branches.`);
    }
    for (const target of node.next) {
      requireString(target, `Route target from "${nodeId}"`);
      routes.push({ source: nodeId, target, label: "next" });
    }
    return routes;
  }

  function mergeParallelRoutes(routes) {
    const grouped = new Map();
    for (const route of routes) {
      const key = `${route.source}\u0000${route.target}`;
      const existing = grouped.get(key);
      if (existing) {
        if (!existing.labels.includes(route.label)) {
          existing.labels.push(route.label);
        }
      } else {
        grouped.set(key, {
          source: route.source,
          target: route.target,
          labels: [route.label],
        });
      }
    }
    return [...grouped.values()];
  }

  function topologicalOrder(nodeIds, edges) {
    const indegree = new Map(nodeIds.map((nodeId) => [nodeId, 0]));
    const outgoing = new Map(nodeIds.map((nodeId) => [nodeId, []]));

    for (const edge of edges) {
      outgoing.get(edge.source).push(edge.target);
      indegree.set(edge.target, indegree.get(edge.target) + 1);
    }

    const queue = nodeIds.filter((nodeId) => indegree.get(nodeId) === 0);
    const order = [];
    for (let cursor = 0; cursor < queue.length; cursor += 1) {
      const nodeId = queue[cursor];
      order.push(nodeId);
      for (const target of outgoing.get(nodeId)) {
        indegree.set(target, indegree.get(target) - 1);
        if (indegree.get(target) === 0) {
          queue.push(target);
        }
      }
    }

    if (order.length !== nodeIds.length) {
      const cyclic = nodeIds.filter((nodeId) => indegree.get(nodeId) > 0);
      throw new Error(`Routes must form a DAG. Cycle involves: ${cyclic.join(", ")}.`);
    }
    return { order, outgoing };
  }

  function reachableNodes(entryNodes, outgoing) {
    const reachable = new Set();
    const pending = [...entryNodes];
    while (pending.length > 0) {
      const nodeId = pending.pop();
      if (reachable.has(nodeId)) {
        continue;
      }
      reachable.add(nodeId);
      pending.push(...outgoing.get(nodeId));
    }
    return reachable;
  }

  function buildLayers(order, edges) {
    const incoming = new Map(order.map((nodeId) => [nodeId, []]));
    for (const edge of edges) {
      incoming.get(edge.target).push(edge.source);
    }

    const depthById = {};
    for (const nodeId of order) {
      const parents = incoming.get(nodeId);
      depthById[nodeId] = parents.length === 0
        ? 0
        : Math.max(...parents.map((parent) => depthById[parent] + 1));
    }

    const layers = [];
    for (const nodeId of order) {
      const depth = depthById[nodeId];
      if (!layers[depth]) {
        layers[depth] = [];
      }
      layers[depth].push(nodeId);
    }
    return { depthById, layers };
  }

  function analyzeGraph(graph) {
    requireObject(graph, "Graph");
    requireObject(graph.graph_metadata, "graph_metadata");
    requireObject(graph.policy_sources, "policy_sources");
    requireObject(graph.nodes, "nodes");
    requireArray(graph.entry_nodes, "entry_nodes");

    requireString(graph.graph_metadata.graph_id, "graph_metadata.graph_id");
    if (graph.entry_nodes.length === 0) {
      throw new Error("entry_nodes must contain at least one node ID.");
    }

    const nodeIds = Object.keys(graph.nodes);
    if (nodeIds.length === 0) {
      throw new Error("nodes must contain at least one node.");
    }
    const nodeSet = new Set(nodeIds);

    for (const entryId of graph.entry_nodes) {
      if (!nodeSet.has(entryId)) {
        throw new Error(`Entry node "${entryId}" does not exist.`);
      }
    }

    const routes = [];
    for (const [nodeId, node] of Object.entries(graph.nodes)) {
      requireObject(node, `nodes.${nodeId}`);
      requireString(node.title, `nodes.${nodeId}.title`);
      if (!VALID_CATEGORIES.has(node.category)) {
        throw new Error(
          `Node "${nodeId}" has invalid category "${String(node.category)}".`,
        );
      }

      requireArray(node.policy_refs, `nodes.${nodeId}.policy_refs`);
      for (const policyRef of node.policy_refs) {
        if (!policyRef || !Object.hasOwn(graph.policy_sources, policyRef.source_id)) {
          throw new Error(
            `Node "${nodeId}" references unknown policy source "${String(policyRef?.source_id)}".`,
          );
        }
      }
      routes.push(...collectRoutes(nodeId, node));
    }

    for (const route of routes) {
      if (!nodeSet.has(route.target)) {
        throw new Error(
          `Route "${route.source}" → "${route.target}" targets a missing node.`,
        );
      }
    }

    const edges = mergeParallelRoutes(routes);
    const { order, outgoing } = topologicalOrder(nodeIds, edges);
    const reachable = reachableNodes(graph.entry_nodes, outgoing);
    const unreachable = nodeIds.filter((nodeId) => !reachable.has(nodeId));
    const { depthById, layers } = buildLayers(order, edges);

    return {
      nodeIds,
      edges,
      order,
      depthById,
      layers,
      unreachable,
      routeCount: routes.length,
    };
  }

  return { analyzeGraph };
});
