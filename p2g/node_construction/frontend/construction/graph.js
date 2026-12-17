// Graph pane: pan / zoom, drawGraph (units, chain bands, node enclosures, edges), highlight focus and selection.
// Reads the state declared in construction.js.
const VIEW_PAD = 24, MIN_ZOOM = 0.15, MAX_ZOOM = 2, DOT = 24, MIN_READABLE = 0.55;
let animId = 0;
function applyView() {
  const vp = $('viewport'); if (vp) vp.setAttribute('transform', `translate(${view.x},${view.y}) scale(${view.k})`);
  const s = $('cn-graph-pane').style; s.backgroundSize = `${DOT * view.k}px ${DOT * view.k}px, auto`; s.backgroundPosition = `${view.x}px ${view.y}px, 0 0`;
}
// readable: when the whole graph would shrink below MIN_READABLE, start at that scale from the top-left instead (Fit still shows everything)
function fitTarget(readable) {
  const pane = $('cn-graph-pane'), w = pane.clientWidth || 900, h = pane.clientHeight || 700;
  const kf = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, 1, (w - 2 * VIEW_PAD) / content.w, (h - 2 * VIEW_PAD) / content.h));
  if (readable && kf < MIN_READABLE) return {k: MIN_READABLE, x: VIEW_PAD, y: VIEW_PAD};
  return {k: kf, x: (w - content.w * kf) / 2, y: Math.max(VIEW_PAD, (h - content.h * kf) / 2)};
}
function fit(animate, readable) {
  const to = fitTarget(readable), from = {...view}, id = ++animId;
  if (!animate || typeof requestAnimationFrame !== 'function') { Object.assign(view, to); applyView(); return; }
  const t0 = performance.now();
  const step = now => {
    if (id !== animId) return;
    const t = Math.min(1, (now - t0) / 250), e = 1 - Math.pow(1 - t, 3);
    view = {k: from.k + (to.k - from.k) * e, x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e}; applyView();
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
function zoomAt(f, cx, cy) {
  animId++;
  const k2 = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, view.k * f)), r = k2 / view.k;
  view.x = cx - (cx - view.x) * r; view.y = cy - (cy - view.y) * r; view.k = k2; applyView();
}
const dimQuery = u => query && !((u.id + ' ' + (u.kind === 'decide' ? u.via_text : u.text)).toLowerCase().includes(query));
// Rule units are unclassified (null) until step 2.1, so the chains stage shows them as null; compute code never sees this.
const shownCat = u => u.kind !== 'decide' && sk() === 'chains' ? 'null' : unitCat(u);

function drawGraph() {
  const svg = $('cn-graph-svg'); svg.innerHTML = '';
  const mk = (id, cls) => el('marker', {id, class: cls, markerWidth: 10, markerHeight: 10, refX: 8, refY: 3, markerUnits: 'strokeWidth', orient: 'auto'}, [el('path', {d: 'M0,0 L0,6 L9,3 z'})]);
  const defs = el('defs', {}, [mk('arrow-sequential', 'arrow-sequential'), mk('arrow-conditional', 'arrow-conditional')]);
  svg.appendChild(defs);
  const vp = el('g', {id: 'viewport'}); svg.appendChild(vp);
  const key = sk(), showNodes = key === 'merge' || key === 'json';
  const items = Object.values(G.units).map(u => ({id: u.id, line: u.line}));
  const edges = G.edges.map(e => ({from: e.from, to: e.to, kind: e.label ? 'conditional' : 'sequential', branch: e.label}));
  const L = layoutGraph(items, edges);
  const N = {};
  items.forEach(it => {
    const p = L.pos[it.id], o = G.units[it.id], dec = o.kind === 'decide', text = dec ? o.via_text : o.text;
    N[it.id] = {id: it.id, x: p.x, y: p.y, w: dec ? DW : NW, h: NH, diamond: dec, title: text, full: text, modality: o.modality, inf: it.id.endsWith('_inf')};
  });
  L.sections.forEach(s => vp.appendChild(el('text', {class: 'section-title', x: s.x, y: s.y + 14}, [s.title])));
  if (L.divider) {
    // gradient in user space: a vertical line has no bounding-box width to map onto
    const y1 = LAY.MARGIN, y2 = L.height - LAY.MARGIN;
    defs.appendChild(el('linearGradient', {id: 'divider-fade', gradientUnits: 'userSpaceOnUse', x1: L.divider, y1, x2: L.divider, y2}, [[0, 0], [0.1, 0.55], [0.9, 0.55], [1, 0]].map(([o, a]) => el('stop', {class: 'divider-stop', offset: o, 'stop-opacity': a}))));
    vp.appendChild(el('line', {class: 'section-divider', x1: L.divider, y1, x2: L.divider, y2, stroke: 'url(#divider-fade)'}));
  }

  const F = focus(), ek = e => e.from + '>' + e.to;
  const dimQ = id => dimQuery(G.units[id]);
  const nodeDim = id => (F ? !F.nodes.has(id) : false) || dimQ(id);
  const edgeHl = e => !!F && (F.edges ? F.edges.has(ek(e)) : (F.nodes.has(e.from) || F.nodes.has(e.to)));
  const nodeOf = {};
  if (showNodes) CUR.nodes.forEach(n => n.us.forEach(u => nodeOf[u.id] = n));

  if (showNodes) CUR.nodes.forEach(n => {
    const bs = n.us.map(u => N[u.id]), x0 = Math.min(...bs.map(b => b.x - b.w / 2)) - 8, x1 = Math.max(...bs.map(b => b.x + b.w / 2)) + 8, y0 = Math.min(...bs.map(b => b.y - b.h / 2)) - 9, y1 = Math.max(...bs.map(b => b.y + b.h / 2)) + 9;
    const bad = isWarn(n), viol = n.us.length > 1 && n.ev.p < R.params.tau, st = viol ? 'bad' : (bad ? 'warn' : 'ok');
    const sel = key === 'merge' && selNode === n.nid;
    const eg = el('g', {class: 'encl-group' + (sel ? ' is-highlighted' : '') + ((F && !F.nodes.has(n.us[0].id)) || n.us.every(u => dimQ(u.id)) ? ' is-dimmed' : '')});
    eg.appendChild(el('rect', {class: `encl cat-${nodeCat(n.us)}` + (n.ev.noLLM ? ' nollm' : '') + (sel ? ' sel' : ''), x: x0, y: y0, width: x1 - x0, height: y1 - y0, rx: 12}));
    const lab = el('text', {class: `encl-label ${st}`, x: x0 + 6, y: y0 - 4}, [n.nid + '  P=' + n.ev.p.toFixed(3) + (n.ev.noLLM ? '  no_llm' : '') + (bad ? '  ⚠' : '') + '  ']);
    lab.appendChild(el('tspan', {class: 'encl-cat cat-' + nodeCat(n.us)}, [nodeCat(n.us)]));
    eg.appendChild(lab);
    if (key === 'merge') eg.addEventListener('click', ev => { ev.stopPropagation(); if (!moved) select('node', n.nid); });
    vp.appendChild(eg);
  });

  if (key === 'chains') G.chains.forEach((ch, i) => {
    // a chain hangs in one vertical column, so a padded bounding box is its band
    const bs = ch.map(id => N[id]), x0 = Math.min(...bs.map(b => b.x - b.w / 2)) - 10, x1 = Math.max(...bs.map(b => b.x + b.w / 2)) + 10, y0 = Math.min(...bs.map(b => b.y - b.h / 2)) - 20, y1 = Math.max(...bs.map(b => b.y + b.h / 2)) + 8;
    const sel = selChain === i;
    const cg = el('g', {class: 'chain-band chain-c' + (i % 10) + (sel ? ' is-highlighted' : '') + (selChain !== null && !sel ? ' is-dimmed' : '')});
    cg.appendChild(el('rect', {class: 'chain-rect', x: x0, y: y0, width: x1 - x0, height: y1 - y0, rx: 14}));
    cg.appendChild(el('text', {class: 'chain-label', x: x0 + 9, y: y0 + 13}, ['Chain ' + (i + 1) + ' · ' + ch.length + (ch.length > 1 ? ' units' : ' unit')]));
    cg.addEventListener('click', ev => { ev.stopPropagation(); if (!moved) select('chain', i); });
    vp.appendChild(cg);
  });

  const obstacles = Object.values(N).map(n => ({left: n.x - n.w / 2, right: n.x + n.w / 2, top: n.y - n.h / 2, bottom: n.y + n.h / 2}));
  const eg = el('g', {}); vp.appendChild(eg);
  edges.forEach(e => drawEdge(eg, N[e.from], N[e.to], {...e, hl: edgeHl(e), dim: F ? !edgeHl(e) : (dimQ(e.from) || dimQ(e.to))}, obstacles));

  const fTag = u => {
    if (u.kind === 'decide') { const f = FEATURES.conds[u.id]; return [f.memory_fields.length ? 'mem' : '', f.llm_required ? 'llm' : '', u.memory_operand_count ? 'read' : '', u.env_operand_count ? 'env' : ''].filter(Boolean).join('·'); }
    const f = FEATURES.rules[u.id]; return [f.memory_fields.length ? 'mem' : '', f.llm_required ? 'llm' : '', f.tools.length ? 'tool' : '', f.speak_to_user ? 'say' : ''].filter(Boolean).join('·');
  };
  items.forEach(it => {
    const id = it.id, n = N[id], hl = !!F && F.nodes.has(id);
    const u = G.units[id], o = {cat: shownCat(u), hl, dim: nodeDim(id)};
    if (key === 'chains') o.onclick = () => { if (selChain === chainOf(id) && selChainUnit !== id) { hideDetail = false; selChainUnit = id; render(); } else { select('chain', chainOf(id)); selChainUnit = selChain === null ? null : id; render(); } };
    if (key === 'features') { o.extra = fTag(u); o.onclick = () => select(u.kind === 'decide' ? 'cond' : 'unit', id); }
    if (key === 'score' || key === 'merge' || key === 'json') { const b = CTX.b[id]; o.bar = Math.min(1, b / 0.35); o.extra = 'b=' + b.toFixed(3); }
    if (key === 'score') o.onclick = () => select('unit', id);
    if (key === 'merge') o.onclick = () => select('node', nodeOf[id].nid);
    drawNode(vp, n, o);
  });
  content = {w: L.width, h: L.height};
  if (needFit) { fit(false, true); needFit = false; } else applyView();
}

const ekey = (a, b) => a + '>' + b;
// What is highlighted for the current selection: {nodes: Set of ids, edges: Set of 'from>to' | null (= every incident edge)} or null.
function focus() {
  const key = sk();
  if (key === 'features') { const id = selCond || selUnit; return id && G.units[id] ? {nodes: new Set([id]), edges: null} : null; }
  if (key === 'chains' && selChain !== null && G.chains[selChain]) { const s = new Set(G.chains[selChain]); return {nodes: s, edges: new Set(G.edges.filter(e => s.has(e.from) && s.has(e.to)).map(e => ekey(e.from, e.to)))}; }
  if (key === 'score' && selUnit && G.units[selUnit]) return {nodes: new Set([selUnit]), edges: null};
  if (key === 'merge' && selNode) { const n = CUR.nodes.find(n => n.nid === selNode); if (n) return {nodes: new Set(n.us.map(u => u.id)), edges: null}; }
  return null;
}
function clearSel() { selUnit = selCond = selNode = selChain = selChainUnit = null; render(); }
function select(kind, id) {
  hideDetail = false;
  if (kind === 'unit') { selUnit = selUnit === id ? null : id; selCond = null; }
  if (kind === 'cond') { selCond = selCond === id ? null : id; selUnit = null; }
  if (kind === 'node') selNode = selNode === id ? null : id;
  if (kind === 'chain') { selChain = selChain === id ? null : id; selChainUnit = null; }
  render();
}
