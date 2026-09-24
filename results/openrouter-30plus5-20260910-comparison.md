# OpenRouter 30+5 model comparison (2026-09-10 to 2026-09-17)

## Scope

- Cases: `p01`-`p30`, plus `p31`, `p35`, `p42`, `p46`, and `p47` (35 total).
- AgentFlow graph arm; customer simulator `gpt-5.6-terra`, medium reasoning.
- `final_reward` is the strict binary benchmark reward.

## Comparable results

| Model | Run | Strict pass | Completed | Ordered tool coverage |
|---|---|---:|---:|---:|
| DeepSeek V4 Flash | fixed full run, 5 workers | 24/35 (68.6%) | 25/35 | 168/234 (71.8%) |
| Claude Sonnet 5 | three full runs | 30-32/35 (85.7-91.4%) | 31-33/35 | 204-217/234 (87.2-92.7%) |
| Claude Haiku 4.5 | three full runs | 24-26/35 (68.6-74.3%) | 25-27/35 | 182-203/234 (77.8-86.8%) |
| Qwen3.8 27B | two full runs | 26-29/35 (74.3-82.9%) | 27-29/35 | 200-224/234 (85.5-95.7%) |

On strict pass rate, V4 Flash is tied with the lower Haiku runs, below the
Qwen3.8 27B runs by 2-5 cases, and below Sonnet 5 by 6-8 cases. Its ordered
tool coverage (71.8%) is also below both Sonnet 5 and Qwen3.8 27B.

## Other OpenRouter runs

| Model | OpenRouter model ID | Strict pass | Completed | Ordered tool coverage |
|---|---|---:|---:|---:|
| Qwen3 235B A22B Instruct 2507 | `qwen/qwen3-235b-a22b-2507` | 26/35 (74.3%) | 26/35 | 199/234 (85.0%) |
| Kimi K2.5 | `moonshotai/kimi-k2.5` | 20/35 (57.1%) | 26/35 | 151/234 (64.5%) |
| GLM 4.7 | `z-ai/glm-4.7` | 13/35 (37.1%) | 13/35 | 127/234 (54.3%) |
| DeepSeek V3.2 (original single pass) | `deepseek/deepseek-v3.2` | 9/35 (25.7%) | 9/35 | 72/234 (30.8%) |
| DeepSeek V3.1 (native structured output) | `deepseek/deepseek-chat-v3.1` | 0/35 (0.0%) | 0/35 | 0/234 (0.0%) |

The V4 Flash `dsv4ts-w5-35-20260909` run is excluded because all 35 cases
stopped in customer-turn limits (0/35). The comparable V4 result is the
fixed run above.

DeepSeek V3.2 had a retry-conditioned merged result of 24/35 (154/234
coverage), but it combines the original run with two failure-only retries and
is not a single-pass score.

## Result directories

- `results/dsv4fix-w5-35-20260909`
- `results/dispute-policy-suite-agentflow-sonnet5-current-full35-20260820`
- `results/dispute-policy-suite-agentflow-sonnet5-medium-preserve-search-35-rerun-20260820`
- `results/dispute-policy-suite-agentflow-sonnet5-medium-terminal-nodes-policy-fix-35-20260820`
- `results/dispute-policy-suite-agentflow-haiku45-compat-35-run1-20260821`
- `results/dispute-policy-suite-agentflow-haiku45-compat-35-run2-20260821`
- `results/dispute-policy-suite-agentflow-haiku45-compat-35-run3-20260821`
- `results/openrouter-qwen3.8-27b-toolstrategy-medium-30plus5-w5-repeat2-20260911`
- `results/openrouter-qwen3.8-27b-toolstrategy-medium-30plus5-w5-repeat3-20260911`
- `results/openrouter-deepseek-v3.2-medium-30plus5-retry2-merged-20260911`
