// Waterfall layout: each connected flow is a tidy top-down tree, flows are packed into side-by-side lanes,
// and nodes without any edge go into a separate "Unconnected" section on the right. No DOM access.
const LAY = {NW: 128, NH: 116, DW: 170, ROW: 150, COL: 170, MARGIN: 40, LANES: 4, LANE_GAP: 130, BLOCK_GAP: 16, SPACING: 1.05, MIN_GAP: 1.05, TITLE_H: 34, SECTION_GAP: 120, ISO_ROW: 130, ISO_COLS: 2};

// items: [{id, line}], edges: [{from, to, branch}]
// returns {pos: {id: {x, y}} (node centres), sections, divider, width, height}
function layoutGraph(items, edges) {
  const byId = new Map(items.map(i => [i.id, i]));
  const es = edges.filter(e => byId.has(e.from) && byId.has(e.to));
  const out = new Map(items.map(i => [i.id, []])), inc = new Map(items.map(i => [i.id, []]));
  es.forEach(e => { out.get(e.from).push(e); inc.get(e.to).push(e); });
  const byLine = (a, b) => a.line - b.line || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);

  // longest-path layers
  const indeg = new Map(items.map(i => [i.id, inc.get(i.id).length])), layer = new Map(items.map(i => [i.id, 0]));
  const queue = items.filter(i => !indeg.get(i.id)).map(i => i.id);
  while (queue.length) {
    const id = queue.shift();
    out.get(id).forEach(e => { layer.set(e.to, Math.max(layer.get(e.to), layer.get(id) + 1)); indeg.set(e.to, indeg.get(e.to) - 1); if (!indeg.get(e.to)) queue.push(e.to); });
  }

  // connected components
  const par = new Map(items.map(i => [i.id, i.id]));
  const find = x => { while (par.get(x) !== x) { par.set(x, par.get(par.get(x))); x = par.get(x); } return x; };
  es.forEach(e => par.set(find(e.from), find(e.to)));
  const comps = new Map();
  items.forEach(i => { const r = find(i.id); if (!comps.has(r)) comps.set(r, []); comps.get(r).push(i); });

  const blocks = [], isolated = [];
  for (const members of comps.values()) {
    if (members.length === 1) { isolated.push(members[0]); continue; }
    const ids = new Set(members.map(m => m.id));
    // each node hangs under its deepest parent, so a merge node lands below all of its parents
    const incoming = new Map();
    es.forEach(e => { if (ids.has(e.from)) { if (!incoming.has(e.to)) incoming.set(e.to, []); incoming.get(e.to).push(e); } });
    const rank = e => e.branch === 'yes' ? 0 : 1;
    const kidsOf = new Map(members.map(m => [m.id, []])), roots = [];
    members.forEach(m => {
      const ps = (incoming.get(m.id) || []).slice().sort((a, b) => layer.get(b.from) - layer.get(a.from) || byLine(byId.get(a.from), byId.get(b.from)));
      if (!ps.length) roots.push(m); else kidsOf.get(ps[0].from).push({node: m, edge: ps[0]});
    });
    roots.sort(byLine);
    // contour = row -> {l, r} extent of node centres relative to the subtree root
    const placeSide = (contours, minGap, minStep) => {
      const merged = new Map(), offsets = [];
      contours.forEach((c, idx) => {
        let off = idx === 0 ? 0 : offsets[idx - 1] + minStep;
        for (const [row, ext] of c) if (merged.has(row)) off = Math.max(off, merged.get(row).r - ext.l + minGap);
        offsets.push(off);
        for (const [row, ext] of c) { const s = {l: ext.l + off, r: ext.r + off}, ex = merged.get(row); merged.set(row, ex ? {l: Math.min(ex.l, s.l), r: Math.max(ex.r, s.r)} : s); }
      });
      return {offsets, merged};
    };
    const rel = new Map(), kids = new Map();
    const sub = node => {
      const ks = kidsOf.get(node.id).sort((a, b) => rank(a.edge) - rank(b.edge) || byLine(a.node, b.node));
      const contour = new Map([[layer.get(node.id), {l: 0, r: 0}]]);
      kids.set(node.id, ks.map(k => k.node));
      if (!ks.length) return contour;
      const {offsets, merged} = placeSide(ks.map(k => sub(k.node)), LAY.MIN_GAP, LAY.SPACING);
      const centre = (offsets[0] + offsets[offsets.length - 1]) / 2;
      ks.forEach((k, i) => rel.set(k.node.id, offsets[i] - centre));
      for (const [row, ext] of merged) contour.set(row, {l: ext.l - centre, r: ext.r - centre});
      return contour;
    };
    const rootPlacement = placeSide(roots.map(sub), LAY.MIN_GAP, LAY.MIN_GAP);
    roots.forEach((r, i) => rel.set(r.id, rootPlacement.offsets[i]));
    const col = new Map(); let minCol = Infinity, maxCol = -Infinity;
    const assign = (node, parentCol) => { const c = parentCol + rel.get(node.id); col.set(node.id, c); minCol = Math.min(minCol, c); maxCol = Math.max(maxCol, c); kids.get(node.id).forEach(k => assign(k, c)); };
    roots.forEach(r => assign(r, 0));
    const rows = Math.max(...members.map(m => layer.get(m.id))) + 1;
    blocks.push({
      members, width: (maxCol - minCol + 1) * LAY.COL, height: rows * LAY.ROW,
      local: new Map(members.map(m => [m.id, {x: (col.get(m.id) + 0.5 - minCol) * LAY.COL, y: layer.get(m.id) * LAY.ROW + LAY.ROW / 2}])),
      firstLine: Math.min(...members.map(m => m.line))
    });
  }
  blocks.sort((a, b) => a.firstLine - b.firstLine);
  isolated.sort(byLine);

  // each block goes into the currently shortest lane, in policy order
  const lanes = Array.from({length: LAY.LANES}, () => ({bottom: LAY.MARGIN + LAY.TITLE_H, width: LAY.COL, placed: []}));
  blocks.forEach(b => {
    const lane = lanes.reduce((s, c) => c.bottom < s.bottom ? c : s);
    lane.placed.push({b, y: lane.bottom}); lane.bottom += b.height + LAY.BLOCK_GAP; lane.width = Math.max(lane.width, b.width);
  });
  const pos = {}; let laneX = LAY.MARGIN;
  lanes.forEach(lane => {
    if (!lane.placed.length) return;
    lane.placed.forEach(({b, y}) => b.members.forEach(m => { const l = b.local.get(m.id); pos[m.id] = {x: laneX + l.x, y: y + l.y}; }));
    laneX += lane.width + LAY.LANE_GAP;
  });

  const sections = [], res = {pos, sections, divider: null};
  if (blocks.length) sections.push({title: `Connected (${blocks.reduce((n, b) => n + b.members.length, 0)} units, ${blocks.length} flows)`, x: LAY.MARGIN, y: LAY.MARGIN});
  if (isolated.length) {
    const sx = blocks.length ? laneX - LAY.LANE_GAP + LAY.SECTION_GAP : LAY.MARGIN;
    if (blocks.length) res.divider = sx - LAY.SECTION_GAP / 2;
    sections.push({title: `Unconnected (${isolated.length} units)`, x: sx, y: LAY.MARGIN});
    isolated.forEach((m, i) => { pos[m.id] = {x: sx + (i % LAY.ISO_COLS) * LAY.COL + LAY.COL / 2, y: LAY.MARGIN + LAY.TITLE_H + Math.floor(i / LAY.ISO_COLS) * LAY.ISO_ROW + LAY.ISO_ROW / 2}; });
  }
  const ps = Object.values(pos);
  res.width = Math.max(...ps.map(p => p.x)) + LAY.COL / 2 + LAY.MARGIN;
  res.height = Math.max(...ps.map(p => p.y)) + LAY.ROW / 2 + LAY.MARGIN;
  return res;
}
