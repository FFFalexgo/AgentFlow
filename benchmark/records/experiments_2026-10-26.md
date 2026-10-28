# Three-run benchmark results

Updated 2026-10-27. This record consolidates six complete three-run suites using Google Gemma 4: Baseline and AgentFlow on SOP-Bench Referral Abuse, Tau2 Retail, and Tau2 Telecom. These comprise 18 runs and 1,680 selected case executions.

## Datasets and experiment setup

| Benchmark | Evaluated selection | Dataset folder | Saved results folder |
|---|---|---|---|
| SOP-Bench: Referral Abuse | All 200 rows of referral_abuse_detection_v2/test_set_with_outputs.csv | [benchmark/dataset/sop-bench/src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2](../dataset/sop-bench/src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/) | [paper_results/sop_bench](paper_results/sop_bench/) |
| Tau2 Retail | All 40 cases in the pinned test split; tasks.json and split_tasks.json | [benchmark/dataset/tau2/data/tau2/domains/retail](../dataset/tau2/data/tau2/domains/retail/) | [paper_results/tau2_retail](paper_results/tau2_retail/) |
| Tau2 Telecom | All 40 cases in the pinned test split; tasks.json and split_tasks.json | [benchmark/dataset/tau2/data/tau2/domains/telecom](../dataset/tau2/data/tau2/domains/telecom/) | [paper_results/tau2_telecom](paper_results/tau2_telecom/) |

Every suite uses Google Gemma 4 26B A4B (`google/gemma-4-26b-a4b-it`) through OpenRouter, high reasoning, automatic tool choice, four workers, and three separate runs of the same case selection. Retail and Telecom use `anthropic/claude-sonnet-5` for customer simulation; Retail and Telecom also configure it for native judging when required. SOP-Bench requires only the agent. Exact settings, selected dataset records, and case evidence are retained in the [compact paper results](paper_results/README.md).

## Task success

Pass¹ is the fraction of selected cases that pass in one run, using the final outcome under the configured retry allowance (`max_retries=1`). Mean Pass¹ averages the three runs. Pass³ is the fraction of matching cases that pass in all three runs. Failures remain in the denominator. These are the retained scheduled results; selective manual reruns are excluded.

| Benchmark | Method | Cases/run | Pass¹ run 1 | Pass¹ run 2 | Pass¹ run 3 | Mean Pass¹ | Pass³ |
|---|---|---:|---:|---:|---:|---:|---:|
| SOP-Bench: Referral Abuse | Baseline | 200 | 91.50% | 94.50% | 91.00% | 92.33% | 84.50% |
| SOP-Bench: Referral Abuse | AgentFlow | 200 | 98.50% | 98.00% | 97.50% | 98.00% | 94.50% |
| Tau2 Retail | Baseline | 40 | 77.50% | 72.50% | 85.00% | 78.33% | 60.00% |
| Tau2 Retail | AgentFlow | 40 | 77.50% | 77.50% | 87.50% | 80.83% | 70.00% |
| Tau2 Telecom | Baseline | 40 | 42.50% | 52.50% | 47.50% | 47.50% | 27.50% |
| Tau2 Telecom | AgentFlow | 40 | 92.50% | 95.00% | 87.50% | 91.67% | 80.00% |

## Agent token usage

Entries list run 1 / run 2 / run 3. Values are thousands of recorded agent tokens per selected case (1 K = 1,000), including retained attempts and excluding simulator/judge consumption. Cached input and reasoning output are already included, not added again. Usage missing from provider responses is unmeasured.

| Benchmark | Method | Input K/case, runs 1 / 2 / 3 | Mean input K/case | Output K/case, runs 1 / 2 / 3 | Mean output K/case |
|---|---|---|---:|---|---:|
| SOP-Bench: Referral Abuse | Baseline | 30.181 / 28.833 / 29.470 | 29.495 | 4.989 / 4.935 / 5.056 | 4.993 |
| SOP-Bench: Referral Abuse | AgentFlow | 83.530 / 82.423 / 82.929 | 82.961 | 11.739 / 11.684 / 11.606 | 11.676 |
| Tau2 Retail | Baseline | 100.764 / 88.032 / 104.240 | 97.679 | 4.703 / 3.889 / 4.656 | 4.416 |
| Tau2 Retail | AgentFlow | 155.907 / 149.363 / 156.031 | 153.767 | 4.186 / 3.872 / 4.479 | 4.179 |
| Tau2 Telecom | Baseline | 125.393 / 121.055 / 114.961 | 120.470 | 8.443 / 7.844 / 7.167 | 7.818 |
| Tau2 Telecom | AgentFlow | 228.427 / 258.283 / 250.219 | 245.643 | 12.847 / 14.641 / 14.066 | 13.851 |

## Exact result sources

The links below point to the compact Git-visible dataset. Each run contains its settings, final progress, per-job summary, case trajectories, and one policy package. Its sources.json identifies the original raw data. Paths are relative to this record.

| Benchmark | Method | Metrics report | Run 1 results | Run 2 results | Run 3 results |
|---|---|---|---|---|---|
| SOP-Bench: Referral Abuse | Baseline | [Results](paper_results/sop_bench/results.json) | [Run 1](paper_results/sop_bench/baseline_gemma4_26b_a4b_run1/) | [Run 2](paper_results/sop_bench/baseline_gemma4_26b_a4b_run2/) | [Run 3](paper_results/sop_bench/baseline_gemma4_26b_a4b_run3/) |
| SOP-Bench: Referral Abuse | AgentFlow | [Results](paper_results/sop_bench/results.json) | [Run 1](paper_results/sop_bench/agentflow_gemma4_26b_a4b_run1/) | [Run 2](paper_results/sop_bench/agentflow_gemma4_26b_a4b_run2/) | [Run 3](paper_results/sop_bench/agentflow_gemma4_26b_a4b_run3/) |
| Tau2 Retail | Baseline | [Results](paper_results/tau2_retail/results.json) | [Run 1](paper_results/tau2_retail/baseline_gemma4_26b_a4b_run1/) | [Run 2](paper_results/tau2_retail/baseline_gemma4_26b_a4b_run2/) | [Run 3](paper_results/tau2_retail/baseline_gemma4_26b_a4b_run3/) |
| Tau2 Retail | AgentFlow | [Results](paper_results/tau2_retail/results.json) | [Run 1](paper_results/tau2_retail/agentflow_gemma4_26b_a4b_run1/) | [Run 2](paper_results/tau2_retail/agentflow_gemma4_26b_a4b_run2/) | [Run 3](paper_results/tau2_retail/agentflow_gemma4_26b_a4b_run3/) |
| Tau2 Telecom | Baseline | [Results](paper_results/tau2_telecom/results.json) | [Run 1](paper_results/tau2_telecom/baseline_gemma4_26b_a4b_run1/) | [Run 2](paper_results/tau2_telecom/baseline_gemma4_26b_a4b_run2/) | [Run 3](paper_results/tau2_telecom/baseline_gemma4_26b_a4b_run3/) |
| Tau2 Telecom | AgentFlow | [Results](paper_results/tau2_telecom/results.json) | [Run 1](paper_results/tau2_telecom/agentflow_gemma4_26b_a4b_run1/) | [Run 2](paper_results/tau2_telecom/agentflow_gemma4_26b_a4b_run2/) | [Run 3](paper_results/tau2_telecom/agentflow_gemma4_26b_a4b_run3/) |
