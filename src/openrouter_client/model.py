"""Construct OpenRouter chat models with repository-local credentials."""

import os
from collections.abc import Callable, Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"

_UNSUPPORTED_ANTHROPIC_SCHEMA_KEYWORDS = frozenset(
    {
        "$schema",
        "default",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
        "allOf",
        "oneOf",
        "not",
        "if",
        "then",
        "else",
        "dependentRequired",
        "dependentSchemas",
        "patternProperties",
    }
)


class OpenRouterConfigurationError(ValueError):
    """Raised when OpenRouter credentials are unavailable."""


class _StrictChatOpenRouter(ChatOpenRouter):
    """Use schema-constrained tool arguments unless explicitly disabled."""

    force_non_strict: bool = False

    def bind_tools(
        self,
        tools: Sequence[
            dict[str, Any] | type[BaseModel] | Callable[..., Any] | BaseTool
        ],
        *,
        tool_choice: dict[str, Any] | str | bool | None = None,
        strict: bool | None = None,
        parallel_tool_calls: bool | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        zero_argument_tools = {
            tool["function"]["name"]
            for tool in (convert_to_openai_tool(tool) for tool in tools)
            if _is_zero_argument_tool(tool)
        }
        if strict is False or self.force_non_strict:
            bound = super().bind_tools(
                tools,
                tool_choice=tool_choice,
                strict=False,
                parallel_tool_calls=parallel_tool_calls,
                **kwargs,
            )
            return self._repair_zero_argument_calls(
                bound,
                zero_argument_tools,
            )

        formatted_tools = [
            convert_to_openai_tool(tool) for tool in tools
        ]
        for tool in formatted_tools:
            function = tool.get("function")
            if isinstance(function, dict) and "parameters" in function:
                function["strict"] = True
                function["parameters"] = _anthropic_strict_schema(
                    function["parameters"]
                )
        response_format = kwargs.get("response_format")
        if isinstance(response_format, dict):
            normalized_format = deepcopy(response_format)
            json_schema = normalized_format.get("json_schema")
            if isinstance(json_schema, dict) and isinstance(
                json_schema.get("schema"), dict
            ):
                json_schema["strict"] = True
                json_schema["schema"] = _anthropic_strict_schema(
                    json_schema["schema"]
                )
                kwargs["response_format"] = normalized_format
        bound = super().bind_tools(
            formatted_tools,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            **kwargs,
        )
        return self._repair_zero_argument_calls(bound, zero_argument_tools)

    def _repair_zero_argument_calls(
        self,
        bound: Runnable[LanguageModelInput, AIMessage],
        zero_argument_tools: set[str],
    ) -> Runnable[LanguageModelInput, AIMessage]:
        if (
            self.model_name != "deepseek/deepseek-v4-flash"
            or not zero_argument_tools
        ):
            return bound
        return bound | RunnableLambda(
            lambda message: _repair_zero_argument_tool_calls(
                message,
                zero_argument_tools,
            )
        )


def _is_zero_argument_tool(tool: dict[str, Any]) -> bool:
    function = tool.get("function", {})
    parameters = function.get("parameters", {})
    return (
        parameters.get("type") == "object"
        and not parameters.get("properties")
        and not parameters.get("required")
    )


def _repair_zero_argument_tool_calls(
    message: AIMessage,
    zero_argument_tools: set[str],
) -> AIMessage:
    repaired = []
    remaining = []
    for call in message.invalid_tool_calls:
        if (
            call.get("name") in zero_argument_tools
            and call.get("args") == '{}""'
        ):
            repaired.append(
                {
                    "name": call["name"],
                    "args": {},
                    "id": call.get("id"),
                    "type": "tool_call",
                }
            )
        else:
            remaining.append(call)
    if not repaired:
        return message
    return message.model_copy(
        update={
            "tool_calls": [*message.tool_calls, *repaired],
            "invalid_tool_calls": remaining,
        }
    )


def _anthropic_strict_schema(value: Any) -> Any:
    """Remove JSON Schema keywords unsupported by Anthropic grammars."""

    if isinstance(value, list):
        return [_anthropic_strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    normalized = {
        key: _anthropic_strict_schema(item)
        for key, item in value.items()
        if key not in _UNSUPPORTED_ANTHROPIC_SCHEMA_KEYWORDS
    }
    if normalized.get("type") == "object":
        normalized["additionalProperties"] = False
    return normalized


def create_openrouter_model(
    model_name: str,
    reasoning_effort: str | None = None,
    *,
    strict_tools: bool = True,
) -> ChatOpenRouter:
    """Create an OpenRouter model with native strict structured output."""

    load_dotenv(DEFAULT_ENV_FILE, override=False)
    if not os.getenv("OPENROUTER_API_KEY"):
        raise OpenRouterConfigurationError(
            f"OPENROUTER_API_KEY is required in the environment or "
            f"{DEFAULT_ENV_FILE}."
        )
    arguments: dict[str, object] = {
        "model": model_name,
        "default_headers": {
            "x-anthropic-beta": "structured-outputs-2025-11-13",
        },
    }
    if reasoning_effort is not None:
        arguments["reasoning"] = {"effort": reasoning_effort}
    if not strict_tools:
        arguments["force_non_strict"] = True
    model = _StrictChatOpenRouter(**arguments)

    # Raw response schemas should use OpenRouter's native JSON-schema output;
    # ordinary business tools remain strict and available in the same request.
    model.profile = {**(model.profile or {}), "structured_output": True}
    return model
