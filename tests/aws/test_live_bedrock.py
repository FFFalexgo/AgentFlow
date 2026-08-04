import json
import os
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from langchain_core.callbacks import UsageMetadataCallbackHandler

import executor.agent.deepagent as deepagent_module
import executor.runtime as runtime_module
from aws.settings import load_aws_settings, load_bedrock_model_ids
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
        execution_id="live_bedrock_001",
    )
    registered: list[Any] = []
    original_register = deepagent_module.register_harness_profile
    original_chat_model = runtime_module.ChatBedrockConverse
    usage_callback = UsageMetadataCallbackHandler()

    def capture_profile(key: str, profile: Any) -> None:
        registered.append(profile)
        original_register(key, profile)

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        capture_profile,
    )
    monkeypatch.setattr(
        runtime_module,
        "ChatBedrockConverse",
        lambda **kwargs: original_chat_model(
            **kwargs,
            callbacks=[usage_callback],
        ),
    )
    started = time.perf_counter()
    status = ExecutionCoordinator(workspace=workspace).run()
    latency_seconds = time.perf_counter() - started

    assert status == "completed"
    assert len(workspace.history.entries) == 1
    entry = workspace.history.entries[0]
    assert entry["status"] == "completed"
    assert entry["result"]["summary"]
    assert entry["agent_record"]["model"] == model_id.strip()
    assert registered
    assert registered[0].excluded_tools == frozenset({"execute"})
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
