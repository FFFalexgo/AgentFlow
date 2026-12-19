import asyncio
import json
import os
import sqlite3
import time
import warnings
from copy import deepcopy
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from langchain_core.tools import tool
from langgraph.checkpoint.sqlite import SqliteSaver

import executor.agent.deepagent.builder as deepagent_module
import provider.aws_service.bedrock as bedrock_module
from executor.runtime import create_coordinator
from provider import ModelProvider
from provider.aws_service.bedrock import create_bedrock_client, create_bedrock_model
from provider.aws_service.settings import AWSSettings, load_aws_settings
from provider.config import load_provider_config
from tests.executor.runtime_helpers import create_workspace, node


class FakeCredentials:
    method = "env"


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_credentials(self) -> FakeCredentials:
        return FakeCredentials()

    def client(self, service: str, **kwargs: Any) -> object:
        self.calls.append((service, kwargs))
        return {"service": service}


def configured_settings(tmp_path: Path, *, ca_bundle: bool = False):
    ca_line = ""
    if ca_bundle:
        (tmp_path / "ca.pem").write_text("certificate", encoding="utf-8")
        ca_line = 'aws_ca_bundle = "ca.pem"\n'
    config_path = tmp_path / "aws.toml"
    config_path.write_text(
        """
[aws]
aws_default_region = "us-east-1"
bedrock_runtime_region = "us-east-1"
bedrock_runtime_endpoint_url = "https://bedrock-runtime.us-east-1.amazonaws.com"
""".lstrip()
        + ca_line,
        encoding="utf-8",
    )
    return load_aws_settings(config_path)


def test_constructs_one_runtime_client(tmp_path: Path) -> None:
    session = FakeSession()

    runtime = create_bedrock_client(
        configured_settings(tmp_path, ca_bundle=True),
        session=session,
    )

    assert runtime == {"service": "bedrock-runtime"}
    assert len(session.calls) == 1
    service, arguments = session.calls[0]
    assert service == "bedrock-runtime"
    assert arguments["region_name"] == "us-east-1"
    assert arguments["endpoint_url"] == (
        "https://bedrock-runtime.us-east-1.amazonaws.com"
    )
    assert arguments["verify"] == str(tmp_path / "ca.pem")
    assert arguments["config"].connect_timeout == 10
    assert arguments["config"].read_timeout == 120
    assert arguments["config"].retries == {
        "max_attempts": 3,
        "mode": "standard",
    }


def test_client_loads_credentials_from_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "AWS_ACCESS_KEY_ID=test-access-key\n"
        "AWS_SECRET_ACCESS_KEY=test-secret-key\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    session = FakeSession()
    monkeypatch.setattr(bedrock_module, "DEFAULT_ENV_FILE", env_path)
    monkeypatch.setattr(bedrock_module.boto3, "Session", lambda: session)

    create_bedrock_client(AWSSettings())

    assert os.environ["AWS_ACCESS_KEY_ID"] == "test-access-key"
    assert os.environ["AWS_SECRET_ACCESS_KEY"] == "test-secret-key"
    assert len(session.calls) == 1


def test_thinking_is_known_before_tool_choice_support_is_resolved() -> None:
    """A model that drops thinking under a forced tool_choice must be recognized.

    langchain_aws resolves `supports_tool_choice_values` while constructing the
    model, so `thinking` has to be part of that construction. Haiku 4.5 ignores
    a forced tool_choice while thinking, Sonnet 5 does not.
    """

    haiku = create_bedrock_model(
        model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0",
        settings=AWSSettings(aws_default_region="us-east-1"),
        client=object(),
        model_kwargs={
            "max_tokens": 64000,
            "thinking": {"type": "enabled", "budget_tokens": 8192},
        },
    )

    assert haiku.additional_model_request_fields == {
        "thinking": {"type": "enabled", "budget_tokens": 8192},
    }
    assert haiku.supports_tool_choice_values == ("auto",)


@tool
def lookup(query: str) -> str:
    """Look up a record."""
    return query


@pytest.mark.parametrize(
    ("model_id", "model_kwargs", "expected_choice"),
    [
        (
            "global.anthropic.claude-haiku-4-5-20251001-v1:0",
            {
                "max_tokens": 64000,
                "thinking": {"type": "enabled", "budget_tokens": 8192},
                "any_tool_choice_with_thinking": False,
            },
            "auto",
        ),
        (
            "global.anthropic.claude-sonnet-5",
            {
                "max_tokens": 64000,
                "reasoning_effort": "high",
                "thinking": {"type": "adaptive"},
                "any_tool_choice_with_thinking": True,
            },
            "any",
        ),
        (
            "global.amazon.nova-2-lite-v1:0",
            {"max_tokens": 64000, "reasoning_effort": "low", "any_tool_choice_with_thinking": True},
            "any",
        ),
        (
            "global.openai.gpt-5.6-luna",
            {"max_tokens": 64000, "reasoning_effort": "high", "any_tool_choice_with_thinking": True},
            "any",
        ),
    ],
)
def test_forced_tool_choice_matches_model_support(
    model_id: str,
    model_kwargs: dict[str, Any],
    expected_choice: str,
) -> None:
    """Haiku 4.5 gets "auto" under thinking; models that accept a forced choice keep "any"."""

    model = create_bedrock_model(
        model_id=model_id,
        settings=AWSSettings(aws_default_region="us-east-1"),
        client=object(),
        model_kwargs=model_kwargs,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        bound = model.bind_tools([lookup], tool_choice="any")

    assert list(bound.kwargs["tool_choice"]) == [expected_choice]
    assert not [w for w in caught if "is not supported when thinking" in str(w.message)]


@pytest.mark.parametrize(
    ("accepts_forced", "expected_choice"),
    [(False, "auto"), (True, "tool")],
)
def test_named_tool_choice_follows_forced_choice_support(
    accepts_forced: bool,
    expected_choice: str,
) -> None:
    """A named tool (as hooks force) is downgraded like "any"; langchain_aws keeps it for Haiku 5.5."""

    model = create_bedrock_model(
        model_id="global.anthropic.claude-haiku-5-5",
        settings=AWSSettings(aws_default_region="us-east-1"),
        client=object(),
        model_kwargs={
            "max_tokens": 64000,
            "reasoning_effort": "low",
            "thinking": {"type": "adaptive"},
            "any_tool_choice_with_thinking": accepts_forced,
        },
    )

    bound = model.bind_tools([lookup], tool_choice="lookup")

    assert list(bound.kwargs["tool_choice"]) == [expected_choice]


def test_reasoning_effort_sets_claude_sonnet_effort() -> None:
    """Sonnet 5 needs reasoning_effort for its effort and keeps a forced tool_choice."""

    sonnet = create_bedrock_model(
        model_id="global.anthropic.claude-sonnet-5",
        settings=AWSSettings(aws_default_region="us-east-1"),
        client=object(),
        model_kwargs={
            "max_tokens": 64000,
            "reasoning_effort": "high",
            "thinking": {"type": "adaptive"},
        },
    )

    assert sonnet.additional_model_request_fields == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "high"},
    }
    assert "any" in sonnet.supports_tool_choice_values


@pytest.mark.live_aws
def test_one_bounded_node_runs_live_through_bedrock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.getenv("P2G_RUN_LIVE_AWS") != "1":
        pytest.skip("Set P2G_RUN_LIVE_AWS=1 to enable the live Bedrock gate.")
    provider_config = load_provider_config()
    model_id = provider_config.default("agent").model if "agent" in provider_config.role_defaults else None
    if not model_id or not model_id.strip():
        pytest.skip("No executor Bedrock model_id is configured.")

    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    registered: list[Any] = []
    original_register = deepagent_module.register_harness_profile

    def capture_profile(key: str, profile: Any) -> None:
        registered.append(profile)
        original_register(key, profile)

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        capture_profile,
    )
    quoted = json.dumps(model_id.strip())
    config_path = tmp_path / "agents.toml"
    config_path.write_text(
        f'[models.{quoted}]\nprovider = "bedrock"\n[models.{quoted}.aliases.default]\n'
        + "".join(f'[role_defaults.{role}]\nmodel = {quoted}\nalias = "default"\n' for role in ("agent", "hook")),
        encoding="utf-8",
    )
    checkpointer = SqliteSaver(
        sqlite3.connect(
            workspace.raw_checkpoints_path,
            check_same_thread=False,
        )
    )
    started = time.perf_counter()
    with ModelProvider(config_path).open() as session:
        status = create_coordinator(
            workspace=workspace, checkpointer=checkpointer, provider_session=session,
        ).run()
    latency_seconds = time.perf_counter() - started

    assert status == "completed"
    assert len(workspace.history.entries) == 1
    entry = workspace.history.entries[0]
    assert entry["status"] == "completed"
    assert entry["result"] is not None
    assert entry["agent_record"]["model_id"] == model_id.strip()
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
        "usage": entry.get("usage"),
    }
    (workspace.audit_directory / "live-bedrock-test.json").write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize("operation,cache_details,cache_write", [
    ("invoke", [{"ttl": "5m", "inputTokens": 5}], 5),
    ("ainvoke", [{"ttl": "1h", "inputTokens": 7}], 7),
    ("stream", [{"ttl": "5m", "inputTokens": 5}, {"ttl": "1h", "inputTokens": 7}], 12),
    ("astream", [], 9),
])
def test_publishes_canonical_usage_on_all_response_paths(operation, cache_details, cache_write):
    usage = {
        "inputTokens": 10, "outputTokens": 4, "totalTokens": 17 + cache_write,
        "cacheReadInputTokens": 3, "cacheWriteInputTokens": cache_write,
        "cacheDetails": cache_details,
    }

    class Client:
        def converse(self, **kwargs):
            return {
                "output": {"message": {"role": "assistant", "content": [{"text": "done"}]}},
                "stopReason": "end_turn", "usage": deepcopy(usage),
                "metrics": {"latencyMs": 75},
            }

        def converse_stream(self, **kwargs):
            return {"stream": [
                {"messageStart": {"role": "assistant"}},
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "done"}}},
                {"messageStop": {"stopReason": "end_turn"}},
                {"metadata": {"usage": deepcopy(usage), "metrics": {"latencyMs": 75}}},
            ]}

    model = create_bedrock_model(
        model_id="global.anthropic.claude-sonnet-5", client=Client(),
    )
    if operation == "invoke":
        message = model.invoke("Work.")
    elif operation == "ainvoke":
        message = asyncio.run(model.ainvoke("Work."))
    else:
        if operation == "stream":
            chunks = list(model.stream("Work."))
        else:
            async def collect():
                return [chunk async for chunk in model.astream("Work.")]
            chunks = asyncio.run(collect())
        assert sum("model_usage" in chunk.response_metadata for chunk in chunks) == 1
        message = chunks[0]
        for chunk in chunks[1:]:
            message += chunk
    assert message.text == "done"
    assert message.response_metadata["metrics"]["latencyMs"] == (
        [75] if operation in {"invoke", "ainvoke"} else 75
    )
    assert message.response_metadata["model_usage"] == {
        "input_tokens": 13 + cache_write, "output_tokens": 4, "total_tokens": 17 + cache_write,
        "cache_read_tokens": 3, "cache_write_tokens": cache_write, "model_latency_ms": 75,
    }
    assert message.usage_metadata == {
        "input_tokens": 13 + cache_write, "output_tokens": 4, "total_tokens": 17 + cache_write,
        "input_token_details": {
            "cache_read": 3, "cache_creation": 0 if cache_details else cache_write,
            **{
                f"ephemeral_{detail['ttl']}_input_tokens": detail["inputTokens"]
                for detail in cache_details
            },
        },
    }


@pytest.mark.parametrize("response,expected_usage,error_part", [
    (
        {"usage": {"inputTokens": 10, "outputTokens": 4, "totalTokens": 14},
         "metrics": {"latencyMs": -5}},
        {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14,
         "cache_read_tokens": 0, "cache_write_tokens": 0},
        "latencyMs",
    ),
    (
        {"usage": {"inputTokens": 10, "outputTokens": 4, "totalTokens": 14},
         "metrics": "unavailable"},
        {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14,
         "cache_read_tokens": 0, "cache_write_tokens": 0},
        "latencyMs",
    ),
    (
        {"usage": {"inputTokens": -1, "outputTokens": 4, "totalTokens": 3},
         "metrics": {"latencyMs": 75}},
        {"model_latency_ms": 75},
        "usage",
    ),
])
def test_malformed_usage_is_omitted_and_reported_without_failing_the_call(
    response, expected_usage, error_part,
):
    class Client:
        def converse(self, **kwargs):
            return {
                "output": {"message": {"role": "assistant", "content": [{"text": "done"}]}},
                "stopReason": "end_turn", **deepcopy(response),
            }

    model = create_bedrock_model(
        model_id="global.anthropic.claude-sonnet-5", client=Client(),
    )

    message = model.invoke("Work.")

    assert message.text == "done"
    assert message.response_metadata["model_usage"] == expected_usage
    assert message.response_metadata["model_usage_error"].startswith(f"{error_part}:")
