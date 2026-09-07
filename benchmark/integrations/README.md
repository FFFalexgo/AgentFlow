# benchmark

Benchmark-specific code lives here, **outside** `src/evaluator`. The core under
`src/evaluator` is general purpose and must never import benchmark code.

## Layout

- `benchmark/dataset/<name>/` — the original benchmark dataset or repo checkout
  (git-ignored, not vendored). For tau2: `benchmark/dataset/tau2/`.
- `benchmark/integrations/<name>/` — the user-developed evaluator interface layer
  for that benchmark. It implements the `src/evaluator` contracts
  (`Benchmark` / `PreparedCase`) and is driven by the shared
  `evaluate(benchmark, agent)` loop.

```text
benchmark/
  dataset/
    tau2/            # tau2 clone; only the curated dataset is tracked (see .gitignore)
  integrations/
    tau2/            # tau2 interface layer (this repo's code)
      run_fake.py    # tau2-layer offline smoke run
    run_fake.py      # general offline smoke run of the core loop
```

## Design intent

To support a benchmark you **inherit two base classes** from the core
(`evaluator`) and implement only their abstract methods:

- `Benchmark` — implement `cases()` and `prepare_case(case)`. `evaluate(agent)`
  is provided and drives the shared serial loop.
- `PreparedCase` — pass your `request` and case-scoped `tools` to
  `super().__init__(...)` and implement `evaluate(report)`. Override `close()`
  only if the case holds resources.

The `@abstractmethod` gate is the correctness check: a subclass that omits a
required method cannot be instantiated. There is no per-benchmark test harness to
set up.

A layer takes only what it needs from a benchmark. For tau2 that is:

1. **Dataset task cases** — read the task JSON directly from
   `benchmark/dataset/tau2/data/tau2/domains/<domain>/tasks.json`. Do **not**
   import the `tau2` Python package or pull in its heavy dependencies.
2. **User-simulator LLM call** — drive the customer side with an injected chat
   model, using the tau2 user-simulator guidelines as the system prompt.

See `tau2/provider.py` for the full example (`Tau2Benchmark(Benchmark)` and
`Tau2PreparedCase(PreparedCase)`).

## Clone the tau2 dataset

```bash
git clone --depth 1 https://github.com/sierra-research/tau2-bench.git benchmark/dataset/tau2
```

Only the curated dataset is committed: `.gitignore` tracks the per-domain
`tasks.json` files and `user_simulator/*.md` guidelines, and ignores the rest of
the clone (its `.git`, `results`, per-domain databases, `web`, `src`, voice
audio, etc.) so the heavy checkout is never pushed. After cloning you may delete
the ignored directories to reclaim disk; the tracked dataset is enough for the
interface layer.

## Running the examples (offline)

```bash
# General bridge pattern (fake benchmark + agent):
PYTHONPATH=src ./.venv/bin/python benchmark/integrations/run_fake.py

# tau2 layer (real dataset cases, fake chat model + agent):
PYTHONPATH=src:benchmark/integrations ./.venv/bin/python -m tau2.run_fake
```

Neither makes a model or network call.
