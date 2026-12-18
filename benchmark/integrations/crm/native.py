"""Native CRM adapter. The outer harness owns all turns, business state and grading."""

import asyncio
import json
import sys
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

from harness import bench_runner as runner
from harness import benchmark_spec as spec
from harness.models import AgentResponse, ChatMessage, Role, ToolCall
from harness.tools.environment import ToolEnvironment
from benchmark.integrations.native_protocol import serve, Channel, check


def inventory() -> dict[str, dict]:
    """Reconcile the original CRM lock and every native task and policy."""
    manifest = spec.load_manifest()
    lock = spec.build_lock(manifest)
    lock["artifacts"] = {Path(k).as_posix(): v for k, v in lock["artifacts"].items()}
    if lock != json.loads(Path(manifest["lock_file"]).read_text("utf-8")):
        raise ValueError("CRM harness differs from its frozen lock")
    tasks = {}
    assertions = judged = restricted = 0
    for domain, paths in manifest["domains"].items():
        for task in runner.load_tasks(paths["tasks"]):
            if task.domain != domain or task.id in tasks:
                raise ValueError("Ambiguous CRM task identity")
            checks = ["action"]
            for name in ("args", "order", "state"):
                if getattr(task, f"expected_{name}"):
                    checks.append(name)
            if task.forbidden_actions or task.forbidden_args:
                checks.append("forbidden")
            if task.forbidden_state:
                checks.append("collateral")
            checks.extend(f"semantic_{n}" for n in range(len(task.expected_response_semantic or [])))
            tasks[task.id] = {"domain": domain, "required": checks}
            assertions += len(task.expected_response_semantic or [])
            judged += bool(task.expected_response_semantic)
            restricted += bool(task.forbidden_actions or task.forbidden_args or task.forbidden_state)
    if (len(manifest["domains"]), len(tasks), assertions, judged, restricted) != (9, 555, 465, 402, 165):
        raise ValueError("Unexpected CRM grading inventory")
    return tasks


class TurnAgent:
    """Translate one native request into tool attempts and a single public reply."""

    def __init__(self, channel: Channel, environment: ToolEnvironment, policy: str) -> None:
        self.policy = policy
        self.channel = channel
        self.registry = environment.create_registry()
        self.environment = environment
        self.initial = environment.get_state()

    async def run(self, user_message: str, history: list[ChatMessage]) -> AgentResponse:
        """Wait off the event loop, returning only this turn's business events."""
        if self.channel.seq == 0:
            tools = [tool.function.model_dump() for tool in self.registry.get_definitions()]
            self.channel.send("open", content=user_message, tools=tools, policy="")
        else:
            self.channel.send("customer", content=user_message)
        messages = []
        calls = []
        while True:
            command = await asyncio.to_thread(self.channel.receive)
            if command.name == "search_policy":
                self.channel.send("tool", content=self.policy, ok=True)
                continue
            if command.name == "ask_customer":
                content = command.arguments["message"]
                messages.append(ChatMessage(role=Role.ASSISTANT, content=content))
                return AgentResponse(
                    content=content, iterations=len(calls) + 1,
                    tool_calls_made=calls, turn_messages=messages,
                )
            call = ToolCall(id=command.call_id, name=command.name, arguments=command.arguments)
            result = await self.registry.execute_with_status(call.name, call.arguments)
            calls.append({**call.model_dump(), "result": result.result, "ok": result.ok})
            messages.extend((
                ChatMessage(role=Role.ASSISTANT, tool_calls=[call]),
                ChatMessage(role=Role.TOOL, tool_call_id=call.id, name=call.name, content=result.result),
            ))
            self.channel.send("tool", content=result.result, ok=result.ok)


def outcome(task: runner.Task, trace: runner.ConversationTrace) -> dict[str, Any]:
    """Keep native failures binding and distinguish omitted assertions from a pass."""
    checks = {"action": check(runner._trace_action_pass(trace))}
    for name, required in (
        ("args", task.expected_args), ("order", task.expected_order),
        ("state", task.expected_state), ("collateral", task.forbidden_state),
        ("forbidden", task.forbidden_actions or task.forbidden_args),
    ):
        checks[name] = check(getattr(trace, f"{name}_passed")) if required else "unasserted"
    required = task.expected_response_semantic or []
    audit = trace.response_judge or {}
    criteria = audit.get("criteria", [])
    complete = (
        isinstance(trace.response_passed, bool)
        and len(criteria) == len(required)
        and [item.get("criterion_id") for item in criteria] == [
            f"criterion_{n + 1}" for n in range(len(required))
        ]
    )
    for n in range(len(required)):
        met = criteria[n].get("met") if complete else None
        checks[f"semantic_{n}"] = check(met if isinstance(met, bool) else None)
    native = runner._trace_task_success(trace)
    error = None
    if trace.error_kind == "grader_infrastructure":
        error = "judge_error"
    elif native is None:
        error = "infra_error"
    elif not trace.error and "unavailable" in checks.values():
        error = "judge_error" if any(
            key.startswith("semantic_") and value == "unavailable" for key, value in checks.items()
        ) else "infra_error"
    elif native and "fail" in checks.values():
        error = "judge_error"
    usage = [{
        "role": "simulator", "tokens": trace.user_sim_usage,
        "latency_seconds": trace.user_sim_seconds, "cost": trace.user_sim_cost_usd,
    }]
    if audit:
        usage.append({
            "role": "judge", "tokens": audit.get("usage") or {},
            "latency_seconds": audit.get("wall_seconds"), "cost": audit.get("cost_usd"),
            "cache_hit": audit.get("cache_hit"),
        })
    return {
        "termination": trace.error_kind or ("timeout" if trace.timed_out else
                                            "stopped" if trace.stopped else "max_turns"),
        "native_score": None if error else float(native),
        "checks": checks, "error_kind": error, "usage": usage,
    }


def run(settings: dict, channel: Channel) -> dict:
    """Patch just the worker-local factory while running the original outer loop."""
    episode = settings["episode"]
    roles = settings["roles"]
    output = Path(settings["trace"])
    defaults = spec.executor_environment()
    defaults.update(
        USER_LLM_MODEL="openai/" + roles["simulator"], JUDGE_LLM_MODEL="openai/" + roles["judge"],
        LLM_MODEL=roles["actor"], LLM_PROVIDER="codex", LITELLM_NUM_RETRIES="0",
        TASK_TIMEOUT=str(settings["timeout"]),
        JUDGE_CACHE_DIR=str(output / "judge_cache"), JUDGE_MAX_ATTEMPTS="1",
    )
    os.environ.update(defaults)
    paths = spec.load_manifest()["domains"][episode["scope_id"]]
    task = next(t for t in runner.load_tasks(paths["tasks"]) if t.id == episode["task_id"])
    bound = None

    def create_agent(config_path: str | None, environment: ToolEnvironment | None = None) -> TurnAgent | None:
        nonlocal bound
        if environment is not None:
            bound = TurnAgent(channel, environment, Path(paths["policy"]).read_text("utf-8"))
        return bound

    with patch.object(runner, "_create_agent", create_agent):
        traces = asyncio.run(runner.run_benchmark(
            tasks_path=paths["tasks"], filter_tasks=[task.id], output_dir=str(output),
            max_turns=settings["max_turns"], trials=1, base_seed=episode["trial"],
        ))
    if len(traces) != 1 or traces[0].task_id != task.id or bound is None:
        raise ValueError("Missing native CRM trace")
    profile = {key: value for key, value in defaults.items() if key.startswith(("USER_", "JUDGE_"))}
    for key in ("USER_TEMPERATURE", "JUDGE_TEMPERATURE", "JUDGE_CACHE_DIR"):
        profile.pop(key)
    state = {
        "initial": bound.initial, "final": bound.environment.get_state(),
        "profile": profile, "native_client_retries": 0,
    }
    (output / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return outcome(task, traces[0])


if __name__ == "__main__":
    sys.stdout = sys.stderr
    serve("crm", inventory, run)
