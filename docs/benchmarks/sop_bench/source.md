# SOP-Bench source and selected data

The local source snapshot under `benchmark/dataset/sop-bench/` comes from [amazon-science/SOP-Bench](https://github.com/amazon-science/SOP-Bench/tree/2fdce4c57e6b02b725d5437ec079c142cffd8e07), at the revision recorded by [the remote referral-abuse implementation](https://github.com/FFFalexgo/AgentFlow/blob/bm/sop-bench-abuse-cc/docs/referral-abuse-hard-baseline.md). It was downloaded as a source archive without a nested Git repository.

Only the upstream license and these files under `src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/` are selected for version control:

| File | Purpose |
|---|---|
| `sop.txt` | Native referral-abuse v2 procedure |
| `metadata.json` | Declares `account_id` as the input and `final_decision` as the scored output |
| `test_set_with_outputs.csv` | All 200 original cases, evidence fields, and expected decisions |
| `toolspecs.json` | Names, descriptions, and argument schemas for the six native tools |
| `tools.py` | Native CSV-backed evidence lookups and informational tool |

These files are unchanged from upstream. The native tool implementation reads `test_set_with_outputs.csv`; it exposes selected evidence fields and does not return the expected decision. The unused `test_set_without_outputs.csv`, other benchmarks, shared runtime, and evaluator source remain available locally but ignored. Shared source dependencies will be selected when the integration's import boundary is implemented; this data selection alone is not a runnable bridge.

The upstream [CC-BY-NC-4.0 license](../../../benchmark/dataset/sop-bench/LICENSE) is retained. No provider configuration, integration runtime, graph, or scoring behavior is changed by this snapshot setup.
