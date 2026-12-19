"""One isolated, synchronous AgentFlow controller driving a separate native process."""

import json
import os
import subprocess
from pathlib import Path
from threading import Lock, Timer
from typing import Any, Literal

from evaluator import EvaluatorConfig
from evaluator.contracts import AgentReport, BenchmarkResult, ConversationMessage, PreparedCase
from evaluator.tools import EvaluatorTool
from langchain.tools import ToolRuntime
from pydantic import BaseModel, Field


class ScheduledConfig(EvaluatorConfig):
    """Select native tasks, their harness and executable graph packages."""

    dataset_root: Path
    graph_root: Path
    python: Path | None = None
    provider_config: Path = Path(__file__).resolve().parents[1] / "configs/native_actor.toml"
    agents: tuple[Literal["agentflow"]] = ("agentflow",)
    max_retries: Literal[0] = 0
    num_trials: int = Field(default=1, strict=True, gt=0)
    live: bool = False
    simulator: str = Field(default="gpt-6.2-sol", min_length=1)
    judge: str = Field(default="gpt-6.2-sol", min_length=1)
    max_turns: int = Field(default=30, gt=0)
    timeout: int = Field(default=1200, gt=0)

    @property
    def interpreter(self) -> Path:
        """Default to the native checkout's isolated interpreter."""
        executable = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
        return self.python or self.dataset_root / executable


class Episode(BaseModel, frozen=True):
    """One independent trial for a native task."""

    execution_id: str
    task_id: str
    scope_id: str
    trial: int
    required: tuple[str, ...]


def grade(episode: Episode, outcome: dict) -> bool | None:
    """Require a native pass and all mandatory checks. Preserve unavailable evidence."""
    if outcome["error_kind"] in {"infra_error", "judge_error"}:
        return None
    if outcome["error_kind"]:
        return False
    if episode.scope_id == "banking_knowledge" and outcome["termination"] not in {"USER_STOP", "AGENT_STOP"}:
        return False
    checks = outcome["checks"]
    missing = [name for name in episode.required if checks.get(name) not in {"pass", "fail"}]
    if any(name.startswith("semantic_") for name in missing):
        outcome["error_kind"] = "judge_error"
        return None
    if outcome["native_score"] is None or (outcome["native_score"] == 1 and missing):
        outcome["error_kind"] = "infra_error"
        return None
    return outcome["native_score"] == 1 and all(checks[name] == "pass" for name in episode.required)


def worker(python: Path, harness: Path, script: Path) -> dict[str, Any]:
    """Isolate native imports and disable LiteLLM's online cost-map lookup."""
    return {
        "args": [str(python.resolve()), "-B", "-u", str(script.resolve())],
        "cwd": harness,
        "text": True,
        "encoding": "utf-8",
        "env": {
            **os.environ,
            "PYTHONPATH": os.pathsep.join((str(harness.resolve() / "src"), str(Path(__file__).resolve().parents[2]))),
            "PYTHONUTF8": "1",
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "LOGURU_LEVEL": "ERROR",
        },
    }


class NativeCase(PreparedCase):
    """Keep exactly one controller workspace and one native environment per attempt."""

    dataset: str

    def __init__(
        self, config: ScheduledConfig, episode: Episode, trace: Path, command: dict, actor: str,
    ) -> None:
        super().__init__(())
        self.config = config
        self.actor = actor
        self.episode = episode
        self.trace = trace
        self.command = command
        self.dialogue = []
        self.lock = Lock()
        self.seq = 0
        self.seen = {}
        self.outcome = None
        self.process = None
        self.timer = None
        self.failure = None

    def open(self) -> None:
        """Obtain only the native public opening and business tools."""
        cfg = self.config
        self.trace.mkdir(parents=True, exist_ok=False)
        with (self.trace / "native.log").open("w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                **self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            )
        self.timer = Timer(cfg.timeout, self.process.kill)
        self.timer.start()
        self._send({
            "dataset": self.dataset, "episode": self.episode.model_dump(exclude={"required"}),
            "roles": {"actor": self.actor, "simulator": cfg.simulator, "judge": cfg.judge},
            "trace": str(self.trace.resolve()),
            "max_turns": cfg.max_turns, "timeout": cfg.timeout,
        })
        opening = self._read("")
        if self.outcome is not None:
            raise ValueError("Native worker terminated before the first turn")
        if opening["event"] != "open" or not opening["content"]:
            raise ValueError("Missing public opening")
        self.dialogue.extend(ConversationMessage.model_validate(m) for m in opening.get("history", []))
        self.dialogue.append(ConversationMessage(role="user", content=opening["content"]))
        tools = opening["tools"]
        if any(item["name"] in {"ask_customer", "search_policy"} for item in tools):
            raise ValueError("Conflicting communication or retrieval tool")
        self.configure_tools(tools)
        tools.append(self._text_tool("ask_customer", "message", "Deliver a reply and wait for the customer."))
        super().__init__([self._bind(tool) for tool in tools], text=opening["policy"])

    def configure_tools(self, tools: list[dict]) -> None:
        """Check or add the native policy lookup before binding tools."""
        raise NotImplementedError

    @staticmethod
    def _text_tool(name: str, argument: str, description: str) -> dict:
        return {
            "name": name, "description": description,
            "parameters": {
                "type": "object", "properties": {argument: {"type": "string"}},
                "required": [argument], "additionalProperties": False,
            },
        }

    def _bind(self, definition: dict) -> EvaluatorTool:
        name = definition["name"]
        schema = definition["parameters"]
        if "runtime" in schema["properties"]:
            raise ValueError("Reserved argument name in native tool")

        def execute(runtime: ToolRuntime, **arguments: Any) -> str:
            return self.call(runtime.tool_call_id, name, arguments)

        return EvaluatorTool(
            name=name, description=definition["description"], func=execute, args_schema=schema,
        )

    def _send(self, payload: dict) -> None:
        print(json.dumps(payload, allow_nan=False), file=self.process.stdin, flush=True)

    def _read(self, call_id: str) -> dict:
        line = self.process.stdout.readline()
        if not line:
            self.failure = "infra_error"
            raise EOFError("Native worker closed without an observation")
        response = json.loads(line)
        if (response["execution_id"], response["seq"], response["call_id"]) != (
            self.episode.execution_id, self.seq, call_id,
        ):
            self.failure = "infra_error"
            raise ValueError("Unmatched native observation")
        if response["event"] == "finished":
            self.outcome = {
                key: response[key]
                for key in ("termination", "native_score", "checks", "error_kind", "usage")
            }
            self.outcome["passed"] = grade(self.episode, self.outcome)
        return response

    def conversation(self) -> tuple[ConversationMessage, ...]:
        """Return only dialogue delivered to the actor and customer."""
        return tuple(self.dialogue)

    def call(self, call_id: str, name: str, arguments: dict) -> str:
        """Serialize native effects, never reissue a write and suspend on customer replies."""
        with self.lock:
            if self.failure or self.outcome is not None:
                return "Conversation ended."
            if call_id in self.seen:
                previous_name, previous_args, content = self.seen[call_id]
                if (previous_name, previous_args) != (name, arguments):
                    raise ValueError("Reused call identity with changed arguments")
                return content
            if not call_id:
                raise ValueError("Missing call identity")
            event = {
                "execution_id": self.episode.execution_id, "call_id": call_id,
                "name": name, "arguments": arguments,
            }
            if name == "ask_customer":
                message = arguments.get("message")
                if not isinstance(message, str) or not message.strip():
                    return "A nonempty message is required."
                self.dialogue.append(ConversationMessage(role="assistant", content=message))
            self.seq += 1
            self._send({**event, "seq": self.seq})
            response = self._read(call_id)
            if self.outcome is not None:
                content = "Conversation ended."
            else:
                content = response["content"]
                if name == "ask_customer":
                    if response["event"] != "customer":
                        raise ValueError("Expected customer reply")
                    self.dialogue.append(ConversationMessage(role="user", content=content))
                elif response["event"] != "tool":
                    raise ValueError("Expected business observation")
            self.seen[call_id] = (name, arguments, content)
            return content

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Project only graded attempts to AgentFlow's non-null result contract."""
        if self.outcome is None or self.outcome["passed"] is None:
            raise ValueError("Missing correlated native verdict")
        return BenchmarkResult(
            execution_id=report.execution_id, score=float(self.outcome["passed"]),
            score_components=self.outcome["checks"], terminal_reason=self.outcome["termination"],
        )

    def close(self) -> None:
        """Release both pipes and reap the worker even after a canceled controller."""
        if self.timer:
            self.timer.cancel()
        if self.process is not None:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                self.failure = "infra_error"
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process.stdout.close()
