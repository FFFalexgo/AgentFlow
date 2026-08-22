from openrouter_client import create_openrouter_model
from pydantic import BaseModel, Field


class _NodeResult(BaseModel):
    summary: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)


def test_openrouter_agents_use_native_strict_structured_output(
    monkeypatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    model = create_openrouter_model(
        "anthropic/claude-sonnet-5",
        "medium",
    )

    assert model.profile is not None
    assert model.profile["structured_output"] is True
    assert model.reasoning == {"effort": "medium"}
    assert model.default_headers == {
        "x-anthropic-beta": "structured-outputs-2025-11-13",
    }

    bound = model.bind_tools(
        [_NodeResult],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "NodeResult",
                "schema": _NodeResult.model_json_schema(),
            },
        },
    )
    function = bound.kwargs["tools"][0]["function"]
    assert function["strict"] is True
    assert function["parameters"]["additionalProperties"] is False
    assert function["parameters"]["required"] == ["summary"]
    assert "minLength" not in function["parameters"]["properties"]["summary"]
    response_format = bound.kwargs["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    response_schema = response_format["json_schema"]["schema"]
    assert response_schema["additionalProperties"] is False
    assert "minLength" not in response_schema["properties"]["summary"]
