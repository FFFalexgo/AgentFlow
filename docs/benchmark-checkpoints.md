# Durable benchmark task results

SOP-Bench writes one durable JSONL record immediately after each task finishes.
This applies to the Function Calling, ReAct, and DeepAgent runners because they
all use the shared evaluator.

The task result filename is:

```text
<benchmark>_<agent>_<model>_task_results.jsonl
```

Each record contains the task ID and input, prediction, expected output,
success status, task execution time, tool calls, and model metrics such as token
usage and model latency when the model exposes them. Each line is flushed and
synced to disk before the evaluator accepts another completed result.

If a process is terminated, completed lines remain usable. The project runners
load existing records by default and execute only unfinished tasks. An
incomplete final line caused by termination is ignored. Pass `--overwrite` to
discard saved records and rerun the selected tasks from the beginning.

Legacy `*_checkpoint.jsonl` files are still loaded so older interrupted runs
can be completed without losing their results.

The normal detailed CSV, result JSON, task metrics CSV, and metrics summary JSON
are generated from the task records after a clean run finishes. The JSONL file
is the durable source of truth for recovery and auditing.
