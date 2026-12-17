// Display helpers for stages 1-5. No scoring or graph logic lives in the page: those come from the backend result.
// Names of the φ features (same order as the backend's PHI) and of the L dimensions of a node.
const PHI = ['llm_required', 'update_memory', 'env_operand_count', 'memory_operand_count', 'condition_count', 'branches', 'nesting_depth', 'speak_to_user', 'tool_count'];
const W = 1 / PHI.length; // every φ has the same weight
const LDIM = ['char_count', 'unit_count', 'code_units_in_prompt', 'update_memory_units', 'internal_dependencies'];

// (u.kind is added by the backend: 'decide' marks a Decide unit.)
const unitCat = u => u.kind === 'decide' ? 'decide' : u.category;
const nodeCat = us => us.some(u => u.kind === 'decide') ? 'decide' : (us.some(u => unitCat(u) === 'process') ? 'process' : 'observe');

// A condition expression is a condition_id string or {any: [..]} / {all: [..]} / {not: x}, as in relations.json (via_condition) and atomic-rules.json (condition).
// leavesOf is defined in core/validate.js (loaded first); shared here for the φ/condition summaries.
// the id of the Decide unit that carries an expression
const viaKey = x => [...new Set(leavesOf(x))].join('+');
