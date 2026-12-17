// Side panel: header chips, parameter sliders, per-stage tables and the detail card. Builds HTML strings from the compute state.
const PHI_LABEL = {
  llm_required: 'LLM required', update_memory: 'Update memory', env_operand_count: 'Env operand count',
  memory_operand_count: 'Memory operand count', condition_count: 'Condition count', branches: 'Branches',
  nesting_depth: 'Nesting depth', speak_to_user: 'Speak to the user', tool_count: 'Tool count'
};
// Executor category: decide for Decide units; a Rule unit is null in step 1 and observe / process from step 2.1 on; a node takes decide > process > observe.
const catWhy = u => {
  if (u.kind === 'decide') return 'Each condition is a Decide unit, so its type is always decide';
  if (unitCat(u) === 'null') return 'Not classified at step 1; step 2 fills in observe or process';
  if (u.category === 'observe') return 'Gets facts or evidence (read-only tools / asks the user for information)';
  return 'Transforms, computes, changes external state through tools, tells the user a result or records a pass/fail conclusion';
};
const catPill = c => `<span class="cat-pill cat-${c}">${c}</span>`;
const TREE_OP = {any: 'ANY of', all: 'ALL of', not: 'NOT'};
// collapsible condition tree
function treeHtml(t) {
  const build = n => {
    if (n.type === 'leaf') return `<li><span class="cond-leaf${n.broken ? ' is-broken' : ''}">${esc(n.text)}</span></li>`;
    const count = n.type === 'not' ? '' : `<span class="cond-count">${n.children.length}</span>`;
    return `<li><details open><summary><span class="cond-op cond-op-${n.type}">${TREE_OP[n.type]}</span>${count}</summary><ul>${n.children.map(build).join('')}</ul></details></li>`;
  };
  return `<ul class="cond-tree">${build(t)}</ul>`;
}

function setChips() {
  const warns = CUR.nodes.filter(isWarn).length;
  const bad = G.errors.length + CUR.valid.length;
  const chip = (cnt, label, v, alert) => `<span class="chip${alert ? ' is-alert' : ''}" data-count="${cnt}"><span class="chip-dot"></span><span class="chip-label">${label}</span><span class="chip-value">${v}</span></span>`;
  $('chips').innerHTML = chip('units', 'units', Object.keys(G.units).length) + chip('chains', 'chains', G.chains.length) + chip('nodes', 'nodes', CUR.nodes.length) +
    chip('review', 'To check', warns, warns > 0) + chip('valid', 'Validation', bad ? 'failed ' + bad : 'passed', bad > 0) +
    `<span class="chip"><span class="chip-label">dp</span><span class="chip-value">τ=${R.params.tau} λ=${R.params.lam} μ=${R.params.mu}</span></span>`;
}
const setDesc = () => { $('desc').innerHTML = STAGES[stage].desc; };
function setParams() {
  const box = $('params'); box.hidden = !atKeys('score', 'merge', 'json');
  // tab 3 only scores units, so τ, λ and μ (used by merge) have no effect there
  const syncDisabled = () => box.querySelectorAll('input[data-k=tau], input[data-k=lam], input[data-k=mu]').forEach(r => { r.disabled = atKeys('score'); r.closest('label').classList.toggle('disabled', r.disabled); });
  if (box.dataset.built) { syncDisabled(); return; }
  box.dataset.built = 1;
  const PARAM_HINTS = {
    aM: 'Base LLM reliability — higher = model trusted more by default',
    c: 'Penalty for unit difficulty — higher = hard units punished harder; 0 = difficulty ignored',
    k: 'Penalty for node size — higher = bigger merged nodes punished harder; 0 = size ignored',
    tau: 'Minimum success probability required to accept a merged node',
    lam: 'Fixed cost added per node — higher = fewer/bigger nodes (splitting costs more); lower = more/smaller nodes (splitting is free)',
    mu: 'Penalty for reference-info load — higher = info-heavy nodes get split smaller',
  };
  const sl = (k, min, max, step, label) => `<label class="param-label" data-tip="${PARAM_HINTS[k]}"><span class="plabel">${label}=<span class="pv" id="v_${k}">${P[k]}</span></span><input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${P[k]}"></label>`;
  box.innerHTML = '<div class="params-grid">' + sl('aM', 1, 8, 0.1, 'a_M') + sl('c', 0, 10, 0.5, 'c') + sl('k', 0, 10, 0.5, 'k') + sl('tau', 0.3, 1, 0.01, 'τ') + sl('lam', 0, 1, 0.01, 'λ') + sl('mu', 0, 1, 0.05, 'μ') + '</div><button id="reset">reset</button>';
  const bubble = r => { $('v_' + r.dataset.k).textContent = r.value; };
  const sync = () => { box.querySelectorAll('input[type=range]').forEach(r => { r.value = P[r.dataset.k]; bubble(r); }); };
  // the labels follow the slider at once; the backend is asked once the slider rests
  box.querySelectorAll('input[type=range]').forEach(r => r.addEventListener('input', () => { P[r.dataset.k] = +r.value; bubble(r); recomputeSoon(); }));
  const resetParams = () => { Object.assign(P, PARAM_BASE); EDITS = {}; sync(); recompute(); };
  $('reset').addEventListener('click', resetParams);
  sync(); syncDisabled();
}
const table = (heads, rows) => `<table><thead><tr>${heads.map(h => `<th${h[1] ? ` class="${h[1]}"` : ''}>${h[0]}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
const hit = u => !dimQuery(u);

// ---- step 2: unit fields (2.1) and φ vectors (2.2) ----
function panelFeatures() {
  const dot = v => v ? '●' : '·';
  const byLine = (a, b) => a.line - b.line || (a.id < b.id ? -1 : 1), units = Object.values(G.units);
  const rrows = units.filter(u => u.kind === 'rule').sort(byLine).map(u => {
    const f = FEATURES.rules[u.id];
    return `<tr data-id="${u.id}" class="cat-${unitCat(u)} ${selUnit === u.id ? 'is-selected' : ''}${hit(u) ? '' : ' is-dimmed'}"><td class="mono">${u.id}</td><td>${catPill(unitCat(u))}</td><td class="mid">${dot(f.memory_fields.length)}</td><td class="mid">${dot(f.llm_required)}</td><td class="mid">${dot(f.tools.length)}</td><td class="mid">${dot(f.speak_to_user)}</td></tr>`;
  });
  const crows = units.filter(u => u.kind === 'decide').sort(byLine).map(u => {
    const f = FEATURES.conds[u.id];
    return `<tr data-cid="${u.id}" class="cat-decide cond-row ${selCond === u.id ? 'is-selected' : ''}${hit(u) ? '' : ' is-dimmed'}"><td class="cell-wrap mono">${idHtml(u.id)}</td><td class="mono">${u.memory_sources.join(', ') || '—'}</td><td class="mid">${dot(f.memory_fields.length)}</td><td class="mid">${dot(f.llm_required)}</td><td class="mid">${dot(u.memory_operand_count)}</td><td class="mid">${dot(u.env_operand_count)}</td></tr>`;
  });
  $('panel').innerHTML = `<div class="block"><h3>Rule units</h3>${table([['Rule unit'], ['Type'], ['mem', 'mid'], ['llm', 'mid'], ['tool', 'mid'], ['say', 'mid']], rrows)}</div>` +
    `<div class="block"><h3>Decide units</h3>${table([['Decide unit'], ['memory_sources'], ['mem', 'mid'], ['llm', 'mid'], ['read', 'mid'], ['env', 'mid']], crows)}</div>`;
  $('panel').querySelectorAll('tr[data-id]').forEach(tr => tr.onclick = () => select('unit', tr.dataset.id));
  $('panel').querySelectorAll('tr[data-cid]').forEach(tr => tr.onclick = () => select('cond', tr.dataset.cid));
}
const memHtml = ms => ms.length ? ms.map(m => esc(m.name + ' (' + m.type + '): ' + m.definition) + '<br><span class="note">' + esc(m.scope_kind + ' · scope ' + m.scope + ' · consumers ' + m.consumers.join(', ')) + '</span>').join('<br>') : '—';
function detailFeature() {
  if (selCond && FEATURES.conds[selCond]) {
    const f = FEATURES.conds[selCond];
    const lines = DATA.rules.filter(r => r.cond && viaKey(r.cond) === selCond).map(r => `<dt>${r.id}(L${r.line})</dt><dd>${esc(r.policy_line)}</dd>`).join('');
    return `<h3>${idHtml(selCond)}</h3><p class="note">${esc(G.units[selCond].via_text)}</p><p class="note">expr (object)</p>${treeHtml(G.units[selCond].expr_tree)}<table class="dtable"><thead><tr><th>operands (leaves of expr)</th><th>origin</th><th>ref</th></tr></thead><tbody>${G.units[selCond].operands.map(o => `<tr><td>${o.role}</td><td>${o.origin}</td><td class="mono">${esc(o.ref)}${o.src ? ' <span class="note">← ' + o.src + '</span>' : ''}</td></tr>`).join('')}</tbody></table><table class="dtable"><tbody><tr><td>memory_fields (list[object])</td><td class="mono">${memHtml(f.memory_fields)}</td></tr><tr><td>llm_required (boolean)</td><td>${f.llm_required}</td></tr><tr><td>update_memory</td><td>${G.units[selCond].update_memory} <span class="note">(derived)</span></td></tr><tr><td>memory_sources</td><td class="mono">${G.units[selCond].memory_sources.join(', ') || '—'} <span class="note">(derived)</span></td></tr><tr><td>condition_count / nesting_depth</td><td>${G.units[selCond].condition_count} / ${G.units[selCond].nesting_depth} <span class="note">(derived)</span></td></tr><tr><td>memory_operand_count / env_operand_count</td><td>${G.units[selCond].memory_operand_count} / ${G.units[selCond].env_operand_count} <span class="note">(derived)</span></td></tr></tbody></table><dl>${lines}</dl><p class="note">A condition has no original_line of its own; the original lines of the rules that carry it are shown instead.</p>`;
  }
  const id = selUnit, f = id && FEATURES.rules[id];
  if (!f) return '<p class="note">Click a node in the graph or a row in the table to see the extracted features and the original line.</p>';
  const r = DATA.rules.find(r => r.id === id), u = G.units[id], tools = f.tools.length ? f.tools.join(', ') : '—', mems = memHtml(f.memory_fields);
  return `<h3>${id}</h3><p class="note">${esc(r.text)}</p><table class="dtable"><tbody><tr><td>memory_fields (list[object])</td><td class="mono">${mems}</td></tr><tr><td>llm_required (boolean)</td><td>${f.llm_required}</td></tr><tr><td>category</td><td>${f.category} <span class="note">(null at step 1, filled in here)</span></td></tr><tr><td>tools (list[string])</td><td class="mono">${esc(tools)}</td></tr><tr><td>speak_to_user (boolean)</td><td>${f.speak_to_user}</td></tr><tr><td>update_memory / tool_count</td><td>${u.update_memory} / ${u.tool_count} <span class="note">(derived)</span></td></tr></tbody></table><dl><dt>original_line(L${r.line})</dt><dd>${esc(r.policy_line)}</dd></dl>` + `<p class="note">Type <b>${unitCat(u)}</b>: ${catWhy(u)}.</p>`;
}
function panelChains() {
  const rows = G.chains.map((c, i) => `<tr data-i="${i}" class="chain-row chain-c${i % 10} ${selChain === i ? 'is-selected' : ''}"><td><span class="chain-tag">Chain ${i + 1}</span></td><td class="num">${c.length}</td><td class="cell-wrap mono">${c.join(' → ')}</td></tr>`);
  $('panel').innerHTML = table([['Chain'], ['len', 'num'], ['Units']], rows);
  $('panel').querySelectorAll('tr[data-i]').forEach(tr => tr.onclick = () => select('chain', +tr.dataset.i));
}
function panelUnits() {
  const us = Object.values(G.units).sort((a, b) => a.line - b.line || (a.id < b.id ? -1 : 1));
  const rows = us.map(u => `<tr data-id="${u.id}" class="cat-${unitCat(u)} ${selUnit === u.id ? 'is-selected' : ''}${hit(u) ? '' : ' is-dimmed'}"><td class="mono">${u.id}</td><td>${catPill(unitCat(u))}</td><td class="num">${CTX.b[u.id].toFixed(3)}</td><td class="num">${R.alone[u.id].p.toFixed(3)}</td></tr>`);
  $('panel').innerHTML = table([['Unit'], ['Type'], ['b_r', 'num'], ['p', 'num']], rows);
  $('panel').querySelectorAll('tr[data-id]').forEach(tr => tr.onclick = () => select('unit', tr.dataset.id));
}
const infoDup = evs => CTX.infoTotal ? evs.reduce((s, e) => s + e.infoChars, 0) / CTX.infoTotal : 0;
function panelNodes() {
  const warns = CUR.nodes.filter(isWarn).map(n => `<div class="warn">⚠ ${n.nid} (${n.us[0].id}) single unit, P=${n.ev.p.toFixed(3)} &lt; τ, needs a manual check</div>`).join('');
  const rows = CUR.nodes.map(n => `<tr data-id="${n.nid}" class="cat-${nodeCat(n.us)} ${selNode === n.nid ? 'is-selected' : ''}${n.us.every(u => dimQuery(u)) ? ' is-dimmed' : ''}"><td class="mono">${n.nid}</td><td>${catPill(nodeCat(n.us))}</td><td class="cell-wrap mono">${n.us.map(u => idHtml(u.id)).join(' → ')}</td><td class="num">${n.ev.p.toFixed(3)}</td><td class="num">${n.ev.chars}</td></tr>`);
  $('panel').innerHTML = `<div class="block"><b>${Object.keys(G.units).length}</b> units → <b>${CUR.nodes.length}</b> nodes (dp, τ=${R.params.tau}, λ=${R.params.lam}, μ=${R.params.mu})${warns}</div>` +
    `<div class="block">info_dup = <b>${infoDup(CUR.nodes.map(n => n.ev)).toFixed(2)}</b><span class="note">(characters of information rendered in all nodes ÷ total characters after de-duplication; 1 means no duplication; ${CUR.nodes.reduce((s, n) => s + n.ev.infoChars, 0) - CTX.infoTotal} characters duplicated)</span></div>` +
    `<div class="block">${CUR.valid.length ? '<span class="bad">Step 5 validation failed: ' + CUR.valid.map(esc).join(';') + '</span>' : '<span class="ok">Step 5 validation passed: every unit is in exactly one node; adjacent units inside a node are chain edges; cross-node edges all go from a tail to a head; the node graph is acyclic</span>'}</div>` +
    table([['Node'], ['Type'], ['Units'], ['P', 'num'], ['chars', 'num']], rows);
  $('panel').querySelectorAll('tr[data-id]').forEach(tr => tr.onclick = () => select('node', tr.dataset.id));
}
function panelJson() {
  const j = R.node_json;
  $('panel').innerHTML = `<div class="json-wrap"><div class="block json-block"><h3><span>node.json(dp, τ=${R.params.tau}, λ=${R.params.lam}, μ=${R.params.mu})</span><span class="json-save-slot" id="json-save-slot"></span></h3><pre class="sidepre">${esc(JSON.stringify(j, null, 2))}</pre></div></div>`;
}

function setDetail(html) {
  const d = $('detail');
  d.hidden = hideDetail || !html || !hasSelection();
  d.parentElement.classList.toggle('has-detail', !d.hidden);
  if (html) $('cn-detail-content').innerHTML = html;
}
function detailChains() {
  const u = selChain !== null && G.chains[selChain] && G.chains[selChain].includes(selChainUnit) ? G.units[selChainUnit] : null;
  const errs = G.errors.length ? '<p class="note"><span class="bad">Validation failed: ' + G.errors.map(esc).join(';') + '</span></p>' : '';
  const branches = d => G.succ[d.id].map(e => `${esc(e.label)} → ${esc(e.to)}`).join('<br>');
  if (u && u.kind === 'decide') {
    return `<h3>${idHtml(u.id)} <span class="note">(Decide)</span></h3><p class="note">${esc(u.via_text)}</p>${treeHtml(u.cond_tree)}` +
      `<table class="dtable"><tbody><tr><td>branches</td><td class="mono">${branches(u)}</td></tr><tr><td>Chain</td><td>Chain ${selChain + 1}</td></tr></tbody></table>${errs}`;
  }
  if (u) {
    const r = DATA.rules.find(r => r.id === u.id);
    return `<h3>${idHtml(u.id)} <span class="note">(Rule)</span></h3><p class="note">${esc(r ? r.text : u.text)}</p>${errs}`;
  }
  const d = Object.values(G.units).find(u => u.kind === 'decide' && G.pred[u.id].length);
  if (!d) return errs || '<p class="note">Click a node in the graph to see its details.</p>';
  const src = G.pred[d.id][0].from, out = G.succ[d.id];
  const inp = out.map(e => `${src} → branch ${esc(e.label)} (${esc(e.to)}) via condition ${idHtml(d.id)}`).join('<br>');
  const outp = `${src} → Decide(${idHtml(d.id)})<br>` + out.map(e => `Decide(${idHtml(d.id)}) → branch ${esc(e.label)} (${esc(e.to)})`).join('<br>');
  return `<h3>Edge rewrite example</h3><table class="dtable"><thead><tr><th>Input (conditional edge in the rule graph)</th><th>Output (edges in the unit graph)</th></tr></thead><tbody><tr><td class="mono">${inp}</td><td class="mono">${outp}</td></tr></tbody></table><p class="note">Click a node in the graph to see its details.</p>${errs}`;
}
// the unit shown in the score detail: the selected one, else an example
const scoreUnitId = () => selUnit && G.units[selUnit] ? selUnit : Object.keys(G.units)[0];
function detailScore() {
  const id = scoreUnitId(), u = G.units[id];
  const p = CTX.phi[id], b = CTX.b[id], alone = R.alone[u.id];
  const rows = PHI.map(k => `<tr><td>${PHI_LABEL[k]}</td><td class="num">${p[k].toFixed(2)}</td><td class="num">${(W * p[k]).toFixed(4)}</td></tr>`).join('');
  const flags = u.kind === 'rule' ? ['llm_required', 'update_memory', 'speak_to_user'].map(k => `<label><input type="checkbox" data-f="${k}" ${u[k] ? 'checked' : ''}> ${PHI_LABEL[k]}</label>`).join('') : ['llm_required', 'update_memory'].map(k => `<label><input type="checkbox" data-f="${k}" ${u[k] ? 'checked' : ''}> ${PHI_LABEL[k]}</label>`).join('') + `<span class="note">operands: ${u.operands.map(o => o.origin).join(' vs ')}</span>`;
  return `<h3>${idHtml(id)} <span class="note">(${u.kind === 'decide' ? 'Decide' : 'Rule'})</span></h3><p class="note">${esc(u.kind === 'decide' ? u.via_text : u.text)}</p><div class="flags">${flags}</div>` +
    `<table class="dtable"><thead><tr><th>Difficulty feature φ</th><th class="num">Value</th><th class="num">w·φ</th></tr></thead><tbody>${rows}<tr class="total"><td>b_r = Σ w·φ</td><td></td><td class="num">${b.toFixed(4)}</td></tr></tbody></table>` +
    `<h3 style="margin-top:.6rem">As a node on its own</h3><table class="dtable"><tbody><tr><td>a_M</td><td class="num">${R.params.aM}</td></tr><tr><td>c·b_r</td><td class="num">${(R.params.c * b).toFixed(3)}</td></tr><tr><td>g(L)</td><td class="num">${alone.g.toFixed(3)}</td></tr><tr class="total"><td>p = σ(a_M − c·b_r − g(L))</td><td class="num">${alone.p.toFixed(4)}</td></tr></tbody></table><p class="note">${alone.noLLM ? 'llm_required = false → on its own it is a no_llm node, p = 1, no prompt needed.' : 'g(L) comes from the load L of this node (shown in detail at step 4).'}</p>`;
}
function detailNode() {
  const n = CUR.nodes.find(n => n.nid === selNode);
  if (!n) return '<p class="note">Click a node (outline) in the graph or a row in the table to see its L and the rendered prompt. Click empty space or press Esc to deselect.</p>';
  const e = n.ev;
  return `<h3>${n.nid}: <span class="mono">${n.us.map(u => idHtml(u.id)).join(' → ')}</span></h3>` +
    `<table class="dtable"><thead><tr><th>L dimension</th><th class="num">Raw value</th><th class="num">L (÷ whole unit graph)</th></tr></thead><tbody>${LDIM.map((k, i) => `<tr><td>${k}</td><td class="num">${e.raw[i]}</td><td class="num">${e.L[i].toFixed(3)}</td></tr>`).join('')}<tr class="total"><td colspan="2">g(L) = k·(u·L)</td><td class="num">${e.g.toFixed(3)}</td></tr></tbody></table>` +
    `<p class="note">information: ${e.infoIds.length ? e.infoIds.map(i => i + ' (' + DATA.info[i].length + ' chars)').join(', ') : 'none'}, ${e.infoChars} chars in total, ${CTX.infoTotal ? (100 * e.infoChars / CTX.infoTotal).toFixed(0) : 0}% of all information</p>` +
    `<p class="note">pre hook ${e.pre} → LLM span ${n.us.length - e.pre - e.post} → post hook ${e.post} (hooks are executed by a script, p = 1)</p>` +
    `<p class="note">p of each unit: ${n.us.map((u, i) => u.id + '=' + e.ps[i].toFixed(3)).join(', ')} → <b>P_node = ${e.p.toFixed(4)}</b></p><pre class="sidepre">${esc(e.text)}</pre>`;
}

function renderPanel() {
  const key = sk();
  if (key === 'features') { panelFeatures(); setDetail(detailFeature()); }
  if (key === 'chains') { panelChains(); setDetail(detailChains()); }
  if (key === 'score') {
    panelUnits(); setDetail(detailScore());
    $('cn-detail-content').querySelectorAll('input[data-f]').forEach(c => c.addEventListener('change', () => {
      const id = scoreUnitId();
      EDITS[id] = {...EDITS[id], [c.dataset.f]: c.checked};
      recompute();
    }));
  }
  if (key === 'merge') { panelNodes(); setDetail(detailNode()); }
  if (key === 'json') { panelJson(); setDetail(''); }
}
