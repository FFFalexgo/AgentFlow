"""One isolated, synchronous AgentFlow controller driving a separate native process."""

import json
import os
import subprocess
from pathlib import Path
from threading import Lock, Timer
from time import perf_counter
from typing import Any

from evaluator.contracts import AgentReport, BenchmarkResult, ConversationMessage, PreparedCase
from evaluator.tools import EvaluatorTool
from langchain.tools import ToolRuntime

from .exchange import Batch, Episode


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

    search_tool: str
    local_search = False

    def __init__(self, batch: Batch, episode: Episode, trace: Path, command: dict):
        super().__init__(())
        self.batch = batch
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
        manifest = self.batch.manifest
        self.trace.mkdir(parents=True, exist_ok=False)
        with (self.trace / "native.log").open("w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                **self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            )
        self.timer = Timer(manifest.timeout, self.process.kill)
        self.timer.start()
        self._send({
            "dataset": manifest.dataset, "episode": self.episode.model_dump(),
            "roles": manifest.roles.model_dump(), "trace": str(self.trace.resolve()),
            "max_turns": manifest.max_turns, "timeout": manifest.timeout,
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
            if name == self.search_tool:
                started = perf_counter()
                try:
                    candidates, documents = self.batch.search(
                        self.episode.scope_id, arguments["query"], len(self.dialogue),
                    )
                except (KeyError, TypeError, ValueError):
                    self.failure = "controller_failed"
                    raise
                event["retrieval_ms"] = (perf_counter() - started) * 1000
                event["documents"] = documents
                with (self.trace / "retrieval.jsonl").open("a", encoding="utf-8") as file:
                    print(json.dumps({**event, "candidates": candidates}), file=file)
                if self.local_search:
                    result = json.dumps(documents, ensure_ascii=False)
                    self.seen[call_id] = (name, arguments, result)
                    return result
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
        if self.outcome is None or self.outcome["native_score"] is None:
            raise ValueError("Missing correlated native verdict")
        return BenchmarkResult(
            execution_id=report.execution_id, score=self.outcome["native_score"],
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
