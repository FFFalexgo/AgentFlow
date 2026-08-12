"""Construct OpenRouter chat models with repository-local credentials."""

import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_openrouter import ChatOpenRouter

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class OpenRouterConfigurationError(ValueError):
    """Raised when OpenRouter credentials are unavailable."""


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
        return ChatOpenRouter(model=model_name)
    return ChatOpenRouter(
        model=model_name,
        reasoning={"effort": reasoning_effort},
    )
