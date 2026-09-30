import json
import os
import sqlite3
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_aws import ChatBedrockConverse
from langgraph.checkpoint.sqlite import SqliteSaver

import executor.agent.deepagent.builder as deepagent_module
from aws_service.bedrock import create_bedrock_client
from aws_service.settings import load_aws_settings, load_bedrock_model_ids
from executor.node_executor import NodeExecutor
from executor.hook_executor import HookExecutor
from executor.runtime import ExecutionCoordinator
from tests.executor.runtime_helpers import create_workspace, node


@pytest.mark.live_aws
def test_one_bounded_node_runs_live_through_bedrock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.getenv("P2G_RUN_LIVE_AWS") != "1":
        pytest.skip("Set P2G_RUN_LIVE_AWS=1 to enable the live Bedrock gate.")
    model_id = load_bedrock_model_ids().get("executor")
    if not model_id or not model_id.strip():
        pytest.skip("No executor Bedrock model_id is configured.")

    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    registered: list[Any] = []
    original_register = deepagent_module.register_harness_profile
    usage_callback = UsageMetadataCallbackHandler()

    def capture_profile(key: str, profile: Any) -> None:
        registered.append(profile)
        original_register(key, profile)

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        capture_profile,
    )
    client = create_bedrock_client(load_aws_settings())
    model = ChatBedrockConverse(
        model=model_id.strip(),
        client=client,
        bedrock_client=client,
        callbacks=[usage_callback],
    )
    checkpointer = SqliteSaver(
        sqlite3.connect(
            workspace.raw_checkpoints_path,
            check_same_thread=False,
        )
    )
    executor = NodeExecutor(
        workspace=workspace,
        model=model,
        model_id=model_id.strip(),
        profile_key="amazon_bedrock",
        checkpointer=checkpointer,
    )
    started = time.perf_counter()
    status = ExecutionCoordinator(
        workspace=workspace,
        node_executor=executor,
        hook_executor=HookExecutor(
            workspace=workspace,
            model=model,
            model_id=model_id.strip(),
            profile_key="amazon_bedrock",
            checkpointer=checkpointer,
        ),
    ).run()
    latency_seconds = time.perf_counter() - started

    assert status == "completed"
    assert len(workspace.history.entries) == 1
    entry = workspace.history.entries[0]
    assert entry["status"] == "completed"
    assert entry["result"]["summary"]
    assert entry["agent_record"]["model"] == model_id.strip()
    assert registered
    assert registered[0].excluded_tools == frozenset(
        {"execute", "ls", "glob", "grep"}
    )
    assert registered[0].general_purpose_subagent.enabled is False

    settings = load_aws_settings()
    record = {
        "dependency_versions": {
            package: version(package)
            for package in [
                "boto3",
                "botocore",
                "deepagents",
                "langchain-aws",
            ]
        },
        "latency_seconds": round(latency_seconds, 3),
        "model_id": model_id.strip(),
        "region": settings.effective_region,
        "usage": _numeric_usage(usage_callback.usage_metadata),
    }
    (workspace.audit_directory / "live-bedrock-test.json").write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _numeric_usage(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _numeric_usage(item)
            for key, item in value.items()
            if isinstance(item, (dict, int))
            and not isinstance(item, bool)
        }
    return value
