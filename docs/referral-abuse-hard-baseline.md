# Referral Abuse Detection Hard baseline

This smoke run evaluates the first five tasks (indices `0` through `4`) from
SOP-Bench `referral_abuse_detection_v2`, the hard Referral Abuse Detection
variant. The branch starts from `main` commit
`4eece6b8d6f7005aba9551a54c34dfb44153df12`; the benchmark checkout is commit
`2fdce4c57e6b02b725d5437ec079c142cffd8e07`.

## Configuration

- Model: Codex `gpt-5.6-luna`, reasoning effort `medium`
- Agent: minimal DeepAgent baseline
- Inputs: raw SOP and the task JSON in the user message
- Tools: benchmark-provided tools only
- Disabled: memory, skills, subagents, AgentFlow graph, and extra tools
- Execution: one worker, five contiguous tasks

## Result

The run completed all five tasks and scored **4/5 (80%)**. Every benchmark
tool call was scored correct. Task `1` was the only failure: the agent predicted
`temporary suspension`, while the expected decision was `No Action`.

| Task | Predicted | Expected | Correct |
| ---: | --- | --- | :---: |
| 0 | Account Closure | Account Closure | Yes |
| 1 | Temporary Suspension | No Action | No |
| 2 | No Action | No Action | Yes |
| 3 | No Action | No Action | Yes |
| 4 | No Action | No Action | Yes |

The official detailed CSV and result JSON are under
`results/sopbench-referral-abuse-hard-baseline-luna-first5/`.

## Reproduce

```powershell
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe scripts\run_sop_bench_baseline.py `
  --sop-bench-root benchmarks\SOP-Bench `
  --benchmark referral_abuse_detection_v2 `
  --start-index 0 `
  --num-tasks 5 `
  --max-workers 1 `
  --model gpt-5.6-luna `
  --reasoning-effort medium
```

This five-task prefix is a smoke sample, not an estimate of full-dataset
performance.
