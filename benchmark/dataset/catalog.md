# Benchmark dataset catalog

This directory holds benchmark data and the native source files needed by our integrations. It contains selected, sometimes adapted files from upstream projects. Extra files in a local download may be ignored by Git and will not appear in a fresh checkout of this repository.

**Paper experiment reproducibility note — 20260914**

The [benchmark graphs](../graph/) and [experiment setups](../configs/) associated with this catalog are similar to those used in our paper. We retain them to support reproducibility of the paper's experiments. They preserve the existing exposure of all case-bound benchmark tools to every graph node and have not been further optimized for the new executor structure or its node-level tool capabilities.

Inventory checked on 2026-09-12 against `git ls-files benchmark/dataset` and the dataset rules in [`.gitignore`](../../.gitignore).

| Directory | Public source | Recorded upstream commit | Current integration support |
|---|---|---|---|
| [`tau2/`](tau2/) | [Sierra Research tau2-bench](https://github.com/sierra-research/tau2-bench) | [`672227c6b6676edc20d57ea53b7000262aae77b9`](https://github.com/sierra-research/tau2-bench/tree/672227c6b6676edc20d57ea53b7000262aae77b9) | Retail and telecom text tasks with native tools and reward scoring |
| [`sop-bench/`](sop-bench/) | [Amazon Science SOP-Bench](https://github.com/amazon-science/SOP-Bench) | [`2fdce4c57e6b02b725d5437ec079c142cffd8e07`](https://github.com/amazon-science/SOP-Bench/tree/2fdce4c57e6b02b725d5437ec079c142cffd8e07) | Referral-abuse v2: 200 rows, six native tools, native decision parsing/comparison |
| [`smart-dispute/`](smart-dispute/) | [FFFalexgo/AgentFlow](https://github.com/FFFalexgo/AgentFlow/tree/bm/disput) | bm/disput snapshot copied 2026-09-13 | 50 CCE0001 V58.0 cases, 19 business tools, customer simulation, and deterministic scoring |

## Tau2 provenance

`tau2/` was obtained from the public Sierra Research repository. The original download's branch name and date were not recorded, and this directory has no upstream `.git` metadata. The commit above is the recorded source snapshot; do not substitute our repository's `feat/tau2` branch or its commits for the upstream version. Existing attribution records that the reused source and required data were compared with this upstream commit on 2026-09-10.

License: [MIT, copyright 2025 Sierra Research](tau2/LICENSE). Experiment provenance records this version as `SOURCE_REVISION` in [the Tau2 integration](../integrations/tau2/evaluator.py). Detailed source adaptations and scoring behavior are documented in [the integration guide](../../docs/benchmarks/tau2/README.md#source-and-adaptations).

## Tau2 files retained in Git

The following 39 files are tracked under `tau2/`. Paths below are relative to that directory.

```text
LICENSE
data/tau2/domains/airline/tasks.json
data/tau2/domains/banking_knowledge/tasks.json
data/tau2/domains/mock/tasks.json
data/tau2/domains/retail/db.json
data/tau2/domains/retail/policy.md
data/tau2/domains/retail/split_tasks.json
data/tau2/domains/retail/tasks.json
data/tau2/domains/telecom/db.toml
data/tau2/domains/telecom/main_policy.md
data/tau2/domains/telecom/split_tasks.json
data/tau2/domains/telecom/tasks.json
data/tau2/domains/telecom/tech_support_manual.md
data/tau2/domains/telecom/user_db.toml
data/tau2/user_simulator/simulation_guidelines.md
data/tau2/user_simulator/simulation_guidelines_tools.md
data/tau2/user_simulator/simulation_guidelines_voice.md
data/tau2/user_simulator/simulation_guidelines_voice_tools.md
src/tau2/__init__.py
src/tau2/domains/__init__.py
src/tau2/domains/retail/__init__.py
src/tau2/domains/retail/data_model.py
src/tau2/domains/retail/tools.py
src/tau2/domains/retail/utils.py
src/tau2/domains/telecom/__init__.py
src/tau2/domains/telecom/data_model.py
src/tau2/domains/telecom/sync.py
src/tau2/domains/telecom/tools.py
src/tau2/domains/telecom/user_data_model.py
src/tau2/domains/telecom/user_tools.py
src/tau2/domains/telecom/utils.py
src/tau2/environment/__init__.py
src/tau2/environment/db.py
src/tau2/environment/tool.py
src/tau2/environment/toolkit.py
src/tau2/utils/__init__.py
src/tau2/utils/io_utils.py
src/tau2/utils/pydantic_utils.py
src/tau2/utils/utils.py
```

Retail and telecom include their databases, policies, splits, tasks, and executable domain tools. Airline, banking knowledge, and mock currently retain only task records. Voice guidelines are also retained, but their presence does not mean voice evaluation is supported.

The files under `src/tau2/environment/` provide database and tool support classes. The integration does not import or instantiate Tau2's `Environment` or `TelecomEnvironment`, runner, orchestrator, simulator runtime, or voice stack. Upstream evaluator files are not tracked here; the needed text scoring logic is adapted in [integration `scoring.py`](../integrations/tau2/scoring.py).

## Local adaptations and excluded files

The retained source is adapted from the pinned snapshot. Package imports and utility dependencies are reduced for domain-only execution, mutable VPN defaults are copied to preserve case isolation, and telecom synchronization is extracted from `TelecomEnvironment.sync_tools` into `domains/telecom/sync.py`. That standalone file is a local extraction, not an upstream file at the recorded commit. See the integration guide for the full adaptation list.

The rest of the downloaded checkout remains ignored: unrelated source modules, upstream tests, examples, scripts, documentation, assets, and project configuration. Locally present ignored files are not dependencies supplied by this repository. Generated experiment results belong under `benchmark/results/`, outside this dataset catalog.

## SOP-Bench provenance

`sop-bench/` comes from the public [Amazon Science SOP-Bench repository](https://github.com/amazon-science/SOP-Bench). The downloaded directory has no upstream Git metadata, and the original download branch is unknown. Its license, referral-abuse v2 files, and decision parser were compared directly with the recorded upstream revision on 2026-09-12, allowing line-ending differences and the parser logging adaptation below.

License: [CC-BY-NC-4.0, Amazon.com, Inc. or its affiliates](sop-bench/LICENSE). The bundled source/data revision is recorded as `SOURCE_REVISION` in [the SOP-Bench integration](../integrations/sop_bench/evaluator.py). A caller-supplied dataset root has unknown source/data provenance unless the caller supplies it.

## SOP-Bench source and data bundle

The `.gitignore` allowlist covers these seven files. Paths are relative to `sop-bench/`.

```text
LICENSE
src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/metadata.json
src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/sop.txt
src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/test_set_with_outputs.csv
src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/tools.py
src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/toolspecs.json
src/amazon_sop_bench/evaluation/parser.py
```

| File | Purpose |
|---|---|
| `metadata.json` | Names the benchmark and declares `account_id` as input and `final_decision` as output |
| `sop.txt` | Authoritative referral-abuse procedure, decision rules, and output format |
| `test_set_with_outputs.csv` | 200 cases with unique account IDs, account evidence, and private reference decisions |
| `tools.py` | `ReferralAbuseDetectionV2Manager` and its native account-evidence functions |
| `toolspecs.json` | Names, descriptions, and argument schemas for the six exposed native tools |
| `evaluation/parser.py` | `OutputParser.parse_decision` and `compare_decisions` for native decision scoring |

The supported benchmark is `referral_abuse_detection_v2`. Integration task IDs are original zero-based CSV row positions (`0` through `199`); `account_id` is retained separately. The CSV remains benchmark-owned: the agent receives its account ID and evidence returned by tools, while `final_decision` is private grading data. The tool named `determine_enforcement_action` returns general guidance, not the account's reference decision.

Executable graph packages live separately under `benchmark/graph/sop_bench/`. The dataset bundle supplies their authoritative SOP text.

## SOP-Bench adaptations and dependencies

Tool bodies and source data are unchanged. The parser uses standard-library logging instead of the upstream package-specific logger. The integration loads `tools.py` and `parser.py` as standalone modules, avoiding upstream package initialization and its agent/provider/runner imports. Native tools and the parser require pandas, which is declared in the project's runtime dependencies.

The integration converts pandas' NaN representation of `account_rehabilitation_status="None"` back to the source enum string before returning tool output. Genuine missing violation dates remain JSON null; the CSV is unchanged.

Other downloaded SOP-Bench datasets, runtime modules, tests, examples, documentation, and project configuration remain ignored and are not dependencies of this integration. Support currently covers referral-abuse v2 only. See [the SOP-Bench guide](../../docs/benchmarks/sop_bench/README.md) for loading, tool execution, and scoring behavior.

**Smart Dispute provenance and integration**

The [smart-dispute dataset](smart-dispute/) contains 50 original JSON scenarios in dispute_policy_cases/ and the original dispute_policy_common30.json selection manifest, copied on 2026-09-13 from [FFFalexgo/AgentFlow, bm/disput](https://github.com/FFFalexgo/AgentFlow/tree/bm/disput). The source tip inspected was dated 2026-09-01 with subject "add back result files". Its policy is CCE0001 V58.0. Dataset files are preserved byte-for-byte. The source branch contained no license file.

The unchanged policy and migrated executable package live under [benchmark/graph/smart_dispute/cce0001](../graph/smart_dispute/cce0001/). The [integration](../integrations/smart_dispute/) provides a typed loader, 19 local business tools, the original customer-simulator prompt, and deterministic scoring through the shared evaluator. The additional form-population tool enforces Step 14 before email sending. Runtime identifiers are normalized without editing the source JSON. A full 50-case run is complete; see the [Smart Dispute guide](../../docs/benchmarks/smart_dispute/README.md) for configuration, scoring boundaries, retained results, and known failures.

## Keeping this catalog current

When importing or updating a dataset, record its public repository, exact upstream commit, original branch when known, license, retained files, local adaptations, and supported scope. Update this catalog alongside the relevant `.gitignore` rules and integration provenance. Confirm the actual tracked inventory with `git ls-files -- benchmark/dataset`; an ignore exception permits tracking but does not itself add a file to Git.
