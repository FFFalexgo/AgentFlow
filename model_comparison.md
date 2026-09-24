# Model comparison: dispute-policy 30+5

The benchmark contains 35 cases: p01–p30 plus p31, p35, p42, p46, and p47.
Scores are strict binary rewards for the AgentFlow graph arm. `Completed`
counts cases that reached a completed status; tool coverage counts expected
business actions observed in the required order. Runs used a
`gpt-5.6-terra` customer simulator with medium reasoning.

| Model / run | Strict pass | Completed | Ordered tool coverage |
| --- | ---: | ---: | ---: |
| Claude Sonnet 5 (three runs) | 30–32/35 | 31–33/35 | 204–217/234 |
| **Gemma 4 31B** | **31/35** | **31/35** | **210/234** |
| Qwen3.8 27B (two runs) | 26–29/35 | 27–29/35 | 200–224/234 |
| Qwen3 235B A22B Instruct 2507 | 26/35 | 26/35 | 199/234 |
| Claude Haiku 4.5 (three runs) | 24–26/35 | 25–27/35 | 182–203/234 |
| DeepSeek V4 Flash | 24/35 | 25/35 | 168/234 |
| DeepSeek V3.2 (failed-case reruns merged) | 24/35 | — | 154/234 |
| Kimi K2.5 | 20/35 | 26/35 | 151/234 |
| GLM 4.7 | 13/35 | 13/35 | 127/234 |
| DeepSeek V3.2 (original single run) | 9/35 | 9/35 | 72/234 |
| DeepSeek V3.1 (native structured output) | 0/35 | 0/35 | 0/234 |

Gemma's score is from its complete 35-case run on 2026-09-24. A separate p42
rerun after improving JSON-code-fence parsing raised that case's tool coverage
from 3/14 to 6/14, but it still reached the customer-turn limit and did not
pass; Gemma's strict score therefore remains **31/35**. Its other non-passing
cases were p09, p10, and p35.

The DeepSeek V3.2 merged row combines the original run with failure-only
reruns and is not a single-pass score. The DeepSeek V3.1 native-structured
run encountered interface failures, so its zero score should not be read as
a standalone measure of model capability. Models were run on different dates
and, in some cases, with different integration settings; these numbers are
descriptive benchmark results, not a controlled statistical ranking.

Supporting summaries, each containing per-case scores and tool coverage, are
included under `results/`.
See the [earlier model comparison](results/openrouter-30plus5-20260910-comparison.md),
the [Gemma full-run summary](results/openrouter-gemma4-31b-textjson-medium-30plus5-w5-20260924/summary.json),
and the [Gemma p42 rerun summary](results/openrouter-gemma4-31b-textjson-v2-p42-rerun-20260924/summary.json).
Raw per-case reports, model-call logs, checkpoint databases, request copies,
and temporary test files are excluded because they contain local paths or
conversation content.
