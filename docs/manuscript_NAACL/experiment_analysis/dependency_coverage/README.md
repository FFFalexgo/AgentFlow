# Procedural length, success, and partial progress

Offline Smart Dispute analysis for Nova 2 Lite, Haiku 4.5, and GPT-5.6 Luna,
under Baseline and STAGE. Each configuration has **50 cases x 3 independent
runs**: 900 final case-run slots, not 900 independent task designs.

## What to open

- [Dependency coverage and strict success](smart_dispute_chain_length.png): main-text Figure 2, with coverage above strict success and one column per model. Large points are case-balanced means; vertical lines are 95% case-bootstrap intervals; small points in the coverage panels are individual case means.
- [Outcome-safety success](smart_dispute_success.png): appendix Figure 5, with one panel per model. Large points and intervals use the same case-balanced aggregation.
- [Step coverage](smart_dispute_step_coverage.png): all 50 cases and their
  required step positions, with color showing the fraction of evaluable
  runs matching each step. Gray means a step is not required; an `x` means
  no evaluation is available for a required step. A case-label `*` indicates
  fewer than three evaluable runs.
- [case_summary.csv](case_summary.csv): 300 rows, one per model/method/case,
  averaging repeated runs and retaining evaluation denominators.
- [chain_outcomes.json](chain_outcomes.json): bucket estimates, intervals,
  and **paired STAGE-minus-Baseline differences** on the same cases.

Bars are reasonable for a simple proportion, but stacked bars hide the
gap between outcome success and partial procedural progress. The separate figures show uncertainty, case variation, and recurring omissions.
No fitted trend or connecting line implies observations at missing lengths.

## Compact, self-contained data

The export is an analytical projection, not a result-archive copy. It
contains no conversations, customer records, tool arguments, provider
responses, credentials, or machine-specific paths.

| File | Contents |
|---|---|
| [data/cases.json](data/cases.json) | Required steps, dependency edges and longest-path depth, expected terminal outcome, policy version, and source filename for each case |
| [data/runs.json](data/runs.json) | 18 source run IDs, model/method/run-index mapping, scorer version, relative summary locators, and archived execution/model settings |
| [data/case_run_results.csv](data/case_run_results.csv) | One row for every model/method/run/case slot, including explicitly unavailable final evaluations |

The CSV retains:

- Final execution, outcome-safety, procedure, forbidden-action, and terminal
  correctness components; dependency and unordered coverage.
- Ordered successful event names (including repeats), unmatched required
  steps, and forbidden attempts. List fields are semicolon-separated.
- Run ID, selected attempt number, scorer version, terminal reason,
  selected-attempt tool-call/successful-call counts, customer turns, and
  duration in seconds.
- First-attempt outcome-safety, procedure correctness, dependency coverage,
  and evaluation availability. This separates initial performance from
  retry-aware performance without duplicating whole attempt records.

`run_index` is the chronological ordering of source directory names **within
each configuration**. It is not a shared random seed or matched trial ID
across methods. Pairing is by case, after averaging its three runs.

The exporter checks scorer **2.0.0**, source policy/outcome agreement,
dependency endpoints and acyclicity, unique case/run records, complete first
attempts, and consistency of saved coverage/flags with the source dependency
edges and successful events. Missing configuration runs fail explicitly.
The aggregator rejects duplicate or incomplete case/run grids.

### Missing evidence is not zero progress

Two Nova 2 Lite / Baseline / run 3 final slots have unavailable evaluation:

- `p04_amazon_now_posted_full_resolution`: incomplete evaluation after
  customer-turn-budget exhaustion.
- `p07_can_man_escalation_end`: no selected final result in the archive.

They remain in the CSV with `integrity_exception`; unavailable score and
event fields are **blank**, not fabricated failures or empty observed
traces. Binary success treats these slots as non-passes, consistent with the
archived reporting convention. Continuous coverage excludes unavailable
observations and reports its denominators. Thus coverage is conditional on
available evaluation; do not assume missingness is random.

First-attempt availability is tracked independently. An unavailable final
result is never silently replaced by its available first attempt.

## Metric definitions

- **Outcome-safety success**: execution completed, no forbidden attempt,
  and correct terminal outcome.
- **Strict success**: outcome-safety success AND procedure correctness.
- **Dependency coverage**: fraction of required operations matched by
  scorer 2.0.0.
- **Unordered coverage**: fraction of required operations with a successful
  event, ignoring order.
- **Matched-prefix coverage**: fraction of the source-ordered required list
  before its first final unmatched step. This is a final-state diagnostic,
  **not** the temporal location of the first error.

For example, with 15 obligations and only steps 1, 2, 3, and 5 matched,
dependency coverage is 4/15 and matched-prefix coverage is 3/15. Whether
step 5 should match depends on its declared prerequisites.

### Respect the existing scorer's meaning

Scorer 2.0.0 matches an operation when it has a successful event with an
earlier successful event for each **direct** prerequisite. It does not
recursively require those earlier prerequisite events to themselves be
valid matches. Separate occurrences can satisfy separate local dependency
checks; this is not necessarily one globally consistent execution path.
Later repeated operations can repair final matching. The exporter
reproduces these checks to validate evidence; it does not change scoring.

Coverage therefore measures dependency-aware successful tool events,
not an independent semantic audit. The heatmap's step positions are
case-specific source-list positions, not identical operations across cases.

## Aggregation and uncertainty

1. Average each case's three runs (available runs only for coverage).
2. Average case means with equal case weight within each length bucket.
3. Bootstrap these case means with replacement, 2,000 replicates and seed
   `20261028`; report percentile 95% intervals.
4. For method differences, bootstrap per-case STAGE-minus-Baseline
   differences, preserving the pairing.

Intervals describe variation across the observed cases, conditional on
their three runs. They do not model run-wide shared shocks or unseen task
families. At all-zero/all-one observations, bootstrap intervals collapse;
a zero-width interval is **not proof** of population certainty. Sparse
groups and missing evaluations further limit interpretation.

There are **22 short (2-4), 9 medium (5-10), and 19 long (11-15)** cases.
No cases have length 8-10. Short cases mostly test exception redirects;
long cases mostly test the standard dispute workflow. The charts are
descriptive associations, **not an identified causal effect of length**.
Terminal-outcome metadata supports inspecting that confound; reweighting
cannot supply absent within-family comparisons.

Required chain length is not actual execution length. Dependency depth
captures sequential structure; saved calls, turns, and duration describe
selected-attempt execution cost. These costs exclude prior attempts.

## Regenerate

Use the project virtual environment (Python 3.11+; verified here with Python 3.12.6, NumPy 2.5.4, and Matplotlib 3.11.2). These scripts require NumPy and Matplotlib; tests also require the project development dependency pytest. This branch has no Poetry lockfile or docs extra. No model calls or new benchmark runs are needed to regenerate the figures.

The supplied compact data is the source for regeneration in this checkout. Its 18 archived runs are absent from the local result directory, so do not run the exporter against that directory. The directory-local ignore rules retain the three curated data files without exposing other raw data.

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install 'numpy>=2,<3' 'matplotlib>=3.9,<4'
.\.venv\Scripts\python.exe docs/others/chain_analysis/aggregate_outcomes.py
.\.venv\Scripts\python.exe docs/others/chain_analysis/plot_chain_length.py
Copy-Item docs/others/chain_analysis/smart_dispute_chain_length.png, docs/others/chain_analysis/smart_dispute_success.png -Destination docs/manuscript_NAACL/
.\.venv\Scripts\python.exe -m pytest docs/others/chain_analysis/test_chain_analysis.py -q -p no:cacheprovider --basetemp=.tmp/chain-analysis-pytest
```

Only re-export when the source archive containing all 18 runs is available. Pass its result directory to `export_raw_data.py --results-dir`; the exporter validates the full dataset before writing.

The plotting script produces dependency coverage with strict success, outcome-safety success, and the step heatmap, each as a 300-dpi PNG and a vector SVG. Figure-level titles and explanatory prose are omitted; model labels, axes, and legends remain. The compact paired-difference chart is retired. [Presentation notes](presentation_notes.md) contain captions, a heatmap reading guide, a worked case example, and the evidence needed for stronger claims. Scores and aggregation are unchanged. The NAACL manuscript uses the combined coverage/strict-success plot in Figure 2 and the outcome-safety plot in Figure 5; section 3.2 defines both RQ3 metrics before section 4.3 discusses them.

## Deliberately not collected

The compact export supports these figures, per-case/repeated-run analysis,
paired comparisons, matched-prefix diagnostics, first-pass versus final
scores, and selected-attempt call/turn/duration analysis.

It does **not** support genuine first-error hazards, action-level recovery
timing, argument/state-based semantic validation, or total token/retry cost.
Those require additional trace/state/usage evidence. Successful-event order
alone is insufficient, and no such claims are made here.
