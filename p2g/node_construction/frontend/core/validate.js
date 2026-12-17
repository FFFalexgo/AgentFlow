// Pre-check of a loaded ruleset (the dataset stage 0 builds from the six files). No DOM access.
// It only drives the instant markers and the confirm gating in stage 0; the backend (backend/ruleset/validate.py) is the authority and re-checks every request (422).
// validateDataset(dataset) -> [{level: 'error' | 'warn', code, text, ids}], ids = rule / relation / condition ids the finding is about.
// Errors are defects that make steps 1-5 crash or silently compute a wrong unit graph, so the app refuses to start the computation.
// The structural rules (single successor / predecessor, one expression per Decide id) mirror the errors step 1 reports in backend/construction/graph_builder.py.
const VD_RELATION_TYPES = ['sequential', 'conditional', 'context', 'defines'];

// A condition expression is a condition_id string or {any: [..]} / {all: [..]} / {not: x}; returns the problems found in it.
function vdCheckExpr(expr, conditionIds, problems) {
  if (typeof expr === 'string') {
    if (!conditionIds.has(expr)) problems.push(`unknown condition "${expr}"`);
    return;
  }
  if (expr && typeof expr === 'object' && !Array.isArray(expr)) {
    if ('not' in expr) { vdCheckExpr(expr.not, conditionIds, problems); return; }
    const group = Array.isArray(expr.any) ? expr.any : Array.isArray(expr.all) ? expr.all : null;
    if (group) {
      if (!group.length) problems.push('empty any/all group');
      group.forEach(sub => vdCheckExpr(sub, conditionIds, problems));
      return;
    }
  }
  problems.push('unsupported condition shape');
}

// A condition expression is a condition_id string or {any: [..]} / {all: [..]} / {not: x}, as in relations.json (via_condition) and atomic-rules.json (condition).
// Shared with core/format.js's viaKey; defined here since this file loads first.
const leavesOf = x => !x ? [] : typeof x === 'string' ? [x] : (typeof x === 'object' && 'not' in x) ? leavesOf(x.not) : [...(x.any || x.all || [])].flatMap(leavesOf);

function validateDataset(dataset) {
  const out = [];
  const add = (level, code, text, ids = []) => out.push({level, code, text, ids: ids.filter(i => typeof i === 'string')});
  const asList = (file, key) => {
    const v = dataset?.[file]?.[key];
    return Array.isArray(v) ? v : (v === undefined ? [] : null);
  };

  const rules = asList('rules', 'rules'), conditions = asList('conditions', 'conditions');
  const information = asList('information', 'information'), relations = asList('relations', 'relations');
  const issues = asList('issues', 'issues');
  if (rules === null) add('error', 'rules-not-list', 'atomic-rules.json: "rules" is not a list.');
  if (conditions === null) add('error', 'conditions-not-list', 'conditions.json: "conditions" is not a list.');
  if (information === null) add('error', 'information-not-list', 'information.json: "information" is not a list.');
  if (relations === null) add('error', 'relations-not-list', 'relations.json: "relations" is not a list.');
  if (!rules || !conditions || !information || !relations) return out;
  if (!rules.length) add('error', 'rules-empty', 'atomic-rules.json has no rules, there is nothing to compute.');

  const obj = x => x && typeof x === 'object' && !Array.isArray(x);
  const dupCheck = (list, key, label, seen) => list.forEach((item, i) => {
    const id = obj(item) ? item[key] : undefined;
    if (typeof id !== 'string' || !id) { add('error', label + '-no-id', `${label} #${i + 1} has no ${key}.`); return; }
    if (seen.has(id)) add('error', label + '-duplicate', `Duplicate ${label} id "${id}".`, [id]);
    seen.add(id);
  });
  const ruleIds = new Set(), conditionIds = new Set(), infoIds = new Set();
  dupCheck(rules, 'rule_id', 'rule', ruleIds);
  dupCheck(conditions, 'condition_id', 'condition', conditionIds);
  dupCheck(information, 'information_id', 'information', infoIds);
  infoIds.forEach(id => { if (ruleIds.has(id)) add('error', 'id-collision', `Id "${id}" is used by both a rule and an information item.`, [id]); });

  rules.forEach(r => {
    if (!obj(r) || typeof r.rule_id !== 'string') return;
    if (r.condition) {
      const problems = [];
      vdCheckExpr(r.condition, conditionIds, problems);
      [...new Set(problems)].forEach(p => add('error', 'rule-condition', `Rule ${r.rule_id}: ${p}.`, [r.rule_id]));
    }
    if (!r.action?.modality) add('warn', 'rule-no-modality', `Rule ${r.rule_id} has no action.modality (shown as "rule").`, [r.rule_id]);
  });

  // relations: shape, endpoints, condition expressions
  const flow = []; // valid rule -> rule relations
  relations.forEach((rel, i) => {
    if (!obj(rel)) { add('error', 'relation-malformed', `Relation #${i + 1} is not an object.`); return; }
    const rid = typeof rel.relation_id === 'string' ? rel.relation_id : `#${i + 1}`;
    const ids = [rel.relation_id];
    if (!VD_RELATION_TYPES.includes(rel.type)) { add('error', 'relation-type', `Relation ${rid} has ${rel.type ? 'unknown' : 'no'} type${rel.type ? ' "' + rel.type + '"' : ''}.`, ids); return; }
    if (typeof rel.from !== 'string' || typeof rel.to !== 'string') { add('error', 'relation-incomplete', `Relation ${rid} is missing from / to.`, [rel.relation_id]); return; }
    if (rel.type === 'context' || rel.type === 'defines') {
      if (!infoIds.has(rel.from)) add('warn', 'info-link-source', `Relation ${rid}: "${rel.from}" is not an information item; the link is ignored by the computation.`, [rel.relation_id, rel.from]);
      else if (!ruleIds.has(rel.to)) add('warn', 'info-link-target', `Relation ${rid}: information link points at unknown rule "${rel.to}".`, [rel.relation_id, rel.to]);
      return;
    }
    let ok = true;
    for (const end of [rel.from, rel.to]) {
      if (!ruleIds.has(end)) { add('error', 'relation-endpoint', `Relation ${rid} references unknown rule "${end}".`, [rel.relation_id, end]); ok = false; }
    }
    if (rel.type === 'conditional') {
      if (!rel.via_condition) { add('error', 'relation-no-condition', `Conditional relation ${rid} has no via_condition.`, ids); ok = false; }
      else {
        const problems = [];
        vdCheckExpr(rel.via_condition, conditionIds, problems);
        [...new Set(problems)].forEach(p => add('error', 'relation-condition', `Relation ${rid}: ${p}.`, ids));
        if (problems.length) ok = false;
      }
    }
    if (ok) flow.push(rel);
  });

  // rule-flow cycles (iterative DFS over the valid sequential / conditional relations; a self loop is a cycle too)
  const outgoing = new Map([...ruleIds].map(id => [id, []]));
  flow.forEach(rel => outgoing.get(rel.from).push(rel));
  const state = new Map(); // 1 = on the DFS path, 2 = done
  for (const start of ruleIds) {
    if (state.has(start)) continue;
    const stack = [{id: start, i: 0}];
    state.set(start, 1);
    while (stack.length) {
      const top = stack[stack.length - 1], edges = outgoing.get(top.id);
      if (top.i >= edges.length) { state.set(top.id, 2); stack.pop(); continue; }
      const rel = edges[top.i++], s = state.get(rel.to);
      if (s === 1) add('error', 'cycle', `Relation ${rel.relation_id} (${rel.from} -> ${rel.to}) closes a cycle in the rule flow.`, [rel.relation_id]);
      else if (!s) { state.set(rel.to, 1); stack.push({id: rel.to, i: 0}); }
    }
  }

  // unit-level structure as step 1 builds it: a conditional relation goes through a Decide unit keyed by its condition leaves
  const succ = new Map(), pred = new Map(), seenEdge = new Set(), decideVia = new Map();
  const link = (from, to, relId) => {
    const k = from + '>' + to;
    if (seenEdge.has(k)) return;
    seenEdge.add(k);
    (succ.get(from) || succ.set(from, []).get(from)).push(relId);
    (pred.get(to) || pred.set(to, []).get(to)).push(relId);
  };
  flow.forEach(rel => {
    if (rel.type === 'sequential') { link(rel.from, rel.to, rel.relation_id); return; }
    const key = [...new Set(leavesOf(rel.via_condition))].join('+'), d = 'decide:' + key;
    const text = JSON.stringify(rel.via_condition);
    if (decideVia.has(d) && decideVia.get(d).text !== text) add('error', 'decide-conflict', `Relation ${rel.relation_id}: the same conditions "${key}" are combined in a different structure by another relation.`, [rel.relation_id, decideVia.get(d).id]);
    else decideVia.set(d, {text, id: rel.relation_id});
    link(rel.from, d, rel.relation_id);
    link(d, rel.to, rel.relation_id);
  });
  const label = id => id.startsWith('decide:') ? 'condition ' + id.slice(7) : id;
  succ.forEach((rels, id) => {
    if (!id.startsWith('decide:') && rels.length > 1) add('error', 'fan-out', `${label(id)} has ${rels.length} successors; a rule may only continue to one (use a conditional relation to branch).`, [id, ...rels]);
  });
  pred.forEach((rels, id) => {
    if (rels.length > 1) add('error', 'fan-in', `${label(id)} has ${rels.length} predecessors; only one is supported.`, [id.startsWith('decide:') ? null : id, ...rels]);
  });

  (issues || []).forEach(issue => {
    for (const itemId of issue?.item_ids ?? []) {
      if (!ruleIds.has(itemId) && !infoIds.has(itemId) && !conditionIds.has(itemId) && !relations.some(r => r?.relation_id === itemId)) {
        add('warn', 'issue-item', `Issue ${issue.issue_id} references unknown id "${itemId}".`, [issue.issue_id]);
      }
    }
  });
  return out;
}
