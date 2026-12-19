"use strict";

(() => {
  let graph = null;
  let registry = null;
  let selectedNodeId = null;
  let selectedBlockId = null;
  let activePackage = null;

  async function post(path, body) {
    const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || `Request failed (${response.status}).`);
    return value;
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[character]);
  }

  function nodeBlockIds(node) {
    return node ? node.policy_refs.flatMap((reference) => reference.block_refs || []) : [];
  }

  async function load(packagePath) {
    if (!packagePath || packagePath === activePackage) return;
    try {
      [graph, registry] = await Promise.all([post("/api/graph", { package: packagePath }), post("/api/registration", { package: packagePath })]);
      activePackage = packagePath;
      selectedNodeId = null;
      selectedBlockId = null;
      removeEmbed();
      ensureRender();
    } catch {
      removeEmbed();
    }
  }

  function removeEmbed() {
    document.getElementById("block-review-embed")?.remove();
  }

  function policyTrigger() {
    return [...document.querySelectorAll('[data-slot="tabs-trigger"]')].find((element) => element.textContent.trim() === "Policy") || null;
  }

  function policyPanel() {
    const trigger = policyTrigger();
    if (!trigger) return null;
    return [...document.querySelectorAll('[data-slot="tabs-content"]')].find((element) => element.getAttribute("aria-labelledby") === trigger.id) || null;
  }

  function activatePolicyTab(retries = 8) {
    const trigger = policyTrigger();
    if (trigger) {
      if (trigger.getAttribute("data-active") === null) trigger.click();
      return;
    }
    if (retries > 0) requestAnimationFrame(() => activatePolicyTab(retries - 1));
  }

  function orderPolicyFirst() {
    const trigger = policyTrigger();
    if (trigger && trigger.style.order !== "-1") trigger.style.order = "-1";
  }

  function buildMarkup() {
    const referenced = new Set(Object.values(graph.nodes).flatMap(nodeBlockIds));
    const selectedNode = selectedNodeId ? graph.nodes[selectedNodeId] : null;
    const highlighted = new Set(nodeBlockIds(selectedNode));
    const reverseNodes = selectedBlockId ? Object.entries(graph.nodes).filter(([, node]) => nodeBlockIds(node).includes(selectedBlockId)) : [];
    const reverse = selectedBlockId
      ? `<div class="block-review-reverse"><span><strong>${escapeHtml(selectedBlockId)}</strong> referenced by ${reverseNodes.length ? reverseNodes.map(([id, node]) => `<button data-block-review-node="${escapeHtml(id)}">${escapeHtml(node.title)}</button>`).join("") : "no nodes"}</span><button class="block-review-clear" data-block-review-clear>Clear</button></div>`
      : "";
    const blocks = registry.blocks.map((block) => {
      const state = block.classification === "info" ? "is-info" : referenced.has(block.block_id) ? "is-referenced" : "is-unreferenced";
      const selected = highlighted.has(block.block_id) || selectedBlockId === block.block_id;
      const lines = block.text.replace(/\r/g, "").split("\n");
      if (lines.at(-1) === "") lines.pop();
      const content = lines.map((line, index) => `<span class="block-review-line"><span class="block-review-line-number">${block.section_covered.line_range.start + index}</span><span>${escapeHtml(line || " ")}</span></span>`).join("");
      return `<section class="block-review-block ${state}${selected ? " is-highlighted" : ""}" id="block-review-${block.block_id}" data-block-review-block="${block.block_id}" tabindex="0" role="button" aria-label="${block.block_id}, lines ${block.section_covered.line_range.start} to ${block.section_covered.line_range.end}"><span class="block-review-locator">${block.block_id} · lines ${block.section_covered.line_range.start}-${block.section_covered.line_range.end} · ${block.classification === "info" ? "information" : state.slice(3)}</span><pre class="block-review-lines">${content}</pre></section>`;
    }).join("");
    const uncovered = registry.blocks.filter((block) => !block.classification && !referenced.has(block.block_id)).length;
    const summary = `<div class="block-review-summary">${referenced.size} referenced blocks, ${uncovered} unreferenced executable blocks</div>`;
    return `${reverse}${summary}<div class="block-review-list">${blocks}</div>`;
  }

  function scrollToTarget() {
    const selectedNode = selectedNodeId ? graph.nodes[selectedNodeId] : null;
    const targetId = selectedBlockId || (selectedNode ? nodeBlockIds(selectedNode)[0] : null);
    if (targetId) document.getElementById(`block-review-${targetId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function wireEmbed(embed) {
    embed.querySelectorAll("[data-block-review-block]").forEach((element) => {
      const select = () => { selectedBlockId = element.dataset.blockReviewBlock; ensureRender(true); };
      element.addEventListener("click", select);
      element.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(); } });
    });
    embed.querySelectorAll("[data-block-review-node]").forEach((element) => element.addEventListener("click", () => selectNode(element.dataset.blockReviewNode)));
    embed.querySelector("[data-block-review-clear]")?.addEventListener("click", () => { selectedBlockId = null; ensureRender(true); });
  }

  function ensureRender(force = false) {
    if (!graph || !registry) return;
    const panel = policyPanel();
    if (!panel) return;
    const viewport = panel.querySelector('[data-slot="scroll-area-viewport"]') || panel;
    viewport.classList.add("block-review-host");
    let embed = viewport.querySelector("#block-review-embed");
    const key = `${activePackage}|${selectedNodeId || ""}|${selectedBlockId || ""}`;
    if (embed && embed.dataset.key === key && !force) return;
    if (!embed) {
      embed = document.createElement("div");
      embed.id = "block-review-embed";
      embed.className = "block-review-embed";
      viewport.appendChild(embed);
    }
    embed.dataset.key = key;
    embed.innerHTML = buildMarkup();
    wireEmbed(embed);
    scrollToTarget();
  }

  function selectNode(nodeId) {
    selectedNodeId = nodeId;
    selectedBlockId = null;
    activatePolicyTab();
    requestAnimationFrame(() => ensureRender(true));
  }

  function bindGraphNodes() {
    if (!graph) return;
    document.querySelectorAll(".graph-node[data-node-id]").forEach((element) => {
      if (element.dataset.blockReviewBound) return;
      element.dataset.blockReviewBound = "true";
      element.addEventListener("click", () => selectNode(element.dataset.nodeId));
      element.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") selectNode(element.dataset.nodeId);
      });
    });
  }

  document.addEventListener("click", (event) => {
    const target = event.target.closest("button");
    if (!target || !graph) return;
    const packagePath = target.getAttribute("title");
    if (packagePath?.startsWith("graph/")) load(packagePath);
  }, true);

  const observer = new MutationObserver(() => {
    const active = document.querySelector(".graph-picker-option[aria-pressed='true']");
    const packagePath = active?.getAttribute("title");
    if (packagePath && !activePackage) load(packagePath);
    bindGraphNodes();
    orderPolicyFirst();
    ensureRender();
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
})();