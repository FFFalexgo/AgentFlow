# Deep Agents Executor Implementation Plan

## Purpose

This document is the review index for the Deep Agents graph executor. Detailed design is split into focused subplans so each contract can be reviewed independently.

## Settled decisions

- One Python application contains a deterministic LangGraph coordinator and a Deep Agent node runner.
- The coordinator owns traversal, attempts, controls, routing, node history, and final execution status.
- A Deep Agent executes one node attempt and never chooses the next node.
- Multiple entry paths execute sequentially in declared order.
- Fan-out and fan-in are rejected in the first implementation.
- Each execution uses one validated runtime graph named `graph.json`.
- Each execution may include an additive `overlay.json` bound to the exact graph.
- Graph construction produces a graph-bound `memory.md` containing reviewed predefined variables, definitions, scopes, empty value areas, and an execution-ID placeholder.
- Each execution has one shared writable `memory.md`.
- The executor creates `memory.md` by validating the graph-bound template and replacing only its execution-ID placeholder.
- Deep Agents loads both `AGENTS.md` and `memory.md` through its native `memory=` argument.
- Runtime inputs and optional Markdown knowledge are ordinary files under `inputs/`.
- Deep Agents accesses workspace files through its native `FilesystemBackend` and filesystem tools.
- Stable agent behavior belongs in runtime `AGENTS.md`.
- The invocation message contains current-node information plus applicable graph-wide and node-specific overlay guidance.
- Node skills and knowledge references are the deterministic union of graph and overlay bindings.
- The executor does not implement custom input, memory, knowledge, history, checkpoint, shell, or subagent tools.
- LangGraph checkpointing provides durable workflow state.
- The only content hash added by the executor is the graph hash required by `node-history.schema.json`.

## Subplans

1. [Graph contracts and execution workspace](deepagent_executor/01_GRAPH_AND_WORKSPACE.md)
2. [Deep Agent runtime and node instruction](deepagent_executor/02_DEEP_AGENT_RUNTIME.md)
3. [LangGraph workflow, controls, and history](deepagent_executor/03_WORKFLOW_AND_HISTORY.md)
4. [Testing and delivery](deepagent_executor/04_TESTING_AND_DELIVERY.md)

## Review order

1. Confirm graph validation, topology restrictions, and workspace ownership.
2. Review the complete runtime `AGENTS.md` contract.
3. Review one assembled Decide-node message.
4. Confirm `NodeResult`, filesystem permissions, and Deep Agents construction.
5. Confirm LangGraph state, attempt controls, history writes, and resume behavior.
6. Confirm tests, package layout, CLI, and delivery phases.

## Implementation order

Implementation follows the same order as the subplans. The graph and history contracts come first, followed by the runtime agent, the coordinator, and the paystub execution fixture.
