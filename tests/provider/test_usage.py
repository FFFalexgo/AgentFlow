"""Provider usage normalization is independent of task aggregation."""

import pytest

from provider.usage import model_usage, normalize_latency_ms, openai_usage_metadata


def test_unavailable_usage_and_latency_are_not_fabricated():
    assert model_usage(None) is None
    assert model_usage(None, model_latency_ms=0) == {"model_latency_ms": 0}
    assert normalize_latency_ms(None) is None
    assert "model_latency_ms" not in model_usage({
        "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
    })


@pytest.mark.parametrize("value,expected", [(75, 75), (75.5, 75), ([120, 80], 200), (0, 0)])
def test_normalizes_reported_latency(value, expected):
    assert normalize_latency_ms(value) == expected


@pytest.mark.parametrize("value", [-1, True, "75", float("inf"), float("nan"), [10, None]])
def test_rejects_invalid_reported_latency(value):
    with pytest.raises(ValueError, match="latency"):
        normalize_latency_ms(value)


@pytest.mark.parametrize("usage", [
    {"prompt_tokens": 1, "completion_tokens": 1},
    {"prompt_tokens": True, "completion_tokens": 1, "total_tokens": 2},
    {"prompt_tokens": 1, "completion_tokens": -1, "total_tokens": 0},
    {"prompt_tokens": 1.5, "completion_tokens": 1, "total_tokens": 2},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
     "prompt_tokens_details": {"cached_tokens": -1}},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
     "prompt_tokens_details": "invalid"},
])
def test_rejects_invalid_openai_usage(usage):
    with pytest.raises(ValueError):
        openai_usage_metadata(usage)
