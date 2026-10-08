"""Offline regression checks for the restored OpenRouter provider."""

from unittest.mock import MagicMock, patch

import pytest

pytest.skip(
    "openrouter provider extra (langchain-openrouter) is intentionally not installed",
    allow_module_level=True,
)

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openrouter import ChatOpenRouter

from provider.openrouter_provider import (
    BenchmarkChatOpenRouter, OpenRouterConfigurationError, create_openrouter_model,
)


@pytest.fixture(autouse=True)
def isolated_credentials_and_client(monkeypatch, tmp_path):
    """Prevent reading real credentials or creating network clients."""
    monkeypatch.setattr("openrouter_provider.model.DEFAULT_ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPEN_ROUTER_APIKEY", raising=False)
    monkeypatch.setattr(ChatOpenRouter, "_build_client", lambda self: MagicMock())


def test_tracks_task_scoped_usage_without_changing_model_output() -> None:
    model = BenchmarkChatOpenRouter(model="test/model", api_key="test-key")
    response = ChatResult(
        generations=[
            ChatGeneration(
                message=AIMessage(
                    content="done",
                    usage_metadata={
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "total_tokens": 120,
                        "input_token_details": {"cache_read": 10},
                    },
                )
            )
        ]
    )

    with patch.object(ChatOpenRouter, "_generate", return_value=response):
        with model.track_task("ACC1"):
            result = model._generate([HumanMessage(content="test")])

    assert result is response
    metrics = model.benchmark_task_metrics()["ACC1"]
    assert metrics["model_call_count"] == 1
    assert metrics["input_tokens"] == 100
    assert metrics["output_tokens"] == 20
    assert metrics["total_tokens"] == 120
    assert metrics["cache_read_tokens"] == 10
    assert metrics["model_latency_ms"] >= 0
    assert metrics["execution_time_seconds"] >= 0


def test_create_model_accepts_existing_legacy_key_name(monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPEN_ROUTER_APIKEY", "test-key")

    model = create_openrouter_model("test/model", "high")

    assert isinstance(model, BenchmarkChatOpenRouter)
    assert model.defer_agent_structured_output is True


@pytest.mark.parametrize("reasoning", [None, "medium"])
def test_primary_key_and_optional_reasoning(monkeypatch, reasoning):
    monkeypatch.setenv("OPENROUTER_API_KEY", "primary-test-key")
    monkeypatch.setenv("OPEN_ROUTER_APIKEY", "legacy-test-key")
    model = create_openrouter_model("test/model", reasoning)
    assert model.openrouter_api_key.get_secret_value() == "primary-test-key"
    assert model.model == "test/model"
    assert model.reasoning == (None if reasoning is None else {"effort": reasoning})


def test_missing_credentials_raise_configuration_error():
    with pytest.raises(OpenRouterConfigurationError):
        create_openrouter_model("test/model")
