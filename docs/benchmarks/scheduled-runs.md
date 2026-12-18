Frozen schedules for native benchmarks
======================================

[Banking](tau_banking/README.md) and [CRM](crm/README.md) are independent registered benchmarks. Each accepts its own exported `exchange/episode_manifest.json`, native checkout (`dataset_root`) and optional explicit Python path (`python`). AgentFlow needs only the export and the selected native environment. Its examples use sibling checkouts. The two projects exchange files and load their own Python packages separately.

The standard evaluator CLI validates the revisions, task inventory, sources and controller packages with `--dry-run`. An export fixes the task selection, trials and model roles. One evaluation group uses one domain package under `controllers/<domain>/package`. The native worker owns the environment, customer simulation, termination and grading. The actor sends replies through `ask_customer`. Each attempt has a fresh workspace and a timeout.

The standard runner saves settings, progress, summaries and per-case results. Keep the entire output private. Import only `results.jsonl` in Policy2Graph. It preserves manifest order, native IDs, trial, checks and nullable scores. On technical failures the shared runner can record a failed job with zero. The exchange retains a null native score when no verdict exists. The replay uses scripted providers and labels usage as fixture data. It provides no evidence of live model quality.

Measured runs
-------------

Use a measured manifest, a new `output_dir` and explicit `live = true` in a separate TOML config. Install the AgentFlow Codex dependency group and authenticate locally. Native simulator and judge calls use LiteLLM with `OPENAI_API_KEY`. These runs can incur charges. The offline profiles cannot activate them. Provider access needs separate verification.

For a custom retriever, set `retriever` to the trusted `module:callable` in the export. It takes a [RetrievalRequest](../../benchmark/integrations/exchange.py) and returns ranked EvidenceHit values. Only frozen public passages or matching structured records in the active scope can be delivered. The retrieval trace records candidates and the prefix delivered under the unit and byte limits.

For an ungraded infrastructure or judge failure, first check whether saved outputs can be regraded. A fresh run requires remaining manifest retry capacity, a new output directory, the next `attempt`, ordered `retry_results` paths and a `replacement_reason`. Validate with `--dry-run` first. Each prior ledger must show a consecutive ungraded failure for that execution ID. The runner records the replacement before execution. Import ledgers in order and preserve the originals.
