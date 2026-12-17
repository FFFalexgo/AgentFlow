// SVG / DOM primitives: element helpers, pills, label placement, edges and nodes. No graph state except `moved` (construction.js).
const SVGNS = 'http://www.w3.org/2000/svg';
const $ = id => document.getElementById(id);
const NW = LAY.NW, NH = LAY.NH, DW = LAY.DW;
const el = (n, a, kids) => {
  const e = document.createElementNS(SVGNS, n);
  Object.entries(a || {}).forEach(([k, v]) => e.setAttribute(k, v));
  (kids || []).forEach(k => e.appendChild(typeof k === 'string' ? document.createTextNode(k) : k));
  return e;
};
const short = (s, n) => s.length > n ? s.slice(0, n - 1) + '…' : s;
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const idHtml = s => esc(s).replace(/\+/g, '+<wbr>'); // a long Decide id may wrap after each +

// yes / no have fixed colours; any other branch value gets the next of 6 palette colours by first appearance
const BR_OTHER = new Map();
const BR_CLASS = b => {
  if (b === 'yes' || b === 'no') return 'pill-branch-' + b;
  if (!BR_OTHER.has(b)) BR_OTHER.set(b, BR_OTHER.size);
  return 'pill-branch-c' + (BR_OTHER.get(b) % 6);
};
const pillW = t => Math.min(90, Math.round(t.length * 5.4 + 12));
function pill(parent, x, y, text, cls) {
  const w = pillW(text), g = el('g', {class: 'pill ' + cls});
  g.appendChild(el('rect', {class: 'pill-bg', x, y, width: w, height: 14, rx: 7}));
  g.appendChild(el('text', {class: 'pill-text', x: x + w / 2, y: y + 10, 'text-anchor': 'middle'}, [text]));
  parent.appendChild(g); return w;
}
function wrapLines(text, n, maxLines) {
  const words = String(text).split(/\s+/).filter(Boolean).flatMap(w => w.match(new RegExp('.{1,' + n + '}', 'g')) || []);
  const lines = []; let cur = '';
  words.forEach(w => { const c = cur ? cur + ' ' + w : w; if (c.length > n && cur) { lines.push(cur); cur = w; } else cur = c; });
  if (cur) lines.push(cur);
  if (lines.length <= maxLines) return lines;
  const v = lines.slice(0, maxLines); v[maxLines - 1] = short(v[maxLines - 1] + '…', n); return v;
}
// point where the line from the node centre towards (tx, ty) leaves the node (rectangle, or diamond for Decide)
function boundary(n, tx, ty) {
  const dx = tx - n.x, dy = ty - n.y;
  if (!dx && !dy) return {x: n.x, y: n.y};
  const hw = n.w / 2, hh = n.h / 2;
  const s = n.diamond ? 1 / (Math.abs(dx) / hw + Math.abs(dy) / hh) : Math.min(dx ? hw / Math.abs(dx) : Infinity, dy ? hh / Math.abs(dy) : Infinity);
  return {x: n.x + dx * s, y: n.y + dy * s};
}
const boxesOverlap = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
const LBL_H = 11;
// the label is only a pill, so its box is `w` wide; the text anchor decides which side of x it extends to
const labelBox = (x, y, anchor, w) => {
  const left = anchor === 'start' ? x : anchor === 'end' ? x - w : x - w / 2;
  return {left, right: left + w, top: y - 8, bottom: y - 8 + LBL_H};
};
// try spots near the arrowhead and take the first that avoids nodes and earlier labels
function placeLabel(s, e, w, obstacles) {
  const dx = e.x - s.x, dy = e.y - s.y, len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
  let nx = -uy, ny = ux;
  if (nx < 0 || (nx === 0 && ny < 0)) { nx = -nx; ny = -ny; }
  const sideways = nx > 0.35, cands = [];
  for (let step = 0; step < 4; step++) {
    const back = 18 + step * (LBL_H + 4);
    for (const side of [1, -1]) {
      cands.push({x: e.x - ux * back + side * nx * 8, y: e.y - uy * back + side * ny * (sideways ? 8 : 14), anchor: sideways ? (side === 1 ? 'start' : 'end') : 'middle'});
    }
  }
  for (const r of [30, 50, 70]) {
    for (const [a, b] of [[0, -1], [0, 1], [1, 0], [-1, 0], [1, -1], [-1, -1], [1, 1], [-1, 1]]) {
      const k = Math.hypot(a, b);
      cands.push({x: e.x + a / k * r, y: e.y + b / k * r, anchor: a > 0 ? 'start' : a < 0 ? 'end' : 'middle'});
    }
  }
  for (const c of cands) {
    c.box = labelBox(c.x, c.y, c.anchor, w);
    if (!obstacles.some(o => boxesOverlap(c.box, o))) return c;
  }
  cands[0].box = labelBox(cands[0].x, cands[0].y, cands[0].anchor, w);
  return cands[0];
}
// ed: {from, to, kind, branch, hl, dim}; a branch edge carries a rounded pill with the branch value
function drawEdge(parent, A, B, ed, obstacles) {
  const s = boundary(A, B.x, B.y), e = boundary(B, A.x, A.y);
  const g = el('g', {class: 'edge-group edge-' + ed.kind + (ed.hl ? ' is-highlighted' : '') + (ed.dim ? ' is-dimmed' : '')});
  g.appendChild(el('path', {class: 'edge-path', d: `M${s.x},${s.y} L${e.x},${e.y}`, 'marker-end': `url(#arrow-${ed.kind})`}));
  if (ed.branch) {
    const label = short(ed.branch, 10), w = pillW(label) + 5;
    const pl = placeLabel(s, e, w, obstacles); obstacles.push(pl.box);
    const lg = el('g', {class: 'edge-label-group'}), b = pl.box;
    lg.appendChild(el('rect', {class: 'edge-label-bg', x: b.left - 3, y: b.top - 2, width: b.right - b.left + 6, height: b.bottom - b.top + 4, rx: 3}));
    pill(lg, b.left, b.top - 3, label, 'pill-branch ' + BR_CLASS(ed.branch));
    g.appendChild(lg);
  }
  parent.appendChild(g);
}
function shapeEl(cat, x, y, w, h) {
  const a = {class: 'node-shape'};
  if (cat === 'decide') return el('polygon', {...a, points: `${x + w / 2},${y} ${x + w},${y + h / 2} ${x + w / 2},${y + h} ${x},${y + h / 2}`});
  if (cat === 'observe') return el('path', {...a, d: `M${x + 12},${y} H${x + w - 16} L${x + w},${y + 16} V${y + h - 12} Q${x + w},${y + h} ${x + w - 12},${y + h} H${x + 12} Q${x},${y + h} ${x},${y + h - 12} V${y + 12} Q${x},${y} ${x + 12},${y} Z`});
  return el('rect', {...a, x, y, width: w, height: h, rx: 12});
}
// One node, coloured by its category. o: {cat, extra, bar, hl, dim, onclick}
function drawNode(parent, n, o) {
  const dec = n.diamond, cat = o.cat;
  const g = el('g', {class: 'node-group cat-' + cat + (n.inf ? ' is-inf' : '') + (o.hl ? ' is-highlighted' : '') + (o.dim ? ' is-dimmed' : ''), 'data-node-id': n.id, tabindex: 0, role: 'button'});
  const x = n.x - n.w / 2, y = n.y - n.h / 2, h = n.h, cx = n.x;
  g.appendChild(shapeEl(cat, x, y, n.w, h));
  const txt = (cls, tx, ty, s, anchor) => g.appendChild(el('text', {class: cls, x: tx, y: ty, ...(anchor ? {'text-anchor': anchor} : {})}, [s]));
  const bar = (bx, by, bw) => { g.appendChild(el('rect', {class: 'diff-track', x: bx, y: by, width: bw, height: 3, rx: 1.5})); g.appendChild(el('rect', {class: 'diff-fill', x: bx, y: by, width: bw * o.bar, height: 3, rx: 1.5})); };
  // Fixed slots (same in every step): category / meta row (extra) / title / id / bar
  if (dec) {
    txt('node-category', cx, n.y - 32, 'decide', 'middle');
    if (o.extra) txt('node-extra mid', cx, n.y - 21, o.extra, 'middle');
    wrapLines(n.title, 22, 2).forEach((t, i) => txt('node-title', cx, n.y - 5 + i * 13, t, 'middle'));
    txt('node-id', cx, n.y + 22, short(n.id, 26), 'middle');
    if (o.bar !== undefined) bar(cx - 16, n.y + 36, 32);
  } else {
    const t = (n.modality || 'rule').replace('_', ' ');
    pill(g, x + 8, y + 8, t, 'pill-neutral');
    txt('node-category right', x + n.w - 8, y + 18, cat, 'end');
    if (o.extra) txt('node-extra', x + n.w - 8, y + 30, o.extra, 'end');
    wrapLines(n.title, 18, 3).forEach((l, i) => txt('node-title', cx, y + 47 + i * 13, l, 'middle'));
    txt('node-id', cx, y + h - 8, n.id, 'middle');
    if (o.bar !== undefined) bar(x + 14, y + h - 5, n.w - 28);
  }
  g.appendChild(el('title', {}, [n.id + ' [' + cat + '] — ' + n.full]));
  const act = () => { if (!moved && o.onclick) o.onclick(); };
  g.addEventListener('click', ev => { ev.stopPropagation(); act(); });
  g.addEventListener('keydown', ev => { if (ev.key === 'Enter') act(); });
  parent.appendChild(g);
}
