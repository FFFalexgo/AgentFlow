# Dangerous Goods benchmark validity notice

**Original benchmark status: UNUSABLE - do not use its results for model or
agent capability comparisons.**

The current SOP-Bench `dangerous_goods` benchmark is underspecified. Its SOP
requires the agent to map a cumulative hazard score to Hazard Classes A-D, but
it does not define the score thresholds for those classes. The held-out labels
apply thresholds that are not available to the evaluated agent. Accuracy on
this benchmark therefore measures whether a model guesses the hidden mapping,
not only whether it follows the supplied policy.

This notice applies to the benchmark checkout currently under
`benchmarks/SOP-Bench/` and to all Dangerous Goods results produced from its
current `sop.txt` and `test_set_with_outputs.csv`.

## Evidence

Section 5.6 of the SOP defines the cumulative score as:

```text
hazard_score = safety score + handling score
             + transportation score + disposal score
```

Section 5.7 states only that a higher score has higher severity and that Class
D is the highest class. It provides no numerical ranges for Classes A, B, C,
or D.

The labels nevertheless use a stable, hidden partition at the observed score
boundaries:

| Observed hazard score | Label |
| ---: | --- |
| 4-7 | Hazard Class A |
| 8, 9, 12 | Hazard Class B |
| 15, 16 | Hazard Class C |
| 17-20 | Hazard Class D |

Scores 10, 11, 13, and 14 are not represented among the valid labeled rows,
so their intended mappings cannot be established directly from the dataset.
The observed labels are internally consistent; the defect is the missing
policy-to-label contract, rather than evidence of corrupted individual rows.

The failure pattern demonstrates the impact:

| Task | Component scores | Total | Model prediction | Hidden label |
| ---: | --- | ---: | --- | --- |
| 5 | 3 + 3 + 3 + 3 | 12 | Hazard Class C | Hazard Class B |
| 12 | 4 + 4 + 4 + 4 | 16 | Hazard Class D | Hazard Class C |
| 19 | 4 + 4 + 4 + 4 | 16 | Hazard Class D | Hazard Class C |

For these tasks, every required tool call succeeded and returned the dataset's
recorded component score. The model performed the required addition correctly.
Its predictions match a plausible alternative partition of 1-5 as A, 6-10 as
B, 11-15 as C, and 16-20 as D. Nothing in the supplied SOP rules out that
interpretation.

Two controlled Function Calling runs further show that increasing model
capability does not resolve the missing contract:

| Model configuration | Tasks | Task success | Tool accuracy |
| --- | ---: | ---: | ---: |
| `gpt-5.6-terra`, medium | 0-9 | 8/10 | 100% |
| `gpt-5.6-sol`, max | 0-9 | 9/10 | 100% |
| `gpt-5.6-sol`, max | 10-19 | 8/10 | 100% |

The errors move between boundary cases while tool accuracy remains perfect.
These scores must not be interpreted as estimates of model reasoning limits.

## Consequences

- Do not publish or compare Task Success Rate from the current Dangerous Goods
  benchmark as a model-quality result.
- Do not use the current results to rank Function Calling, ReAct, GraphAgent,
  or other agent architectures.
- Preserve existing run artifacts only as evidence of the benchmark defect.
- Mark any aggregate containing this domain as contaminated unless Dangerous
  Goods is excluded and the aggregate is recomputed.

## Conditions for reconsideration

The benchmark remains unusable until all of the following are completed:

1. Add explicit, exhaustive, non-overlapping score ranges for Classes A-D to
   SOP section 5.7, including every attainable score from 4 through 20.
2. Define how imputed component scores affect the final class at boundaries.
3. Validate every label against an executable version of that policy.
4. Add test cases for every boundary and currently absent score.
5. Version the corrected benchmark and rerun all reported experiments from
   scratch. Do not mix corrected results with the current artifacts.
6. Demonstrate that the corrected benchmark is not saturated for the target
   model class, using the complete dataset and harder boundary-focused cases.

Until then, the repository should treat `dangerous_goods` as a failed benchmark
validation, not as a valid evaluation domain.

## Local patched-policy diagnostic

A local experimental variant adds only four average-score intervals to section
5.7, without exposing the hazard-score ranges, the average formula, or special
cases. With that minimal patch, the Function Calling agent using
`gpt-5.6-luna` at medium reasoning scored 20/20 on task IDs 0-19 with 100% tool
accuracy. This supports the diagnosis that the original failures were caused
by the missing class boundaries. It also shows that, once the ambiguity is
removed, the evaluated 20-task prefix is saturated for Luna Function Calling
and has no remaining discriminative value for that model-agent configuration.

The original and patched forms are therefore both unsuitable for reported
model comparisons: the original measures guesses about an omitted rule, while
the patched evaluated prefix is too easy to distinguish capable systems. The
complete 274-task dataset has not yet been run with the patched policy, so this
evidence establishes saturation of task IDs 0-19 rather than proving full-set
saturation. Until a complete run and harder boundary-focused evaluation show
otherwise, treat the Dangerous Goods domain as unusable and exclude it from
aggregate benchmark scores.
