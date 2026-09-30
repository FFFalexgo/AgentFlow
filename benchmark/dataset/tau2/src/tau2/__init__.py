"""
Tau2: Conversational Agent Benchmark Framework

Main exports for easy access to key components.
"""

import importlib
import warnings

# Top-level exports are imported lazily so that importing tau2 submodules
# (e.g. tau2.domains.*) does not eagerly pull in the runner/voice/LLM runtime.
# Each entry maps an exported name to (module_path, attribute_or_None).
_LAZY_EXPORTS: dict[str, tuple[str, str | None]] = {
    "runner": ("tau2.runner", None),
    "LLMConfigMixin": ("tau2.agent.base.llm_config", "LLMConfigMixin"),
    "FullDuplexAgent": ("tau2.agent.base_agent", "FullDuplexAgent"),
    "HalfDuplexAgent": ("tau2.agent.base_agent", "HalfDuplexAgent"),
    "LLMAgent": ("tau2.agent.llm_agent", "LLMAgent"),
    "LLMSoloAgent": ("tau2.agent.llm_agent", "LLMSoloAgent"),
    "BaseRunConfig": ("tau2.data_model.simulation", "BaseRunConfig"),
    "RunConfig": ("tau2.data_model.simulation", "RunConfig"),
    "SimulationRun": ("tau2.data_model.simulation", "SimulationRun"),
    "TextRunConfig": ("tau2.data_model.simulation", "TextRunConfig"),
    "VoiceRunConfig": ("tau2.data_model.simulation", "VoiceRunConfig"),
    "Task": ("tau2.data_model.tasks", "Task"),
    "Environment": ("tau2.environment.environment", "Environment"),
    "EvaluationType": ("tau2.evaluator.evaluator", "EvaluationType"),
    "evaluate_simulation": ("tau2.evaluator.evaluator", "evaluate_simulation"),
    "CommunicationMode": ("tau2.orchestrator.modes", "CommunicationMode"),
    "Orchestrator": ("tau2.orchestrator.orchestrator", "Orchestrator"),
    "Registry": ("tau2.registry", "Registry"),
    "registry": ("tau2.registry", "registry"),
    "run_domain": ("tau2.run", "run_domain"),
    "UserSimulator": ("tau2.user.user_simulator", "UserSimulator"),
    "FullDuplexUser": ("tau2.user.user_simulator_base", "FullDuplexUser"),
    "HalfDuplexUser": ("tau2.user.user_simulator_base", "HalfDuplexUser"),
    "ConsoleDisplay": ("tau2.utils.display", "ConsoleDisplay"),
    "MarkdownDisplay": ("tau2.utils.display", "MarkdownDisplay"),
    "VoiceStreamingUserSimulator": (
        "tau2.user.user_simulator_streaming",
        "VoiceStreamingUserSimulator",
    ),
}

# Deprecated aliases map to a canonical lazy export name.
_DEPRECATED_ALIASES: dict[str, str] = {
    "BaseAgent": "HalfDuplexAgent",
    "LocalAgent": "HalfDuplexAgent",
    "BaseStreamingAgent": "FullDuplexAgent",
    "BaseUser": "HalfDuplexUser",
    "BaseStreamingUser": "FullDuplexUser",
}

# =============================================================================
# DEPRECATION ALIASES
# =============================================================================


def __getattr__(name: str):
    """Module-level __getattr__ for lazy exports and deprecation warnings."""
    if name in _DEPRECATED_ALIASES:
        target = _DEPRECATED_ALIASES[name]
        warnings.warn(
            f"{name} is deprecated, use {target} instead",
            DeprecationWarning,
            stacklevel=2,
        )
        name = target

    if name in _LAZY_EXPORTS:
        module_path, attr = _LAZY_EXPORTS[name]
        module = importlib.import_module(module_path)
        return module if attr is None else getattr(module, attr)

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    # Core
    "Orchestrator",
    # "FullDuplexOrchestrator",  # Import from tau2.orchestrator.full_duplex_orchestrator
    "LLMAgent",
    "LLMSoloAgent",
    "LLMConfigMixin",
    "UserSimulator",
    "HalfDuplexAgent",
    "FullDuplexAgent",
    "HalfDuplexUser",
    "FullDuplexUser",
    "Environment",
    "Registry",
    "registry",
    "SimulationRun",
    "Task",
    "evaluate_simulation",
    "EvaluationType",
    "BaseRunConfig",
    "TextRunConfig",
    "VoiceRunConfig",
    "RunConfig",
    "run_domain",
    "runner",
    # Streaming
    "CommunicationMode",
    "VoiceStreamingUserSimulator",
    # Utils
    "ConsoleDisplay",
    "MarkdownDisplay",
    # Deprecated aliases (kept for backward compatibility)
    "BaseAgent",
    "LocalAgent",
    "BaseStreamingAgent",
    "BaseUser",
    "BaseStreamingUser",
]
