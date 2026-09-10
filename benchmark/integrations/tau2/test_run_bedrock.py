"""Offline coverage for Bedrock smoke scheduling, output, and client cleanup."""

import json
import sys
from pathlib import Path
from threading import Barrier, get_ident

import pytest
from langchain_core.messages import AIMessage

from aws import AWSSettings
from evaluator import AgentReport

from . import provider, run_bedrock, usersim
from .dataset import Tau2Task


@pytest.mark.parametrize("fail_case", [False, True])
def test_five_workers_save_trials_and_close_clients(monkeypatch, tmp_path, fail_case):
    settings = AWSSettings(bedrock_runtime_region="us-east-1")
    clients = []
    models = []
    agents = []
    barrier = Barrier(5, timeout=10)

    class Client:
        def __init__(self, supplied_settings):
            assert supplied_settings is settings
            self.owner = get_ident()
            self.closed = False
            clients.append(self)

        def close(self):
            assert get_ident() == self.owner
            self.closed = True

    class Model:
        def __init__(self, *, model, client, bedrock_client):
            assert bedrock_client is client
            self.model_id = model
            self.client = client
            self.calls = []
            models.append(self)

        def invoke(self, messages):
            assert get_ident() == self.client.owner
            assert not self.client.closed
            self.calls.append(messages)
            return AIMessage(content=[{"type": "text", "text": "Customer reply"}])

    class Agent:
        def __init__(self, *args, model=None, **kwargs):
            self.model = model or args[0]
            agents.append(self)
            # Serial scheduling cannot pass this rendezvous of five tasks.
            barrier.wait()

        async def run(self, request, tools):
            assert request.text == "Customer reply"
            self.model.invoke(request.text)
            assert tools[0].func("Clarify please") == "Customer reply"
            self.calls = getattr(self, "calls", 0) + 1
            if fail_case and request.task_id == "2" and self.calls == 2:
                raise RuntimeError("Fixture failure")
            return AgentReport(execution_id=request.execution_id, status="completed", output=request.execution_id)

    def tasks(domain, *, task_ids=None, **kwargs):
        return [
            Tau2Task(id=str(index), domain=domain, instructions="Fixture", index=index)
            for index in range(5) if task_ids is None or str(index) in task_ids
        ]

    output = tmp_path / "run"
    arguments = ["run_bedrock", "--workers", "5", "--num-trials", "2", "--output-dir", str(output)]
    if fail_case:
        arguments.extend(["--model", "agent-override", "--customer-model", "customer-override"])
    monkeypatch.setattr(sys, "argv", arguments)
    monkeypatch.setattr(run_bedrock, "load_aws_settings", lambda: settings)
    monkeypatch.setattr(run_bedrock, "load_bedrock_model_ids", lambda: {"executor": "configured-model"})
    monkeypatch.setattr(run_bedrock, "create_bedrock_client", Client)
    monkeypatch.setattr(run_bedrock, "ChatBedrockConverse", Model)
    monkeypatch.setattr(run_bedrock, "AgentFlow", Agent)
    monkeypatch.setattr(run_bedrock, "BaselineDeepAgent", Agent)
    monkeypatch.setattr(run_bedrock.PolicyGraph, "load", lambda path: None)
    monkeypatch.setattr(run_bedrock, "load_tasks", tasks)
    monkeypatch.setattr(provider, "load_tasks", tasks)
    monkeypatch.setattr(usersim, "load_guidelines", lambda: "Fixture guidelines")

    if fail_case:
        with pytest.raises(SystemExit, match="Some smoke cases failed"):
            run_bedrock.main()
    else:
        run_bedrock.main()

    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    expected = [
        (agent, domain, index, trial)
        for agent in ("agentflow", "baseline")
        for domain in ("retail", "telecom")
        for index in range(5)
        for trial in range(2)
    ]
    assert [(row["agent"], row["domain"], row["index"], row["trial"]) for row in summary] == expected
    expected_model = "agent-override" if fail_case else "configured-model"
    expected_customer = "customer-override" if fail_case else "configured-model"
    for row in summary:
        path = Path(row["result"])
        assert path.parent.name == f"trial_{row['trial']}"
        record = json.loads(path.read_text(encoding="utf-8"))
        failed = fail_case and row["index"] == 2 and row["trial"] == 1
        assert record["status"] == ("failed" if failed else "completed")
        assert record["terminal_reason"] == ("agent_error" if failed else "agent_stop")
        assert record["provider"] == "bedrock"
        assert record["model"] == expected_model
        assert record["simulator_model"] == expected_customer
        assert record["region"] == "us-east-1"
        assert record["workers"] == 5
        assert record["execution_id"].startswith("exec_")
        assert record["native_ids"]["task_id"] == str(row["index"])
        assert "run_id" not in record
        if not failed:
            assert record["output"] == record["execution_id"]

    assert len(agents) == 20
    assert len(clients) == 20
    assert len(models) == 40
    assert len({id(agent.model.client) for agent in agents}) == 20
    assert all(client.closed for client in clients)
    for agent in agents:
        assert agent.model.model_id == expected_model
        customer_model, = [model for model in models if model.client is agent.model.client and model is not agent.model]
        assert customer_model.model_id == expected_customer
        # Each trial starts a fresh simulator conversation, including its system prompt.
        assert [len(messages) for messages in customer_model.calls] == [2, 4, 2, 4]
