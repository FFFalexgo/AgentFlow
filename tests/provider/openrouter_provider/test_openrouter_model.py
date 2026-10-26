"""Current OpenRouter configuration and usage behavior with fake clients."""

from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip("langchain_openrouter")

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openrouter import ChatOpenRouter

from provider.openrouter_provider import (
    BenchmarkChatOpenRouter, OpenRouterConfigurationError, create_openrouter_model,
)


@pytest.fixture(autouse=True)
def isolated_credentials_and_client(monkeypatch, tmp_path):
    """Prevent reading real credentials or creating network clients."""
    monkeypatch.setattr("provider.openrouter_provider.model.DEFAULT_ENV_FILE", tmp_path / ".env")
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

    with patch.object(BenchmarkChatOpenRouter, "_send_request", return_value={}), patch.object(
        BenchmarkChatOpenRouter, "_create_chat_result", return_value=response,
    ):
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


@pytest.mark.parametrize("reasoning", [None, "medium"])
@pytest.mark.parametrize("primary,alias,expected", [
    ("primary-test-key", None, "primary-test-key"),
    (None, "alias-test-key", "alias-test-key"),
    ("primary-test-key", "alias-test-key", "primary-test-key"),
])
def test_model_configuration_resolves_credentials_and_reasoning(monkeypatch, reasoning, primary, alias, expected):
    for name, value in [("OPENROUTER_API_KEY", primary), ("OPEN_ROUTER_APIKEY", alias)]:
        if value is not None:
            monkeypatch.setenv(name, value)
    model = create_openrouter_model("test/model", reasoning)
    assert isinstance(model, BenchmarkChatOpenRouter)
    assert model.defer_agent_structured_output is True
    assert model.openrouter_api_key.get_secret_value() == expected
    assert model.model == "test/model"
    assert model.reasoning == (None if reasoning is None else {"effort": reasoning})


def test_missing_credentials_raise_configuration_error():
    with pytest.raises(OpenRouterConfigurationError):
        create_openrouter_model("test/model")


@pytest.mark.parametrize("identity", ["google/gemma-4-26b-a4b-it", "other/model"])
@pytest.mark.parametrize("routing", [
    None,
    {},
    {"only": ["Cloudflare"], "allow_fallbacks": False},
    {"order": ["Other"], "allow_fallbacks": True, "require_parameters": True},
])
def test_gemma_defaults_to_vertex_and_explicit_routing_overrides(monkeypatch, identity, routing):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    model = create_openrouter_model(identity, provider=routing)
    expected = routing
    if identity == "google/gemma-4-26b-a4b-it" and routing is None:
        expected = {"only": ["google-vertex/global"], "allow_fallbacks": False}
    assert model.openrouter_provider == expected
    assert model._default_params.get("provider") == expected
