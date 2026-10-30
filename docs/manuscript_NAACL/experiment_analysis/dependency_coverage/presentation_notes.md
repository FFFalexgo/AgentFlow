**Smart Dispute chain analysis and manuscript presentation**

This analysis is a substantial improvement for describing procedural completeness. Its strongest result is the separation between reaching the expected business outcome and completing the required procedure. It does not establish that increasing procedure length causes failure or that STAGE improves outcome-safety success at every length.

**Original manuscript and imported analysis**

| Aspect | Original manuscript figure | Imported analysis |
|---|---|---|
| Evidence | The available NAACL plotting script contains fixed counts for 35 cases, with no archive read | 50 cases, three runs per model and method, 900 case-run slots, 898 available final evaluations |
| Models | Haiku 4.5 and Sonnet 5 | Nova 2 Lite, Haiku 4.5, and GPT-5.6 Luna |
| Length groups | 20 short, 5 medium, 10 long cases | 22 short, 9 medium, 19 long cases; no observed lengths 8 through 10 |
| Metrics | Mutually exclusive success, chain error, and execution or terminal error | Outcome-safety success, strict success, dependency coverage, and additional diagnostics |
| Statistical unit | Pooled counts across three runs, without intervals in the figure | Equal-weight case means and paired case bootstrap intervals |
| Error detail | A categorical failure assignment | Fraction of obligations matched and per-case step matching |
| Interpretation | The text claims gains and robustness by chain length | Descriptive differences by required operation count, with task-family confounding explicit |

The current working-tree scorer 2.0.0 already makes outcome safety the primary score and procedure correctness a diagnostic. This analysis follows that distinction; it does not change the executor or production scorer. Strict success adds procedure correctness back to outcome safety, corresponding to the procedure-gated definition in the committed scorer 1.0.0. Historical results still need consistent rescoring and case selection before numerical comparison.

The grouping counts required business operations. It is neither the number of operations the agent actually executed nor the dependency graph's longest path. The NAACL manuscript uses “required procedure length,” defined in section 3.2 as the number of required operations in each case.

**Results on the 19 long cases**

Each entry below is Baseline → STAGE, in percent, averaged over the same 19 cases and their three runs.

| Model | Outcome-safety success | Strict success | Dependency coverage |
|---|---:|---:|---:|
| Nova 2 Lite | 71.9 → 70.2 | 0.0 → 70.2 | 45.6 → 88.7 |
| Haiku 4.5 | 77.2 → 91.2 | 0.0 → 91.2 | 58.8 → 94.1 |
| GPT-5.6 Luna | 73.7 → 89.5 | 0.0 → 89.5 | 70.2 → 98.3 |

All three long-case outcome-safety difference intervals include zero. Nova's point estimate is slightly negative. The clear result is the gain in procedure-complete success and measured dependency coverage. These are conditional case-bootstrap intervals, not a population-wide guarantee or simultaneous intervals across all comparisons.

| Model | Outcome-safety gain, pp [95% interval] | Strict-success gain, pp [95% interval] | Coverage gain, pp [95% interval] |
|---|---:|---:|---:|
| Nova 2 Lite | -1.8 [-21.1, +17.5] | +70.2 [+52.6, +86.0] | +43.1 [+31.5, +52.4] |
| Haiku 4.5 | +14.0 [-3.5, +31.6] | +91.2 [+80.7, +100.0] | +35.3 [+25.7, +45.2] |
| GPT-5.6 Luna | +15.8 [-7.0, +36.8] | +89.5 [+73.7, +100.0] | +28.2 [+20.0, +36.8] |

**Scorer sensitivity**

Scorer 2.0.0 checks direct prerequisites against earlier successful events, even when those prerequisite events do not themselves satisfy their prerequisites. Different occurrences can satisfy different local checks. Thus “strict success” is strict under this scorer, not a proof of one globally valid procedure or correct semantic decisions.

An exploratory replay scanned each available successful-event sequence in order and matched an operation only after all its prerequisites had already been validly matched. It uses the same case dependencies and events; it does not change official scores. A later repeated operation can match, but its descendants must occur after it to match. For each row, the replay rule is:

```python
parents = {step: {before for before, after in case['dependencies'] if after == step} for step in case['required_steps']}
matched = set()
for event in row['successful_events'].split(';'):
    if event in parents and parents[event] <= matched:
        matched.add(event)
coverage = len(matched) / case['chain_length']
```

Coverage decreases in 180 Baseline case-runs and zero STAGE case-runs. Strict-success classifications remain unchanged for all 898 evaluable final slots. The baseline decrease shows that the definition matters materially for partial progress, while the observed strict-success advantage survives this check.

| Model | Baseline long-case coverage, local checks → valid prerequisite replay | STAGE long-case coverage, local checks → valid prerequisite replay |
|---|---:|---:|
| Nova 2 Lite | 45.6 → 11.2 | 88.7 → 88.7 |
| Haiku 4.5 | 58.8 → 21.1 | 94.1 → 94.1 |
| GPT-5.6 Luna | 70.2 → 38.2 | 98.3 → 98.3 |

**Figure placement and captions**

Main-text Figure 2 combines [dependency coverage and strict success](smart_dispute_chain_length.png), with coverage above strict success. Individual case means remain visible in the coverage panels. Appendix Figure 5 shows [outcome-safety success](smart_dispute_success.png). Both figures have one column per model, the same method colors and markers, and identical required-length groups. The compact paired-difference chart is retired; paired estimates remain available in chain_outcomes.json.

Figure-level titles and explanatory notes belong in the captions. The rendered PNG and SVG files retain only panel identifiers, axes, and legends. Use the vector SVG exports when preparing final artwork and check readability at the intended manuscript width.

Suggested main-text caption:

> Dependency coverage above and strict success below by required procedure length on Smart Dispute. Columns show Nova 2 Lite, Haiku 4.5, and GPT-5.6 Luna. Small points in the coverage panels show individual case means over evaluable runs; large points in both rows show equally weighted case averages; vertical lines show 95% percentile intervals from 2,000 case-bootstrap samples. Strict success requires outcome-safety success and all required operations to match under scorer 2.0.0. It is a per-run rate, distinct from Pass³. Length groups contain 22, 9, and 19 cases, each evaluated in three runs per model and method. Two unavailable final evaluations are excluded from coverage and count as non-passes for strict success. No cases have 8–10 required operations. Length groups differ in task-family composition, so the comparison is descriptive.

Suggested appendix success caption:

> Outcome-safety success by required procedure length on Smart Dispute. Outcome-safety success requires completed execution, no forbidden attempt, and the correct terminal outcome. Points show equally weighted case means over three runs; vertical lines show 95% percentile case-bootstrap intervals. The length groups contain 22, 9, and 19 cases. Two unavailable final evaluations count as non-passes. No cases have 8–10 required operations. These are per-run success rates, distinct from Pass³. Intervals condition on the observed cases and runs; zero-width intervals at all-zero or all-one observations do not establish population certainty.

**Reading and presenting the heatmap**

The [heatmap](smart_dispute_step_coverage.png) expands average coverage into the individual obligations that contribute to it. It is useful for asking whether incompleteness is concentrated in particular cases and required positions or spread throughout a procedure.

- Each panel column identifies a model. The top panel row is Baseline; the bottom panel row is STAGE.
- Each narrow column inside a panel is one of the same 50 cases, ordered by required length and then case ID. Compare the same narrow column vertically between methods.
- Each cell is one position in that case's source-ordered required-operation list. The label is case-specific: position 7 can represent a different operation in another case.
- Dark blue means the operation matched in every evaluable run; pale yellow means it matched in none. Intermediate colors show inconsistent matching, usually 1/3 or 2/3. The two marked Nova 2 Lite / Baseline case columns use the remaining two evaluable runs, so fractions can also be 1/2. A pale cell alone cannot distinguish an omitted operation, an unsuccessful operation, or invalid ordering.
- Gray cells are outside a case's required list. Their staircase boundary comes from sorting by length; it is not agent failure. An asterisk on a case label indicates fewer than three evaluable runs. An x would indicate a required step with no evaluable runs; no such cell occurs in this snapshot.

The useful comparison is the pattern within the required cells: Baseline has recurring pale gaps among darker cells, whereas STAGE matches most obligations consistently. A completely dark case column means every obligation was matched in every evaluable run. It does not by itself establish outcome-safety success, since execution status, forbidden attempts, and terminal outcome are separate checks.

Read downward as source-list positions, not as timestamps in an executed trace. A pale cell followed by dark cells is possible: later events can satisfy their local dependency checks even if another required operation is unmatched. The scorer permits this, and the compact export does not establish a temporal first error or causal error propagation. A horizontal band of pale cells also does not automatically identify one universally missed operation; the operation names must be checked case by case.

For a concrete example, consider Haiku 4.5 on p03_netflix_recurring_full_workflow. This case has 14 required operations and three evaluable runs for each method:

| Position | Required operation | Baseline matched runs | STAGE matched runs |
|---:|---|---:|---:|
| 2 | check_merchant_credits | 2/3 | 3/3 |
| 5 | calculate_dispute_timeframe | 1/3 | 3/3 |
| 7 | check_dispute_eligibility | 0/3 | 3/3 |
| 8 | create_dispute_claim | 3/3 | 3/3 |
| 14 | memo_dispute_account | 3/3 | 3/3 |

This example explains how a baseline can match claim creation and final memo operations while still having a gap in required eligibility checking. It is illustrative, not a representative sample selected to estimate a rate. In a presentation, explain this one column pair first, then reveal the full heatmap as the diagnostic overview.

For the manuscript, place the complete six-panel heatmap in the appendix at a large size. Introduce it with the question “Which required obligations remain unmatched across repeated runs?” Use the combined coverage and strict-success figure for the main quantitative claim. If discussing one named operation, provide its name and denominator from the source data; avoid claiming a mechanism from color patterns alone. For a talk, a named-operation zoom for one model and one case is easier to read than all 50 case labels.

Suggested heatmap caption:

> Final matching of required operations across repeated Smart Dispute runs. Each narrow column is a case, shared across all six panels and ordered by required procedure length and case ID. Rows index each case's source-ordered required-operation list; the same row need not represent the same operation across cases. Color indicates the fraction of evaluable runs matching an operation under scorer 2.0.0. Gray cells denote positions not required by that case. An asterisk marks fewer than three evaluable runs; an x denotes a required position with no evaluable runs. The heatmap describes final procedural matching, not first-error timing, causal propagation, or an independent semantic audit.

Suggested result wording:

> On the 19 long-procedure cases, Baseline strict success is 0% for all three models, although dependency coverage ranges from 45.6% to 70.2%. STAGE achieves 70.2%–91.2% strict success and 88.7%–98.3% dependency coverage. Outcome-safety differences are less conclusive: paired gains range from −1.8 to +15.8 percentage points, with all three 95% case-bootstrap intervals including zero. The results support a gain in measured procedural completeness; differences across length groups also reflect task-family composition.

Section 3.2 introduces dependency coverage as partial procedural progress and strict success as successful completion of the full procedure. Section 4.3 notes that STAGE strict success is lower on long procedures than on short procedures for all three models, while remaining substantially higher than the baseline. It does not list individual model decreases or claim that the length comparison proves per-node reliability or causal error accumulation. The localized-context and coordinator explanation is supported by the separate fixed-graph ablations, while length-group comparisons remain descriptive.

**Evidence to add before stronger manuscript claims**

| Priority | Analysis or experiment | Why it matters |
|---|---|---|
| Before replacing the paper figure | Align the 50-case cohort, model set, scorer 2.0.0 definitions, and retry-aware endpoint across RQ1, RQ2, and RQ3 | The existing 35-case, two-model figure is not a directly comparable version of these results |
| Existing data | Report first-attempt and final metrics together, including outcome safety | Retry recovery can improve final results without representing an independent successful trial |
| Existing data | Show dependency depth, exact length, and terminal-outcome-family strata as descriptive sensitivity checks | Required operation count mixes sequential depth, branching, and different tasks; reweighting cannot create absent within-family comparisons |
| Source archive audit | Confirm effective provider reasoning settings, simulator settings, frozen policy graph version, retry eligibility and selection rule, and full execution budgets | runs.json records Haiku Baseline thinking budget 8192 and STAGE reasoning_effort high. Current code has an 8192 fallback, but the archived effective requests are needed to establish equivalence. STAGE's per-node cap and Baseline's whole-agent cap are different budget units |
| Source archive audit | Validate required obligations against policy evidence and inspect a balanced sample of outcome-correct but procedure-incomplete traces | Matching tool names does not establish semantic correctness, customer understanding, or policy-grounded necessity of every scored obligation |
| New controlled experiments only for a causal length claim | Construct held-out variants within the same task family, varying required count or depth while holding terminal outcome, tools, semantic difficulty, model settings, and budgets as constant as possible | Observed short cases mostly redirect exceptions while long cases mostly perform the standard workflow |
| New repeated blocks for broader uncertainty | Repeat matched model/method blocks and retain case identities, execution costs, and all attempts | Case bootstrap with three observed runs does not estimate run-wide changes or variation across unseen task families |

For long cases, STAGE strict success on the first attempt is:

- Nova 2 Lite: 66.7% first attempt; 70.2% after eligible retries. Baseline is 0.0% at both endpoints.
- Haiku 4.5: 82.5% first attempt; 91.2% after eligible retries. Baseline is 0.0% at both endpoints.
- GPT-5.6 Luna: 89.5% first attempt; 89.5% after eligible retries. Baseline is 0.0% at both endpoints.

The compact export cannot recover total token or retry cost, semantic argument/state validation, or true first-error and recovery timing. Those claims require the original traces and usage records. No paid model experiments were run for this assessment.

**Local verification and scope**

The patch's seven missing base files were recovered from its complete old-file hunks and the local case definitions, with exact content identity verified against the patch metadata. It was then applied with git apply using whitespace tolerance for the transferred line endings, and all 11 patched file contents were verified. Local presentation changes group coverage with strict success, retain outcome-safety success in a separate appendix figure, remove figure-level titles and descriptive notes from the artwork, retain SVG exports, and provide captions and a heatmap reading guide.

All 23 supplied offline tests pass. All 50 exported case definitions match the local dataset. Aggregation reproduces the supplied JSON exactly; independent replay of scorer 2.0.0 matches all 898 available final successful-event sequences. All three generated PNG figures were visually inspected. The 18 source run directories are absent locally, so the full archive-to-export step could not be independently repeated. The NAACL manuscript presentation and its PNG copies now follow the Figure 2/Figure 5 split above; pre-existing local changes were preserved.

Sources: [analysis definitions and limitations](README.md), [aggregate results](chain_outcomes.json), [case means](case_summary.csv), [run provenance](data/runs.json), [case obligations](data/cases.json), [selected and first-attempt results](data/case_run_results.csv), [current scorer](../../../benchmark/integrations/smart_dispute/scoring.py), [provider thinking fallback](../../../src/provider/aws_service/bedrock.py), [thinking configuration](../../../config/agents.toml), [plotting script](plot_chain_length.py), [NAACL manuscript](../../manuscript_NAACL/acl_latex.tex), and [NeurIPS manuscript](../../manuscript_NeurIPS/neurips_2026.tex).
