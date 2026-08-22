"""Provider-neutral model response errors."""


class MalformedModelOutputError(RuntimeError):
    """Raised when a model response cannot be decoded for validation."""


class ModelToolCallLimitError(MalformedModelOutputError):
    """Raised when a model exceeds a bounded tool-call limit."""


class ModelToolExecutionIncompleteError(RuntimeError):
    """Raised when a node returns before its mapped tools succeed."""
