# Subplan 3: tau2 Full Native Reward

Status: planned

Parent plan: [Evaluator Bridge Implementation Subplans](README.md)

Depends on: [Core evaluator and tau2](01_CORE_AND_TAU2.md) and [Results persistence](02_RESULTS_PERSISTENCE.md)

## Goal

Produce tau2's full native reward for a run instead of the current light `communicate_info` slice. Task `reward_basis` selects `DB` (database state), `ENV_ASSERTION` (environment assertions, especially relevant to telecom), `ACTION` (required actions), `COMMUNICATE` (required information conveyed), and `NL_ASSERTION` (natural-language assertions judged by a model). Environment scoring needs native domain state and replay; action, communication, and NL scoring can consume the recorded native trajectory without constructing an environment themselves.

This subplan makes the tau2 integration compute the real reward by **vendoring tau2's own environment, tool, and evaluator code into the repository** and driving it from the interface layer, without adding the `tau2` package as a runtime dependency. It deliberately does not re-derive tau2's reward math; it reuses tau2's evaluators so scores match upstream.

The shared evaluator loop and AgentFlow own execution. Do not use tau2's runner or orchestrator. Reuse only the native domain state, initialization, tool dispatch and synchronization, simulator behavior, message models, and scoring components needed for text benchmarking. Keeping these components does not require adopting tau2's whole execution framework.

## Chosen approach: vendor, do not reimplement

The tau2 clone already present locally provides source under `benchmark/dataset/tau2/src/tau2/` and data under `benchmark/dataset/tau2/data/`:

- `environment/` — native state, tool dispatch, and synchronization required by the supported domains.
- `domains/<domain>/` — per-domain tool implementations and environment wiring (retail, telecom).
- `evaluator/evaluator.py` and `evaluator_env.py`, `evaluator_action.py`, `evaluator_communicate.py`, `evaluator_nl_assertions.py` — the reward components and their combination by `reward_basis`.
- `data/tau2/domains/<domain>/` under the dataset root — domain databases, task records, splits, and any required user-side data.

We vendor the minimal import closure needed for these text components into a tracked in-repo location. Inspect transitive dependencies before choosing that closure: the native NL evaluator imports LLM and streaming support even though its text scoring does not need a domain environment. Keep tool and scoring semantics authoritative; document any necessary import or model-call integration changes separately from upstream logic.

## Scope

Vendored tau2 subset (tracked, pinned to a specific upstream commit):

```text
benchmark/integrations/tau2/_vendor/tau2/   # minimal env + tools + evaluators
benchmark/integrations/tau2/_vendor/VERSION  # upstream repo + commit + license note
```

Tracked domain data (previously git-ignored), plus task initialization and user-side data required by the selected cases:

```text
benchmark/dataset/tau2/data/tau2/domains/<domain>/db.json
```

Interface-layer changes (existing package):

```text
benchmark/integrations/tau2/
  environment.py   # fresh native domain state, task initialization, and tool dispatch
  provider.py      # wrap native tools, record trajectory, call vendored evaluators
  usersim.py       # customer conversation and native user-side tool handling
```

Supporting change:

```text
.gitignore         # stop ignoring db.json for the supported domains
```

Tests live with the integration under `benchmark/integrations/tau2/`.

The full-reward logic stays entirely in the tau2 integration. Use the existing shared contracts and evaluation-error path; do not add benchmark-specific behavior to `src/evaluator`. An evaluation error is not a native reward, even if the shared error record contains a numeric failure placeholder.

## Design decisions

### Per-case environment isolation

`prepare_case` builds a fresh native domain environment and applies the task's initial data, initial actions, and message history using native initialization semantics. Include user-side state and synchronization where the domain requires them; copying the agent database alone is insufficient for telecom. No two cases share mutable state, and a case never mutates source data on disk.

### Native tools as case-scoped tools

Expose native agent tools as case-scoped `EvaluatorTool`s, preserving names, descriptions, and argument schemas. Dispatch through native environment behavior so state updates, tool errors, and agent/user synchronization are preserved. Select the tool surface from the supported domain and visible policy, never from hidden reference actions for an individual task.

Retain `ask_customer`, and support the simulator's native user-side tools where required, including telecom device operations. Keep user tools on the customer side; do not give the agent privileged simulator state or hidden objectives. Enforce customer stop signals and turn limits. Use native simulator components as needed without importing the tau2 orchestrator.

### Trajectory recording

Record native messages for the opening conversation, customer-facing agent messages, customer replies, agent and user tool calls and results, and the final answer actually delivered to the customer. Preserve roles, call identifiers, ordering, and initial-history handling needed for strict native replay. Tool errors are surfaced, not swallowed. Internal workspace memory is not customer communication and must not be substituted for the transcript when scoring communication or NL assertions.

### Reward via vendored evaluators, honoring `reward_basis`

After execution, call the native components directly from `prepared.evaluate(report)`:

| Component | Native inputs | Environment needed by scorer? |
|---|---|---|
| `EnvironmentEvaluator` | Task, full trajectory, domain environment constructor, strict replay settings | Yes; native evaluation reconstructs predicted and reference state for DB and environment assertions |
| `ActionEvaluator` | Task, full trajectory, native tool-type metadata where needed | No |
| `CommunicateEvaluator` | Task and full trajectory | No; checks customer-facing assistant messages |
| `NLAssertionsEvaluator` | Task and full trajectory, with a configured native judge backend | No; judges the transcript |

Preserve the selected revision's native aggregation, termination, and missing-criteria rules from `evaluator.py`. Components outside `reward_basis` do not affect the total; the native environment reward combines `DB` and `ENV_ASSERTION` and must not be multiplied twice when both are active. Verify adapter aggregation against the native combined evaluator in fixtures without using its runner for agent execution.

Only a complete native evaluation becomes the combined `BenchmarkResult.score`. Retain component rewards and available native checks in `score_components`, with task id, trial, active `reward_basis`, and evaluation completeness recorded alongside them. Keep the previous experiment's `db_reward` and `action_reward` available for comparison, explaining that its `db_reward` is the native environment reward and can include environment assertions; these legacy fields alone are not the full reward.

### NL_ASSERTION judge configuration and incomplete evaluation

Retain native NL assertion scoring. The inspected native `calculate_reward(task, full_trajectory)` does not accept an injected chat model; it uses module configuration and a LiteLLM-backed generation function. Configure and verify that supported judge path separately from the agent model. Do not assume the AgentFlow model or Codex authentication automatically supplies the judge. If another backend is required, identify and test the smallest explicit model-call integration change while preserving the native prompt, response validation, and scoring behavior; avoid global monkeypatches.

Preflight judge availability when selected cases require actual NL checks. Missing judge configuration, judge failure, or an invalid response must be reported as incomplete evaluation through the evaluation-error path, with available component results retained in diagnostics. Do not multiply only the available components and label that value full reward. Preserve native handling of tasks with no NL assertions, which need no judge call. Ordinary tests use scripted judge responses and perform no network calls.

### Provenance

Pass the tau2 source version, task split and explicit task ids, domain data version, graph package, model and judge settings, and simulator seed as JSON-serializable provenance to `save_run_results`. Subplan 2 stores that provenance inside each case record; there is no separate manifest. The remote experiment used a sibling tau2 checkout without pinning its revision; do not assume the current dataset clone is the historical source. Compare archived results only for matching tasks and disclose source or configuration differences.

After evaluation, the caller uses `save_run_results(run, output_dir, provenance)` and optionally `save_summary` to combine groups. Preserve source `native_ids["index"]` and `native_ids["trial"]` for every result, including preparation, agent, and scoring failures; retain the current runner's failure-identity handling. Separate agent/domain groups when their indices overlap. The shared writer preserves `score_components` and diagnostics without interpreting them; native reward combination remains in this integration. Persist only approved native trajectory content through benchmark-owned result fields, and do not assume the agent's history is the native scoring transcript. Keep hidden scoring inputs out of saved records.

## Entry checks

Before coding:

1. Confirm the exact upstream tau2 commit of the local clone and pin it in `_vendor/VERSION`.
2. Determine the minimal importable closure and dependencies for domain state, tools, text simulation, message models, and component evaluators. Resolve unnecessary streaming/audio imports explicitly rather than silently expanding to the full runtime. Verify that communication and NL scoring can run without constructing a domain environment; preserve native tool and reward logic.
3. Verify the tau2-bench license permits in-repo vendoring and record the license and attribution in `_vendor/VERSION`. If it does not, stop and raise the licensing blocker before committing any tau2 source.
4. Confirm `db.json` sizes for the supported domains (retail is ~2.8 MB) and confirm committing them is acceptable.
5. Confirm active reward components and initialization requirements for the selected retail and telecom cases, including `ENV_ASSERTION`, user-side state, and tools.
6. Confirm the native judge configuration path and failure behavior. Check graph package compatibility with the current executor before attempting a live batch; preserve the exact archived packages and report any required migration separately.

## Implementation tasks

1. Vendor the pinned tau2 environment, domain, and evaluator subset under `benchmark/integrations/tau2/_vendor/`, with `VERSION` recording the upstream repo, commit, and license.
2. Track only the supported domains' required databases, task fixtures, and initialization/user-side data, with provenance.
3. Implement `environment.py`: build isolated native domain state, apply native task initialization, and expose native dispatch and synchronization.
4. Extend `provider.py`:
   - Wrap native agent tools as `EvaluatorTool`s and extend customer simulation with native user tools and stop handling.
   - Record the full native conversation and tool trajectory, keeping evaluator-only data private.
   - Call native component evaluators directly and preserve native combination and termination rules.
   - Configure the supported NL judge path and report missing required scoring as incomplete evaluation.
5. Keep the dependency-free `communicate_info` path available as a lightweight fast mode only if it adds value; otherwise remove it so there is one scoring path.
6. Run the five-retail/five-telecom acceptance batch below through AgentFlow and the shared evaluator loop, using subplan 2 persistence for reviewable results.

## Tests

Offline tests under `benchmark/integrations/tau2/`, using a real committed `db.json` and a scripted trajectory (no agent model, no network):

- A trajectory that performs the task's reference `actions` yields `DB` reward 1.0 for a `DB`-weighted task.
- A trajectory that omits or corrupts a required write yields a lower `DB` reward.
- `ACTION` reward is 1.0 when all required actions appear with matching arguments and drops when one is missing, for an action-weighted task.
- `reward_basis` is honored: components outside the task's basis do not affect the total.
- `score_components` retains native environment, action, communication, and NL results where evaluated, including available DB and environment-assertion checks; the combined `score` matches tau2's own combination for the fixture.
- Telecom initialization, user tools, and synchronization produce the expected native `ENV_ASSERTION` results; omitting a necessary user action fails the relevant check.
- Communication scoring passes for information actually conveyed and fails when that information exists only in a customer message or internal memory.
- Communication and NL component tests run without constructing an environment; NL tests use scripted valid and invalid judge responses.
- A missing or failed required judge produces incomplete evaluation, retains available components, and never produces a purported full native score.
- Aggregation matches the native combined evaluator for active bases, including `DB` plus `ENV_ASSERTION`, and relevant termination and missing-criteria cases.
- Two cases run back to back do not share database state.
- Saved case records preserve native component values, evaluation completeness, diagnostics, source index/trial, and reproduction settings, including failures. Summary entries link to those records without recalculating rewards.

An opt-in test may exercise `NL_ASSERTION` with a configured judge; it is marked and excluded from the default offline run.

### Small-batch acceptance: five retail and five telecom fixtures

Select and record five explicit task ids per domain from a named split as development fixtures. Use the matching domain policy graph and real AgentFlow execution with native tools, rather than the generic conversation smoke graph or a fake baseline. Include retail write actions and telecom user-side operations/environment assertions; ensure the selected set exercises communication and NL checks where available. Selection for coverage remains evaluator-private and must not expose gold actions to the agent.

First validate initialization, replay, scoring, and isolation offline using scripted trajectories. Then run the ten cases with configured agent, simulator, and any required judge models. Save each case's native trajectory, agent status, component checks, full reward or evaluation failure, and reproduction settings using subplan 2 persistence. Report all ten outcomes, including failures; completing the batch does not require the agent to solve every task. Compare matching archived AgentFlow cases on the original environment/action fields and identify newly added scores separately. These fixtures demonstrate integration and are not a held-out performance estimate.

## Exit criteria

This subplan is complete when:

- `Tau2Benchmark.evaluate(agent)` produces tau2's combined reward with per-component sub-scores in `score_components`, honoring each task's `reward_basis`.
- Native component evaluators run directly under the AgentFlow/shared-loop execution path; no tau2 runner or orchestrator is used.
- `DB` and `ENV_ASSERTION` use native isolated state, initialization, and replay; `ACTION`, communication, and NL scoring use the native trajectory without constructing environments themselves.
- `db.json` for the supported domains is committed and the vendored tau2 revision is pinned and license-attributed.
- Required NL checks use a verified judge backend; unavailable or failed scoring is explicitly incomplete and never presented as full reward.
- Offline component, aggregation, initialization, transcript, and isolation tests pass without network access, preserving native scoring semantics.
- Five retail and five telecom fixtures have reviewable AgentFlow results with native scoring or explicit failures, including communication/NL checks where applicable and comparison with matching archived results.
- Acceptance outputs use the shared per-case record format and summary lists, with provenance in each record and no new writer or executor persistence changes.

## Out of scope

- Adding the `tau2` package as a runtime dependency.
- Re-implementing or "cleaning up" tau2's reward math or tool logic.
- Domains beyond the ones explicitly supported in this subplan.
- Voice or audio task variants.
- Any change to `src/evaluator` contracts or the shared loop.
