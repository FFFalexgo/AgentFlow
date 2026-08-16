"""Construct OpenRouter chat models with repository-local credentials."""

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import BaseMessage
from langchain_openrouter import ChatOpenRouter

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class OpenRouterConfigurationError(ValueError):
    """Raised when OpenRouter credentials are unavailable."""


class AgentFlowOpenRouterChatModel(ChatOpenRouter):
    """ChatOpenRouter that exposes file-bearing tool results as attachments."""

    def _create_message_dicts(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None,
    ) -> tuple[list[Any], dict[str, Any]]:
        message_dicts, params = super()._create_message_dicts(messages, stop)
        prepared, has_files = _prepare_openrouter_messages(message_dicts)
        if not has_files:
            return prepared, params
        return _construct_sdk_messages(prepared), params


def _prepare_openrouter_messages(
    messages: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Move tool-returned files into OpenRouter-supported user messages."""

    prepared: list[dict[str, Any]] = []
    has_files = False
    for message in messages:
        content = message.get("content")
        if message.get("role") != "tool" or not isinstance(content, list):
            prepared.append(message)
            continue

        files: list[dict[str, Any]] = []
        remaining: list[Any] = []
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "file":
                remaining.append(block)
                continue
            encoded = block.get("base64")
            media_type = block.get("mime_type")
            if not isinstance(encoded, str) or not isinstance(media_type, str):
                remaining.append(block)
                continue

            file = {
                "file_data": f"data:{media_type};base64,{encoded}",
            }
            filename = block.get("filename") or block.get("name")
            if isinstance(filename, str) and filename:
                file["filename"] = filename
            files.append({"type": "file", "file": file})

        if not files:
            prepared.append(message)
            continue

        has_files = True
        prepared.append(
            {
                **message,
                "content": remaining or "Document attached below.",
            }
        )
        prepared.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Document returned by the preceding tool call.",
                    },
                    *files,
                ],
            }
        )
    return prepared, has_files


def _construct_sdk_messages(messages: list[dict[str, Any]]) -> list[Any]:
    """Validate messages into SDK models, including all nested content."""

    from openrouter import components

    role_models = {
        "assistant": components.ChatAssistantMessage,
        "developer": components.ChatDeveloperMessage,
        "system": components.ChatSystemMessage,
        "tool": components.ChatToolMessage,
        "user": components.ChatUserMessage,
    }
    return [
        role_models[message["role"]].model_validate(message)
        if message.get("role") in role_models
        else message
        for message in messages
    ]


def create_openrouter_model(
    model_name: str,
    reasoning_effort: str | None = None,
) -> ChatOpenRouter:
    """Create a LangChain OpenRouter model using `OPENROUTER_API_KEY`."""

    load_dotenv(DEFAULT_ENV_FILE, override=False)
    if not os.getenv("OPENROUTER_API_KEY"):
        raise OpenRouterConfigurationError(
            f"OPENROUTER_API_KEY is required in the environment or "
            f"{DEFAULT_ENV_FILE}."
        )
    if reasoning_effort is None:
        return AgentFlowOpenRouterChatModel(model=model_name)
    return AgentFlowOpenRouterChatModel(
        model=model_name,
        reasoning={"effort": reasoning_effort},
    )
