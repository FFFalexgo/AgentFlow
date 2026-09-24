# Gemma 4 31B — OpenRouter 30+5 benchmark

Date: 2026-09-24. Tested model: `google/gemma-4-31b-it`; executor profile:
`openrouter-haiku` (tool-based structured output); executor and customer
reasoning: medium; customer model: `gpt-5.6-terra`. The case set is p01–p30
plus p31, p35, p42, p46, and p47. Five workers ran the full suite.

| Run | Perfect cases | Notes |
| --- | ---: | --- |
| Gemma 4 31B, full 35 | 31/35 | Initial JSON-text fallback; 35 reports, no process errors |
| Gemma 4 31B, p42 rerun | 0/1 | Extended parser accepted JSON followed by commentary; coverage improved from 3/14 to 6/14, but customer-turn limit was reached |
| Qwen3.8 27B, repeat 2 | 26/35 | Same case set and tool-based structured-output profile |
| Qwen3.8 27B, repeat 3 | 29/35 | Same case set and tool-based structured-output profile |

The final Gemma score remains **31/35**. Its four non-perfect cases were:

| Case | Outcome | Observed issue |
| --- | --- | --- |
| p09 | waiting, 3/4 tools | Final close action not completed; maximum customer turns reached |
| p10 | failed, 2/3 tools | Required `search_transactions` call missing on two attempts |
| p35 | failed, 3/14 tools | Repeated action tool exceeded call limit; retry omitted the required action |
| p42 | failed, 3/14 tools | Initial run rejected valid fenced JSON with trailing explanation; corrected rerun reached 6/14, then maximum customer turns |

The parser change is scoped to Gemma 4 31B on `openrouter-haiku`. It accepts
the final plain JSON object or an initial complete JSON code fence, including
when Gemma appends prose after the fence. Node schema validation and required
business-tool checks remain in force. The p42 rerun shows the format fix works,
but does not justify credit for an unfinished business workflow.

Source summaries:
`openrouter-gemma4-31b-textjson-medium-30plus5-w5-20260924/summary.json`,
`openrouter-gemma4-31b-textjson-v2-p42-rerun-20260924/summary.json`,
`openrouter-qwen3.8-27b-toolstrategy-medium-30plus5-w5-repeat2-20260911/summary.json`,
and
`openrouter-qwen3.8-27b-toolstrategy-medium-30plus5-w5-repeat3-20260911/summary.json`.

These are individual model runs, not a statistically precise estimate of model
capability. The Gemma and Qwen runs occurred on different dates and may have
used different upstream routing conditions.
