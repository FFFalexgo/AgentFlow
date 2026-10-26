"""Scripted chat model observations shared by real-adapter tests."""

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from pydantic import PrivateAttr


class ScriptedModel(FakeMessagesListChatModel):
    """Record model contexts, exposed tools, provider metadata, and close calls."""

    provider_name: str = "aws"
    _closed: int = PrivateAttr(default=0)
    _tool_names: set[str] = PrivateAttr(default_factory=set)
    _contexts: list = PrivateAttr(default_factory=list)
    _tool_choices: list = PrivateAttr(default_factory=list)

    def _get_ls_params(self, stop=None, **kwargs):
        return {**super()._get_ls_params(stop=stop, **kwargs), "ls_provider": self.provider_name}

    def bind_tools(self, tools, **kwargs):
        self._tool_names.update(tool.name for tool in tools)
        self._tool_choices.append(kwargs.get("tool_choice"))
        return self

    def _generate(self, messages, **kwargs):
        self._contexts.append(list(messages))
        return super()._generate(messages, **kwargs)

    def close(self):
        self._closed += 1
