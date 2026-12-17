// Stages 1-5: global state, render loop and input events. The app (app/app.js) drives it through window.Construction
// (init / rebase / setStage / setQuery / getResult). Classic scripts, loaded in order: core/api, core/format, layout, stages, draw, graph, panels, construction.
//
// The page computes nothing: R is the last result of the backend (POST /compute) and the globals G, CUR, CTX, FEATURES, DATA are views onto it
// for the drawing code. A slider or φ checkbox change updates P / EDITS, then a debounced request fetches a new result; only the latest answer is
// drawn, and the previous graph stays on screen meanwhile. The selection and view state below is shared by graph.js and panels.js.
const stageEl = document.getElementById('stage-construction');
let R = null; // the last result of the backend
let G = null, CUR = null, CTX = null, FEATURES = null, DATA = null; // views onto R, see bind()
let stage = 0; // index into STAGES
let selUnit = null, selCond = null, selNode = null, selChain = null, selChainUnit = null;
let query = '', hideDetail = false, needFit = true, moved = false;
let view = {x: 10, y: 10, k: 1}, content = {w: 800, h: 600};
const PARAM_DEFAULTS = {aM: 5, c: 4, k: 5, tau: 0.8, lam: 0.1, mu: 0.3};
const P = Object.assign({}, PARAM_DEFAULTS); // the slider values
let PARAM_BASE = Object.assign({}, PARAM_DEFAULTS); // what reset returns to: the params the loaded or saved result came with
let EDITS = {}; // φ checkbox edits not saved yet: {unit_id: {llm_required?, update_memory?, speak_to_user?}}
let M = null; // what the app passed to init: {dataset: () => request dataset, result, saved}
// A partition taken from node.json stays in use while the params and edits are exactly as loaded; any change switches back to the dp.
let SAVED_PARTITION = false;
let savedKey = null; // stateKey() as last saved or loaded; null = nothing on disk yet
const stateKey = () => JSON.stringify([P.aM, P.c, P.k, P.tau, P.lam, P.mu, EDITS]);
const unchanged = () => Object.keys(EDITS).length === 0 && Object.keys(PARAM_BASE).every(k => PARAM_BASE[k] === P[k]);
const chainOf = id => G.chains.findIndex(c => c.includes(id));
const hasSelection = () => !!(selUnit || selCond || selNode || selChain !== null);
const announce = (state, detail) => document.dispatchEvent(new CustomEvent('construction:status', {detail: {state, ...detail}}));

// Builds the views the drawing code reads from a backend result.
function bind(r) {
  R = r;
  const units = {}, succ = {}, pred = {};
  r.units.forEach(u => { units[u.id] = u; succ[u.id] = []; pred[u.id] = []; });
  r.edges.forEach(e => { succ[e.from].push(e); pred[e.to].push(e); });
  G = {units, edges: r.edges, chains: r.chains, errors: r.errors, succ, pred};
  DATA = {rules: r.rules, info: r.info};
  FEATURES = {rules: {}, conds: {}}; // the unit fields (2.1), keyed like the unit
  r.units.forEach(u => { (u.kind === 'decide' ? FEATURES.conds : FEATURES.rules)[u.id] = u; });
  CTX = {phi: r.phi, b: r.b, infoTotal: r.ctx.infoTotal};
  CUR = {nodes: r.nodes.map(n => ({...n, us: n.ids.map(id => units[id])})), valid: r.valid};
}

// ---------- backend round trips ----------
const latest = Api.latestOnly();
async function recompute() {
  announce('computing');
  try {
    const sent = stateKey();
    const reply = await latest(() => Api.compute({dataset: M.dataset(), params: {...P}, edits: EDITS, use_saved_partition: SAVED_PARTITION && unchanged()}));
    if (reply.stale) return;
    const {result} = reply.value;
    if (!result) throw new Error('The backend returned no result.');
    if (sent !== stateKey()) return; // reset or save in between: a newer request is on its way or not needed
    bind(result);
    if (!CUR.nodes.some(n => n.nid === selNode)) selNode = null;
    render();
    announce('ready', {summary: result.summary});
  } catch (error) {
    announce('error', {message: error.findings?.length ? error.findings.filter(f => f.level === 'error').slice(0, 3).map(f => f.text).join(' ') : (error.message || String(error))});
  }
}
const recomputeSoon = Api.debounce(recompute);

function render() {
  setChips(); setDesc(); setParams();
  const chains = sk() === 'chains';
  $('lg-feat').hidden = !chains;
  $('lg-null').hidden = $('lg-null-inf').hidden = !chains;
  stageEl.querySelectorAll('.lg-po').forEach(r => { r.hidden = chains; });
  $('lg-ftags').hidden = sk() !== 'features';
  $('lg-diff').hidden = !atKeys('score', 'merge', 'json');
  $('lg-encl').hidden = !atKeys('merge', 'json');
  drawGraph(); renderPanel();
  document.dispatchEvent(new CustomEvent('construction:rendered'));
}

// ---------- events ----------
$('cn-detail-close').onclick = () => { hideDetail = true; clearSel(); };
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !stageEl.hidden && hasSelection()) clearSel(); });
$('cn-graph-pane').addEventListener('click', () => { if (!moved && hasSelection()) clearSel(); });
const paneCenter = () => { const p = $('cn-graph-pane'); return [(p.clientWidth || 900) / 2, (p.clientHeight || 600) / 2]; };
$('cn-zoom-fit').onclick = () => fit(true, false);
$('cn-zoom-in').onclick = () => zoomAt(1.2, ...paneCenter());
$('cn-zoom-out').onclick = () => zoomAt(1 / 1.2, ...paneCenter());
(() => {
  const pane = $('cn-graph-pane'); let drag = null;
  pane.addEventListener('pointerdown', e => { if (e.button !== 0) return; animId++; drag = {x: e.clientX, y: e.clientY, vx: view.x, vy: view.y}; moved = false; });
  window.addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!moved && Math.hypot(dx, dy) > 4) { moved = true; pane.classList.add('is-panning'); }
    if (moved) { view.x = drag.vx + dx; view.y = drag.vy + dy; applyView(); }
  });
  window.addEventListener('pointerup', () => { drag = null; pane.classList.remove('is-panning'); setTimeout(() => { moved = false; }, 0); });
  pane.addEventListener('wheel', e => { e.preventDefault(); const r = pane.getBoundingClientRect(); zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top); }, {passive: false});
})();
// keep the floating detail card above the legend instead of moving the legend
{
  const lg = stageEl.querySelector('.legend'), wrap = lg.parentElement;
  const sync = () => wrap.style.setProperty('--legend-h', (lg.offsetHeight + 12) + 'px');
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(sync).observe(lg);
  lg.addEventListener('toggle', sync);
  sync();
}

// ---------- interface for app/app.js (stages are numbered 1-5 there) ----------
const resetSelection = () => { hideDetail = false; needFit = true; selUnit = selCond = selNode = selChain = selChainUnit = null; };
function applyStage(n) {
  stage = Math.max(0, Math.min(STAGES.length - 1, n - 1));
  resetSelection();
  if (R) render();
}
window.Construction = {
  // State only, nothing is drawn (the section may be hidden); setStage(n) draws.
  // m = {dataset: () => the request dataset, result: the backend result, saved: is node.json / params.json on disk}
  init(m) {
    M = m;
    bind(m.result);
    Object.assign(P, PARAM_DEFAULTS, m.result.params);
    PARAM_BASE = Object.assign({}, P);
    EDITS = {};
    SAVED_PARTITION = m.result.partition_source === 'node.json';
    savedKey = m.saved ? stateKey() : null;
    $('params').dataset.built = '';
    query = '';
    resetSelection();
  },
  // {params, edits, ruleIds, useSavedPartition, dirty} of what is on screen, or null before the first init
  getResult() {
    if (!R) return null;
    return {params: {...P}, edits: EDITS, ruleIds: R.rules.map(r => r.id), useSavedPartition: SAVED_PARTITION && unchanged(), dirty: stateKey() !== savedKey};
  },
  // The files on disk now hold what is on screen: edits are part of them, the saved params are the new reset point.
  rebase() {
    EDITS = {}; PARAM_BASE = Object.assign({}, P); SAVED_PARTITION = true; savedKey = stateKey();
    if (R) { announce('ready', {summary: R.summary}); render(); }
  },
  setStage: applyStage,
  setQuery(q) { query = q.trim().toLowerCase(); if (R) render(); },
};
